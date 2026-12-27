"""Utilidades compartilhadas da interface: tabelas e menu de IP."""
from __future__ import annotations

import ipaddress
import platform
import subprocess
from typing import Callable, Optional

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QAction, QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QAbstractItemView,
    QHeaderView,
    QMenu,
    QTableWidget,
    QTableWidgetItem,
    QWidget,
)

from ..models import Host, HostStatus

STATUS_ICON = {
    HostStatus.ONLINE: "●",
    HostStatus.OFFLINE: "●",
    HostStatus.UNKNOWN: "○",
}


def status_text(host: Host) -> str:
    return f"{STATUS_ICON[host.status]} {host.status.label}"


class SortableItem(QTableWidgetItem):
    """Item que ordena pelo valor real (número/data), não pelo texto."""

    def __lt__(self, other: QTableWidgetItem) -> bool:
        mine = self.data(Qt.UserRole)
        theirs = other.data(Qt.UserRole)
        if mine is not None and theirs is not None:
            try:
                return mine < theirs
            except TypeError:
                pass
        return super().__lt__(other)


def set_cell(
    table: QTableWidget,
    row: int,
    column: int,
    text: str,
    sort_value=None,
    host_id: Optional[int] = None,
) -> None:
    item = table.item(row, column)
    if item is None:
        item = SortableItem()
        table.setItem(row, column, item)
    item.setText(text)
    item.setToolTip(text)
    item.setData(Qt.UserRole, sort_value)
    if host_id is not None:
        item.setData(Qt.UserRole + 1, host_id)


def make_table(headers: list[str]) -> QTableWidget:
    table = QTableWidget()
    table.setColumnCount(len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setSelectionMode(QAbstractItemView.SingleSelection)
    table.setSortingEnabled(True)
    table.verticalHeader().setVisible(False)
    table.setContextMenuPolicy(Qt.CustomContextMenu)
    return table


def host_id_at(table: QTableWidget, row: int) -> Optional[int]:
    item = table.item(row, 0)
    if item is None:
        return None
    value = item.data(Qt.UserRole + 1)
    return int(value) if value is not None else None


def open_terminal_ping(ip: str) -> None:
    ipaddress.ip_address(ip)  # nunca passa texto livre para o terminal
    if platform.system() == "Windows":
        subprocess.Popen(["cmd.exe", "/c", "start", "ping", "-t", ip])
    elif platform.system() == "Darwin":
        subprocess.Popen(["open", "-a", "Terminal", "ping", ip])
    else:
        subprocess.Popen(["x-terminal-emulator", "-e", "ping", ip])


def make_host_menu(
    parent: QWidget,
    host: Host,
    notify: Callable[[str], None],
    on_navigate: Optional[Callable[[Host], None]] = None,
) -> QMenu:
    menu = QMenu(parent)
    if on_navigate is not None:
        action_go = QAction("Ir para o dispositivo", parent)
        action_go.triggered.connect(lambda: on_navigate(host))
        menu.addAction(action_go)
        menu.addSeparator()

    action_copy = QAction("Copiar IP", parent)

    def copy_ip() -> None:
        QApplication.clipboard().setText(host.ip)
        notify(f"IP copiado: {host.ip}")

    action_copy.triggered.connect(copy_ip)
    menu.addAction(action_copy)

    for label, scheme in (("Abrir no navegador (HTTP)", "http"),
                          ("Abrir no navegador (HTTPS)", "https")):
        action = QAction(label, parent)
        action.triggered.connect(
            lambda _checked=False, s=scheme: QDesktopServices.openUrl(
                QUrl(f"{s}://{host.ip}")
            )
        )
        menu.addAction(action)

    action_ping = QAction("Ping contínuo (terminal)", parent)
    action_ping.triggered.connect(lambda: open_terminal_ping(host.ip))
    menu.addAction(action_ping)
    return menu
