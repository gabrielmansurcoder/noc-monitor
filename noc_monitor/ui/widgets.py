"""Widgets reutilizáveis: gráfico de disponibilidade, card, grade e HUD."""
from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QCursor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QStyle,
    QStyleOption,
    QVBoxLayout,
    QWidget,
)

from ..models import Host, HostStatus, format_datetime, format_latency
from .common import make_host_menu, status_text
from .theme import DARK


class AvailabilityChart(QWidget):
    """Donut com online/offline/não verificado e valor no centro.

    Antes da primeira verificação mostra um anel cinza com "—", nunca um
    círculo vermelho de 0% como se a rede inteira estivesse fora.
    """

    def __init__(self) -> None:
        super().__init__()
        self.setFixedSize(132, 132)
        self._segments: list[tuple[int, str]] = []
        self._center = "—"
        self._surface = DARK["surface"]
        self._text = DARK["text"]
        self.setAccessibleName("Gráfico de disponibilidade")

    def set_data(self, online: int, offline: int, unknown: int,
                 tokens: dict[str, str]) -> None:
        self._surface = tokens["surface"]
        self._text = tokens["text"]
        self._segments = [
            (online, tokens["online"]),
            (offline, tokens["offline"]),
            (unknown, tokens["unknown"]),
        ]
        checked = online + offline
        self._center = f"{online / checked * 100:.1f}%" if checked else "—"
        self.setToolTip(
            f"Online: {online}\nOffline: {offline}\n"
            f"Não verificados: {unknown}"
        )
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802 (API do Qt)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(10, 10, 112, 112)
        total = sum(count for count, _ in self._segments)
        painter.setPen(Qt.NoPen)
        if total == 0:
            painter.setBrush(QBrush(QColor(DARK["unknown"])))
            painter.drawEllipse(rect)
        else:
            start = 90 * 16
            for count, color in self._segments:
                if count == 0:
                    continue
                span = int(count / total * 360 * 16)
                painter.setBrush(QBrush(QColor(color)))
                painter.drawPie(rect, start, -span)
                start -= span
        painter.setBrush(QBrush(QColor(self._surface)))
        painter.drawEllipse(QRectF(38, 38, 56, 56))
        painter.setPen(QPen(QColor(self._text)))
        painter.setFont(QFont("Segoe UI", 13, QFont.Bold))
        painter.drawText(rect, Qt.AlignCenter, self._center)


class _ClickableLabel(QLabel):
    """QLabel clicável de verdade (subclasse, não monkey-patch de método)."""

    clicked = Signal(object)  # QMouseEvent

    def mousePressEvent(self, event) -> None:  # noqa: N802
        self.clicked.emit(event)
        super().mousePressEvent(event)


class HostCard(QWidget):
    def __init__(self, host: Host, notify: Callable[[str], None]) -> None:
        super().__init__()
        self.host = host
        self._notify = notify
        self.setObjectName("CardContainer")
        self.setFixedHeight(138)
        self.setMinimumWidth(260)
        self.setMaximumWidth(560)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(15, 13, 15, 13)
        layout.setSpacing(4)

        self.lbl_name = QLabel(host.name)
        self.lbl_name.setObjectName("CardName")
        self.lbl_name.setWordWrap(True)

        self.lbl_ip = _ClickableLabel(host.ip)
        self.lbl_ip.setObjectName("CardIP")
        self.lbl_ip.setCursor(QCursor(Qt.PointingHandCursor))
        self.lbl_ip.setToolTip("Clique para opções de IP")
        self.lbl_ip.clicked.connect(self._ip_clicked)

        status_row = QHBoxLayout()
        self.lbl_status = QLabel()
        self.lbl_latency = QLabel()
        self.lbl_latency.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        status_row.addWidget(self.lbl_status)
        status_row.addWidget(self.lbl_latency)

        self.lbl_checked = QLabel()
        self.lbl_checked.setObjectName("Muted")

        layout.addWidget(self.lbl_name)
        layout.addWidget(self.lbl_ip)
        layout.addLayout(status_row)
        layout.addWidget(self.lbl_checked)
        self.update_from_host()

    def _ip_clicked(self, event) -> None:
        menu = make_host_menu(self, self.host, self._notify)
        menu.exec(event.globalPos())

    def paintEvent(self, event) -> None:  # noqa: N802
        option = QStyleOption()
        option.initFrom(self)
        painter = QPainter(self)
        self.style().drawPrimitive(QStyle.PE_Widget, option, painter, self)

    def update_from_host(self) -> None:
        host = self.host
        self.lbl_status.setText(status_text(host))
        self.lbl_status.setObjectName(
            {
                HostStatus.ONLINE: "StatusOnline",
                HostStatus.OFFLINE: "StatusOffline",
                HostStatus.UNKNOWN: "StatusUnknown",
            }[host.status]
        )
        if host.is_online:
            self.lbl_latency.setText(format_latency(host.latency_ms))
        elif host.status is HostStatus.UNKNOWN:
            self.lbl_latency.setText("Aguardando")
        else:
            self.lbl_latency.setText("Sem resposta")
        checked = format_datetime(host.last_checked)
        self.lbl_checked.setText(
            f"Verificado: {checked}" if host.last_checked else "Ainda não verificado"
        )
        self.setToolTip(
            f"{host.name}\n{host.ip}\nCategoria: {host.category}\n"
            f"Status: {host.status.label}\n"
            f"Falhas consecutivas: {host.consecutive_fails}\n"
            f"Última verificação: {checked}"
        )
        self.setAccessibleName(f"{host.name}, {host.status.label}")
        if self.property("state") != host.status.value:
            self.setProperty("state", host.status.value)
            self.style().unpolish(self)
            self.style().polish(self)
        # objectName do status pode ter mudado: reaplica o estilo do rótulo.
        self.lbl_status.style().unpolish(self.lbl_status)
        self.lbl_status.style().polish(self.lbl_status)


class FlowGridWidget(QWidget):
    """Grade fluida que só refaz o layout quando as colunas/visíveis mudam."""

    CARD_WIDTH = 275

    def __init__(self, cards: list[HostCard]) -> None:
        super().__init__()
        self.cards = cards
        self.grid = QGridLayout(self)
        self.grid.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.grid.setSpacing(15)
        self._last_signature: Optional[tuple] = None
        self._resize_timer = QTimer(self)
        self._resize_timer.setSingleShot(True)
        self._resize_timer.setInterval(90)
        self._resize_timer.timeout.connect(lambda: self.update_layout())
        self.update_layout(1200, force=True)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._resize_timer.start()  # debounce: não relayouta a cada pixel

    def update_layout(self, width: Optional[int] = None, force: bool = False) -> None:
        width = width if width is not None else max(self.width(), 1)
        visible = [card for card in self.cards if not card.isHidden()]
        max_cols = max(1, width // self.CARD_WIDTH)
        signature = (max_cols, tuple(card.host.host_id for card in visible))
        if not force and signature == self._last_signature:
            return
        self._last_signature = signature

        while self.grid.count():
            self.grid.takeAt(0)
        for index, card in enumerate(visible):
            row, col = divmod(index, max_cols)
            self.grid.addWidget(card, row, col)
        for col in range(max_cols):
            self.grid.setColumnStretch(col, 1)


class ScanHUD(QWidget):
    """Progresso flutuante com cancelamento real da varredura."""

    cancel_requested = Signal()

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("ScanHUD")
        self.setFixedSize(360, 150)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)

        self.lbl_info = QLabel("Preparando varredura...")
        self.lbl_info.setFont(QFont("Segoe UI", 11, QFont.Bold))
        self.lbl_info.setWordWrap(True)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.btn_cancel = QPushButton("Cancelar varredura")
        self.btn_cancel.setObjectName("BtnCancel")
        self.btn_cancel.setCursor(QCursor(Qt.PointingHandCursor))
        self.btn_cancel.clicked.connect(self.cancel_requested.emit)

        layout.addWidget(self.lbl_info)
        layout.addWidget(self.progress)
        layout.addWidget(self.btn_cancel)
        self.hide()

    def show_scan(self, scope_label: str, total: int) -> None:
        self.lbl_info.setText(f"{scope_label}: 0/{total}")
        self.progress.setValue(0)
        self.btn_cancel.setEnabled(True)
        self.show()
        self.raise_()

    def update_progress(self, host: Host, completed: int, total: int,
                        elapsed_seconds: float) -> None:
        pct = int(completed / total * 100) if total else 100
        self.progress.setValue(pct)
        eta = ""
        if completed and completed < total:
            remaining = elapsed_seconds / completed * (total - completed)
            eta = f" · restam ~{remaining:.0f}s"
        self.lbl_info.setText(
            f"Verificando {completed}/{total}{eta}\nÚltimo: {host.name}"
        )

    def set_cancelling(self) -> None:
        self.lbl_info.setText("Cancelando...")
        self.btn_cancel.setEnabled(False)
