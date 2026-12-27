"""Janela principal: orquestra varreduras, agendamento, PDF e preferências.

Regras que corrigem os problemas da versão anterior:
- uma varredura por vez (manual, boot e agendada nunca se atropelam);
- interface nunca fica bloqueada: só os botões de varredura/PDF travam;
- try/finally sempre destrava e esconde o HUD;
- relatório automático só sai de varredura completa;
- sem auto-focus roubando a tela do operador.
"""
from __future__ import annotations

import asyncio
import logging
import socket
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional, Sequence

from PySide6.QtCore import QSettings, QStandardPaths, Qt, QTimer, QUrl
from PySide6.QtGui import QCursor, QDesktopServices
from PySide6.QtWidgets import (
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)
from ..config import Settings, resolve_export_dir, resolve_topology
from ..history import HistoryStore
from ..models import Category, Host, HostStatus, summarize
from ..report import (
    build_pdf,
    cleanup_old_reports,
    report_filename,
    unique_path,
)
from ..scanner import ScanAlreadyRunning, ScanCoordinator, ScanResult
from .category_page import CategoryPage
from .dashboard import DashboardPage
from .theme import DARK, LIGHT, build_qss
from .widgets import ScanHUD

log = logging.getLogger(__name__)


class NOCMainWindow(QMainWindow):
    def __init__(
        self,
        *,
        categories: list[Category],
        hosts: list[Host],
        settings: Settings,
        warnings: Sequence[str],
        history: HistoryStore,
        boot_scan: bool = True,
    ) -> None:
        super().__init__()
        self.categories = categories
        self.hosts = hosts
        self.settings = settings
        self.warnings = list(warnings)
        self.history = history
        self._boot_scan_enabled = boot_scan and settings.boot_scan
        self._prefs = QSettings("NOC Monitor", "NOC Monitor")
        self._dark = self._prefs.value("theme_dark", True, type=bool)
        self._sidebar_collapsed = self._prefs.value(
            "sidebar_collapsed", False, type=bool
        )
        self._last_result: Optional[ScanResult] = None
        self._scan_started_monotonic = 0.0
        self._pending_scheduled = False
        self._scheduled_report_failed_on: Optional[str] = None
        self._dashboard_refresh_pending = False
        self._closing = False

        self.coordinator = ScanCoordinator(
            concurrency=settings.concurrency,
            timeout_ms=settings.ping_timeout_ms,
        )

        self.setWindowTitle("NOC Monitor — Scan de Rede")
        self.setObjectName("MainContent")
        self.setMinimumSize(980, 640)
        self._build_ui()
        self._apply_theme()
        self._restore_geometry()
        self._refresh_sidebar_labels()
        self._refresh_dashboard()

        self._scheduler_timer = QTimer(self)
        self._scheduler_timer.setInterval(20_000)
        self._scheduler_timer.timeout.connect(self._check_schedule)
        self._scheduler_timer.start()

    # -- construção -------------------------------------------------------
    def _build_ui(self) -> None:
        central = QWidget()
        central.setObjectName("MainContent")
        main_layout = QHBoxLayout(central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        self.sidebar_container = QWidget()
        self.sidebar_container.setObjectName("SidebarContainer")
        sidebar_layout = QVBoxLayout(self.sidebar_container)
        sidebar_layout.setContentsMargins(0, 0, 0, 0)
        sidebar_layout.setSpacing(0)

        self.btn_toggle = QPushButton("☰")
        self.btn_toggle.setObjectName("BtnToggle")
        self.btn_toggle.setCursor(QCursor(Qt.PointingHandCursor))
        self.btn_toggle.setFixedSize(60, 50)
        self.btn_toggle.setToolTip("Recolher/expandir menu")
        self.btn_toggle.clicked.connect(self._toggle_sidebar)
        top_bar = QWidget()
        top_layout = QHBoxLayout(top_bar)
        top_layout.setContentsMargins(0, 0, 0, 0)
        top_layout.addWidget(self.btn_toggle)
        top_layout.addStretch()

        self.sidebar = QListWidget()
        self.sidebar.setFocusPolicy(Qt.NoFocus)
        self.sidebar.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.sidebar.setWordWrap(True)
        self.sidebar.setTextElideMode(Qt.ElideRight)
        self.btn_theme = QPushButton()
        self.btn_theme.setObjectName("BtnSecondary")
        self.btn_theme.setCursor(QCursor(Qt.PointingHandCursor))
        self.btn_theme.clicked.connect(self._toggle_theme)
        theme_bar = QWidget()
        theme_layout = QHBoxLayout(theme_bar)
        theme_layout.setContentsMargins(15, 10, 15, 15)
        theme_layout.addWidget(self.btn_theme)

        sidebar_layout.addWidget(top_bar)
        sidebar_layout.addWidget(self.sidebar)
        sidebar_layout.addWidget(theme_bar)

        self.stack = QStackedWidget()
        self.dashboard = DashboardPage(
            self.hosts,
            notify=self._notify,
            category_weights=self.settings.category_weights,
            warnings=self.warnings,
        )
        self.dashboard.scan_requested.connect(
            lambda: self._start_scan(self.hosts, "global", "manual")
        )
        self.dashboard.export_requested.connect(lambda: self.export_pdf())
        self.dashboard.open_reports_requested.connect(self._open_reports_folder)
        self.dashboard.warnings_requested.connect(self._show_warnings)
        self.dashboard.navigate_host.connect(self._navigate_to_host)
        self.dashboard.navigate_category.connect(self._navigate_to_category)
        self.stack.addWidget(self.dashboard)

        dash_item = QListWidgetItem("Dashboard")
        dash_item.setData(Qt.UserRole, None)
        dash_item.setToolTip("Dashboard")
        self.sidebar.addItem(dash_item)

        self.category_pages: dict[str, CategoryPage] = {}
        for category in self.categories:
            page = CategoryPage(
                category,
                notify=self._notify,
                topology_available=(
                    resolve_topology(self.settings, category.name) is not None
                ),
                initial_layout=self._prefs.value(
                    f"layout/{category.name}", "grid", type=str
                ),
                initial_filter=self._prefs.value(
                    f"filter/{category.name}", 0, type=int
                ),
            )
            page.scan_requested.connect(
                lambda p: self._start_scan(
                    p.category.hosts, f"categoria:{p.category.name}", "manual"
                )
            )
            page.topology_requested.connect(self._open_topology)
            self.category_pages[category.name] = page
            self.stack.addWidget(page)
            item = QListWidgetItem(category.name)
            item.setData(Qt.UserRole, category.name)
            item.setToolTip(category.name)
            self.sidebar.addItem(item)

        self.sidebar.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.sidebar.setCurrentRow(0)
        self._apply_sidebar_width()

        main_layout.addWidget(self.sidebar_container)
        main_layout.addWidget(self.stack, 1)
        self.setCentralWidget(central)

        try:
            local_ip = socket.gethostbyname(socket.gethostname())
        except OSError:
            local_ip = "desconhecido"
        self.statusBar().showMessage(
            f"Interface local: {local_ip} · Hostname: {socket.gethostname()} · "
            f"{len(self.hosts)} hosts cadastrados"
        )

        self.hud = ScanHUD(self)
        self.hud.cancel_requested.connect(self._cancel_scan)
        self._position_hud()

    # -- tema / sidebar / geometria ----------------------------------------
    def _apply_theme(self) -> None:
        from PySide6.QtWidgets import QApplication

        tokens = DARK if self._dark else LIGHT
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(build_qss(tokens))
        self.btn_theme.setText("Modo claro" if self._dark else "Modo escuro")
        self.dashboard.set_tokens(tokens)
        self._prefs.setValue("theme_dark", self._dark)

    def _toggle_theme(self) -> None:
        self._dark = not self._dark
        self._apply_theme()

    def _apply_sidebar_width(self) -> None:
        self.sidebar_container.setFixedWidth(64 if self._sidebar_collapsed else 330)
        self.btn_theme.setVisible(not self._sidebar_collapsed)
        self._refresh_sidebar_labels()

    def _toggle_sidebar(self) -> None:
        self._sidebar_collapsed = not self._sidebar_collapsed
        self._prefs.setValue("sidebar_collapsed", self._sidebar_collapsed)
        self._apply_sidebar_width()

    def _refresh_sidebar_labels(self) -> None:
        for index in range(self.sidebar.count()):
            item = self.sidebar.item(index)
            category_name = item.data(Qt.UserRole)
            if category_name is None:
                item.setText("◈" if self._sidebar_collapsed else "Dashboard")
                item.setToolTip("Dashboard")
                continue
            category = next(c for c in self.categories if c.name == category_name)
            offline = category.count(HostStatus.OFFLINE)
            health = ""
            if offline:
                health = f"  ·  {offline} offline"
            full = f"{category.name} ({category.total}){health}"
            item.setToolTip(full)
            if self._sidebar_collapsed:
                token = category.name.split()[0] if category.name.split() else "•"
                item.setText(token + (" !" if offline else ""))
            else:
                item.setText(full)

    def _restore_geometry(self) -> None:
        geometry = self._prefs.value("geometry")
        if geometry is not None:
            self.restoreGeometry(geometry)
        else:
            self.resize(1440, 900)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if hasattr(self, "hud"):
            self._position_hud()

    def _position_hud(self) -> None:
        self.hud.move(
            max(10, self.width() - self.hud.width() - 30),
            max(10, self.height() - self.hud.height() - 50),
        )

    # -- utilidades ---------------------------------------------------------
    def _notify(self, message: str) -> None:
        self.statusBar().showMessage(message, 4000)

    def _show_warnings(self) -> None:
        QMessageBox.information(
            self,
            "Avisos de configuração",
            "O config.json foi mantido como está. Confira estes pontos:\n\n- "
            + "\n- ".join(self.warnings),
        )

    def _navigate_to_host(self, host: Host) -> None:
        page = self.category_pages.get(host.category)
        if page is None:
            return
        self.stack.setCurrentWidget(page)
        for index in range(self.sidebar.count()):
            if self.sidebar.item(index).data(Qt.UserRole) == host.category:
                self.sidebar.setCurrentRow(index)
                break
        page.highlight_host(host)

    def _navigate_to_category(self, category_name: str) -> None:
        page = self.category_pages.get(category_name)
        if page is None:
            return
        self.stack.setCurrentWidget(page)
        for index in range(self.sidebar.count()):
            if self.sidebar.item(index).data(Qt.UserRole) == category_name:
                self.sidebar.setCurrentRow(index)
                break

    def _open_topology(self, page: CategoryPage) -> None:
        path = resolve_topology(self.settings, page.category.name)
        if path is None:
            QMessageBox.information(
                self,
                "Topologia",
                "Nenhuma topologia configurada para esta categoria.\n"
                "Defina o caminho em topology_map no settings.json.",
            )
            return
        if not path.is_file():
            QMessageBox.warning(
                self, "Topologia", f"Arquivo não encontrado:\n{path}"
            )
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _export_directory(self) -> Path:
        if self.settings.export_dir:
            return resolve_export_dir(self.settings)
        documents = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.DocumentsLocation
        )
        if documents:
            return Path(documents) / "NOC-EXPORTS"
        return resolve_export_dir(self.settings)

    def _open_reports_folder(self) -> None:
        directory = self._export_directory()
        directory.mkdir(parents=True, exist_ok=True)
        self._notify(f"Pasta de relatórios: {directory}")
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(directory)))

    def _refresh_dashboard(self) -> None:
        self.dashboard.refresh(
            last_result=self._last_result,
            next_schedule=self._next_schedule_text(),
        )

    # -- varredura ----------------------------------------------------------
    def start_boot_routine(self) -> None:
        if self._boot_scan_enabled:
            self._start_scan(self.hosts, "global", "boot")
        else:
            self._check_schedule()

    def _start_scan(
        self, hosts: Sequence[Host], scope: str, source: str
    ) -> None:
        if self.coordinator.is_scanning:
            if source == "scheduled":
                self._pending_scheduled = True
                log.info("Varredura agendada aguardando a atual terminar.")
            else:
                self._notify("Já existe uma varredura em andamento.")
            return
        asyncio.ensure_future(self._run_scan(list(hosts), scope, source))

    async def _run_scan(
        self, hosts: list[Host], scope: str, source: str
    ) -> None:
        scope_label = (
            "Varredura completa" if scope == "global" else f"Varredura: {scope}"
        )
        self._set_scanning_ui(True)
        self.hud.show_scan(scope_label, len(hosts))
        self._position_hud()
        self._scan_started_monotonic = time.monotonic()
        result: Optional[ScanResult] = None
        scan_started = True
        try:
            result = await self.coordinator.scan(
                hosts, scope, progress=self._on_progress
            )
        except ScanAlreadyRunning:
            scan_started = False  # não mexe no HUD/UI da varredura em curso
            self._notify("Já existe uma varredura em andamento.")
            return
        except Exception:
            log.exception("Erro inesperado durante a varredura")
            QMessageBox.critical(
                self,
                "Varredura",
                "Ocorreu um erro inesperado durante a varredura. "
                "Detalhes foram gravados no log do programa.",
            )
            return
        finally:
            if scan_started:
                # Aconteça o que acontecer, a interface destrava.
                self.hud.hide()
                self._set_scanning_ui(False)

        if result is None:
            return
        self._last_result = result
        metrics = summarize(hosts, self.settings.category_weights)
        try:
            self.history.record_scan(result, metrics)
            self.history.save_hosts(self.hosts)
        except Exception:
            log.exception("Erro ao gravar histórico")

        for page in self.category_pages.values():
            page.refresh_all()
        self._refresh_sidebar_labels()
        self._refresh_dashboard()

        if result.cancelled:
            self._notify(
                f"Varredura cancelada: {result.completed}/{result.total} "
                "hosts verificados. Nenhum relatório automático foi gerado."
            )
        else:
            self._notify(
                f"Varredura concluída: {result.completed}/{result.total} "
                f"em {result.duration_seconds:.0f}s."
            )

        # Relatório agendado: só de varredura global completa.
        scheduled_due = self._scheduled_due_today()
        if result.is_complete and scope == "global" and scheduled_due:
            if source in ("scheduled", "boot"):
                path = self.export_pdf(silent=True, result=result)
                if path is not None:
                    self.history.set_meta(
                        "last_scheduled_report",
                        datetime.now().date().isoformat(),
                    )
                else:
                    # Falhou: nao marca o dia como feito (senao o relatorio
                    # some em silencio), mas tambem nao entra em loop de
                    # varreduras tentando de novo a cada 20 segundos.
                    self._scheduled_report_failed_on = (
                        datetime.now().date().isoformat()
                    )
                self._pending_scheduled = False
                self._refresh_dashboard()
        elif source == "scheduled" and result.cancelled:
            # Não tenta de novo em loop no mesmo dia após cancelamento manual.
            self.history.set_meta(
                "last_scheduled_report", datetime.now().date().isoformat()
            )
            self._pending_scheduled = False

        if self._pending_scheduled and not self._closing:
            self._pending_scheduled = False
            if self._scheduled_due_today():
                self._start_scan(self.hosts, "global", "scheduled")

    def _on_progress(self, host: Host, completed: int, total: int) -> None:
        elapsed = time.monotonic() - self._scan_started_monotonic
        self.hud.update_progress(host, completed, total, elapsed)
        page = self.category_pages.get(host.category)
        if page is not None:
            page.update_host(host)
        if not self._dashboard_refresh_pending:
            self._dashboard_refresh_pending = True

            def refresh() -> None:
                self._dashboard_refresh_pending = False
                self._refresh_dashboard()
                self._refresh_sidebar_labels()

            QTimer.singleShot(300, refresh)

    def _set_scanning_ui(self, scanning: bool) -> None:
        self.dashboard.set_scanning(scanning)
        for page in self.category_pages.values():
            page.set_scanning(scanning)

    def _cancel_scan(self) -> None:
        self.hud.set_cancelling()
        self.coordinator.cancel()

    # -- agendamento ---------------------------------------------------------
    def _schedule_datetime(self, day_offset: int = 0) -> datetime:
        hour, minute = (int(part) for part in self.settings.schedule_time.split(":"))
        base = datetime.now() + timedelta(days=day_offset)
        return base.replace(hour=hour, minute=minute, second=0, microsecond=0)

    def _scheduled_due_today(self) -> bool:
        if not self.settings.schedule_enabled:
            return False
        today = datetime.now().date().isoformat()
        if self.history.get_meta("last_scheduled_report") == today:
            return False
        if self._scheduled_report_failed_on == today:
            return False
        return datetime.now() >= self._schedule_datetime()

    def _next_schedule_text(self) -> str:
        if not self.settings.schedule_enabled:
            return "desativado"
        today = datetime.now().date().isoformat()
        if (
            datetime.now() < self._schedule_datetime()
            and self.history.get_meta("last_scheduled_report") != today
        ):
            return f"hoje às {self.settings.schedule_time}"
        if self._scheduled_due_today():
            return "pendente (será gerado na próxima varredura completa)"
        if self._scheduled_report_failed_on == today:
            return (
                f"amanhã às {self.settings.schedule_time} "
                "(o de hoje falhou; gere o PDF manual)"
            )
        return f"amanhã às {self.settings.schedule_time}"

    def _check_schedule(self) -> None:
        # Inclui recuperação: se o PC estava desligado às 08:00 e o programa
        # abrir depois, o relatório do dia é gerado uma única vez.
        if self._closing or not self._scheduled_due_today():
            return
        self._start_scan(self.hosts, "global", "scheduled")

    # -- PDF ------------------------------------------------------------------
    def export_pdf(
        self, silent: bool = False, result: Optional[ScanResult] = None
    ) -> Optional[Path]:
        if self.coordinator.is_scanning:
            if not silent:
                QMessageBox.information(
                    self,
                    "Relatório",
                    "Aguarde a varredura terminar para gerar o PDF com um "
                    "retrato consistente da rede.",
                )
            return None
        directory = self._export_directory()
        try:
            directory.mkdir(parents=True, exist_ok=True)
            path = unique_path(directory, report_filename())
            build_pdf(
                path,
                self.hosts,
                result=result if result is not None else self._last_result,
                category_weights=self.settings.category_weights,
                warnings=self.warnings,
            )
            removed = cleanup_old_reports(
                directory, self.settings.report_retention_days
            )
            if removed:
                log.info("Retenção: %d relatório(s) antigo(s) removido(s).", removed)
        except Exception as exc:
            log.exception("Erro ao gerar PDF")
            # Mesmo no relatorio automatico (silent), a falha aparece:
            # PDF que nao gerou nao pode passar despercebido.
            QMessageBox.critical(
                self,
                "Relatório",
                f"Não foi possível gerar o PDF:\n{exc}\n\n"
                "Detalhes no log em %LOCALAPPDATA%\\NOC Monitor\\app.log",
            )
            return None
        log.info("Relatório gerado: %s", path)
        if silent:
            self._notify(f"Relatório automático gerado: {path.name}")
        else:
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Information)
            box.setWindowTitle("Relatório gerado")
            box.setText(f"PDF salvo em:\n{path}")
            btn_open = box.addButton(
                "Abrir PDF", QMessageBox.ButtonRole.AcceptRole
            )
            btn_folder = box.addButton(
                "Abrir pasta", QMessageBox.ButtonRole.ActionRole
            )
            box.addButton("Fechar", QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() is btn_open:
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
            elif box.clickedButton() is btn_folder:
                self._open_reports_folder()
        return path

    # -- fechamento -------------------------------------------------------------
    def closeEvent(self, event) -> None:  # noqa: N802
        self._closing = True
        self._scheduler_timer.stop()
        if self.coordinator.is_scanning:
            self.coordinator.cancel()
        self._prefs.setValue("geometry", self.saveGeometry())
        self._prefs.setValue("theme_dark", self._dark)
        self._prefs.setValue("sidebar_collapsed", self._sidebar_collapsed)
        for name, page in self.category_pages.items():
            self._prefs.setValue(f"layout/{name}", page.layout_mode)
            self._prefs.setValue(f"filter/{name}", page.filter_index)
        try:
            self.history.save_hosts(self.hosts)
        except Exception:
            log.exception("Erro ao salvar estado ao fechar")
        super().closeEvent(event)
