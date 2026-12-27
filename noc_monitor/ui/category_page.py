"""Página de uma categoria: cards ou lista, filtro, topologia e varredura."""
from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QCursor, QFont
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..models import Category, Host, HostStatus, format_datetime, format_latency
from .common import host_id_at, make_host_menu, make_table, set_cell, status_text
from .widgets import FlowGridWidget, HostCard

_FILTERS: list[tuple[str, Optional[HostStatus]]] = [
    ("Todos os ativos", None),
    ("Apenas online", HostStatus.ONLINE),
    ("Apenas offline", HostStatus.OFFLINE),
    ("Apenas desconhecidos", HostStatus.UNKNOWN),
]


class CategoryPage(QWidget):
    scan_requested = Signal(object)       # CategoryPage
    topology_requested = Signal(object)   # CategoryPage

    def __init__(
        self,
        category: Category,
        *,
        notify: Callable[[str], None],
        topology_available: bool,
        initial_layout: str = "grid",
        initial_filter: int = 0,
    ) -> None:
        super().__init__()
        self.category = category
        self._notify = notify
        self._hosts_by_id = {host.host_id: host for host in category.hosts}
        self._build_ui(topology_available)
        self.combo_filter.setCurrentIndex(
            max(0, min(initial_filter, len(_FILTERS) - 1))
        )
        if initial_layout == "list":
            self._show_list()
        self.apply_filter()
        self.refresh_counts()

    # -- construção -------------------------------------------------------
    def _build_ui(self, topology_available: bool) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)

        header = QHBoxLayout()
        title_box = QVBoxLayout()
        title = QLabel(self.category.name)
        title.setFont(QFont("Segoe UI", 19, QFont.Bold))
        title.setWordWrap(True)
        self.lbl_counts = QLabel()
        self.lbl_counts.setObjectName("Muted")
        self.lbl_counts.setWordWrap(True)
        title_box.addWidget(title)
        title_box.addWidget(self.lbl_counts)
        header.addLayout(title_box)
        header.addStretch()

        self.btn_layout = QPushButton("Modo lista")
        self.btn_layout.setObjectName("BtnSecondary")
        self.btn_layout.setCursor(QCursor(Qt.PointingHandCursor))
        self.btn_layout.clicked.connect(self.toggle_layout)

        self.btn_topology = QPushButton("Abrir topologia")
        self.btn_topology.setObjectName("BtnSecondary")
        self.btn_topology.setCursor(QCursor(Qt.PointingHandCursor))
        self.btn_topology.setEnabled(topology_available)
        self.btn_topology.setToolTip(
            "Abrir o diagrama desta categoria"
            if topology_available
            else "Nenhuma topologia configurada para esta categoria "
                 "(veja topology_map no settings.json)"
        )
        self.btn_topology.clicked.connect(lambda: self.topology_requested.emit(self))

        self.combo_filter = QComboBox()
        self.combo_filter.addItems([label for label, _ in _FILTERS])
        self.combo_filter.setCursor(QCursor(Qt.PointingHandCursor))
        self.combo_filter.currentIndexChanged.connect(lambda _i: self.apply_filter())

        self.btn_scan = QPushButton("Varredura da categoria")
        self.btn_scan.setCursor(QCursor(Qt.PointingHandCursor))
        self.btn_scan.clicked.connect(lambda: self.scan_requested.emit(self))

        header.addWidget(self.btn_layout)
        header.addWidget(self.btn_topology)
        header.addWidget(self.combo_filter)
        header.addWidget(self.btn_scan)
        layout.addLayout(header)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet(
            "QScrollArea { border: none; background: transparent; }"
            "QScrollArea > QWidget > QWidget { background: transparent; }"
        )
        self.scroll.viewport().setAutoFillBackground(False)
        self.cards = [HostCard(host, self._notify) for host in self.category.hosts]
        self._cards_by_id = {card.host.host_id: card for card in self.cards}
        self.flow = FlowGridWidget(self.cards)
        self.flow.setObjectName("MainContent")
        self.scroll.setWidget(self.flow)
        layout.addWidget(self.scroll)

        self.table = make_table(
            ["Status", "Dispositivo", "Endereço IP", "Tempo de resposta",
             "Última verificação"]
        )
        self.table.setRowCount(len(self.category.hosts))
        self._row_by_id: dict[int, int] = {}
        for row, host in enumerate(self.category.hosts):
            self._row_by_id[host.host_id] = row
            self._fill_row(host)
        self.table.customContextMenuRequested.connect(self._table_menu)
        self.table.hide()
        layout.addWidget(self.table)

    # -- tabela (atualizada por linha, nunca reconstruída) ----------------
    def _fill_row(self, host: Host) -> None:
        row = self._row_by_id[host.host_id]
        sorting = self.table.isSortingEnabled()
        self.table.setSortingEnabled(False)
        try:
            set_cell(self.table, row, 0, status_text(host),
                     host.status.value, host.host_id)
            set_cell(self.table, row, 1, host.name, host.name.casefold())
            set_cell(self.table, row, 2, host.ip, host.ip)
            latency = host.latency_ms if host.is_online else None
            set_cell(self.table, row, 3,
                     format_latency(latency) if latency is not None else "—",
                     latency if latency is not None else float("inf"))
            set_cell(self.table, row, 4, format_datetime(host.last_checked),
                     host.last_checked.timestamp() if host.last_checked else 0)
        finally:
            self.table.setSortingEnabled(sorting)

    def _table_menu(self, pos) -> None:
        item = self.table.itemAt(pos)
        if item is None:
            return
        host_id = host_id_at(self.table, item.row())
        host = self._hosts_by_id.get(host_id) if host_id else None
        if host is None:
            return
        menu = make_host_menu(self.table, host, self._notify)
        menu.exec(self.table.viewport().mapToGlobal(pos))

    # -- comportamento ----------------------------------------------------
    @property
    def layout_mode(self) -> str:
        return "list" if self.table.isVisible() else "grid"

    @property
    def filter_index(self) -> int:
        return self.combo_filter.currentIndex()

    def _show_list(self) -> None:
        self.scroll.hide()
        self.table.show()
        self.btn_layout.setText("Modo grade")

    def toggle_layout(self) -> None:
        if self.table.isVisible():
            self.table.hide()
            self.scroll.show()
            self.btn_layout.setText("Modo lista")
            self.flow.update_layout(force=True)
        else:
            self._show_list()
        self.apply_filter()

    def _visible(self, host: Host) -> bool:
        wanted = _FILTERS[self.combo_filter.currentIndex()][1]
        return wanted is None or host.status is wanted

    def apply_filter(self) -> None:
        for card in self.cards:
            card.setVisible(self._visible(card.host))
        # Linhas são apenas ocultadas: seleção e rolagem sobrevivem.
        for host in self.category.hosts:
            self.table.setRowHidden(
                self._row_by_id[host.host_id], not self._visible(host)
            )
        self.flow.update_layout()

    def refresh_counts(self) -> None:
        cat = self.category
        self.lbl_counts.setText(
            f"{cat.total} ativos · {cat.count(HostStatus.ONLINE)} online · "
            f"{cat.count(HostStatus.OFFLINE)} offline · "
            f"{cat.count(HostStatus.UNKNOWN)} desconhecidos"
        )

    def update_host(self, host: Host) -> None:
        card = self._cards_by_id.get(host.host_id)
        if card is not None:
            card.update_from_host()
            card.setVisible(self._visible(host))
        if host.host_id in self._row_by_id:
            self._fill_row(host)
            self.table.setRowHidden(
                self._row_by_id[host.host_id], not self._visible(host)
            )
        self.refresh_counts()

    def refresh_all(self) -> None:
        for host in self.category.hosts:
            card = self._cards_by_id.get(host.host_id)
            if card is not None:
                card.update_from_host()
            self._fill_row(host)
        self.apply_filter()
        self.refresh_counts()

    def set_scanning(self, scanning: bool) -> None:
        # Só a varredura trava. Navegar, filtrar e consultar continua livre.
        self.btn_scan.setEnabled(not scanning)

    def highlight_host(self, host: Host) -> None:
        if not self._visible(host):
            self.combo_filter.setCurrentIndex(0)
        if self.table.isVisible():
            row = self._row_by_id[host.host_id]
            self.table.selectRow(row)
            item = self.table.item(row, 0)
            if item is not None:
                self.table.scrollToItem(item)
        else:
            card = self._cards_by_id[host.host_id]
            self.scroll.ensureWidgetVisible(card)
            card.setFocus()
