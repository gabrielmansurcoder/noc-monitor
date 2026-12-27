"""Temas claro/escuro a partir de um único modelo e tokens de cor.

Nenhum widget define cor fixa por conta própria: HUD, menus, cards e
métricas seguem o tema ativo.
"""
from __future__ import annotations

DARK = {
    "bg": "#0F172A", "surface": "#1E293B", "surface_alt": "#334155",
    "text": "#F8FAFC", "muted": "#94A3B8", "border": "#334155",
    "accent": "#3B82F6", "accent_hover": "#2563EB",
    "online": "#10B981", "unstable": "#F59E0B", "offline": "#EF4444",
    "unknown": "#64748B", "offline_bg": "#2D1A22", "unstable_bg": "#2D2410",
    "warning_bg": "#3A2E12", "warning_text": "#FCD34D",
}
LIGHT = {
    "bg": "#F8FAFC", "surface": "#FFFFFF", "surface_alt": "#E2E8F0",
    "text": "#0F172A", "muted": "#64748B", "border": "#E2E8F0",
    "accent": "#2563EB", "accent_hover": "#1D4ED8",
    "online": "#059669", "unstable": "#D97706", "offline": "#DC2626",
    "unknown": "#94A3B8", "offline_bg": "#FEF2F2", "unstable_bg": "#FFFBEB",
    "warning_bg": "#FFFBEB", "warning_text": "#92400E",
}


def build_qss(tokens: dict[str, str]) -> str:
    t = tokens
    return f"""
    * {{ font-family: 'Segoe UI', 'Inter', Arial, sans-serif; }}
    QMainWindow, QWidget#MainContent {{ background-color: {t['bg']}; color: {t['text']}; }}
    QWidget#SidebarContainer {{ background-color: {t['surface']};
        border-right: 1px solid {t['border']}; }}
    QListWidget {{ background-color: {t['surface']}; border: none; outline: 0; }}
    QListWidget::item {{ color: {t['muted']}; padding: 11px 14px;
        font-size: 12.5px; font-weight: bold; }}
    QListWidget::item:selected {{ background-color: {t['bg']}; color: {t['accent']};
        border-left: 4px solid {t['accent']}; }}
    QListWidget::item:hover:!selected {{ background-color: {t['bg']}; color: {t['text']}; }}
    QWidget#CardContainer, QWidget#MetricCard {{ background-color: {t['surface']};
        border-radius: 12px; border: 1px solid {t['border']}; }}
    QWidget#CardContainer:hover {{ border: 1px solid {t['accent']}; }}
    QWidget#CardContainer[state="offline"] {{ background-color: {t['offline_bg']};
        border: 1px solid {t['offline']}; }}
    QWidget#CardContainer[state="unstable"] {{ background-color: {t['unstable_bg']};
        border: 1px solid {t['unstable']}; }}
    QWidget#ScanHUD {{ background-color: {t['surface']};
        border: 2px solid {t['accent']}; border-radius: 12px; }}
    QWidget#WarningBanner {{ background-color: {t['warning_bg']};
        border: 1px solid {t['unstable']}; border-radius: 8px; }}
    QLabel {{ color: {t['text']}; background: transparent; }}
    QLabel#CardName {{ font-weight: bold; font-size: 14px; }}
    QLabel#CardIP {{ color: {t['muted']}; }}
    QLabel#Muted {{ color: {t['muted']}; font-size: 11px; }}
    QLabel#WarningText {{ color: {t['warning_text']}; font-weight: bold; }}
    QLabel#StatusOnline {{ color: {t['online']}; font-weight: bold; }}
    QLabel#StatusUnstable {{ color: {t['unstable']}; font-weight: bold; }}
    QLabel#StatusOffline {{ color: {t['offline']}; font-weight: bold; }}
    QLabel#StatusUnknown {{ color: {t['unknown']}; font-weight: bold; }}
    QPushButton {{ background-color: {t['accent']}; color: white;
        border: none; border-radius: 8px; padding: 9px 16px; font-weight: bold; }}
    QPushButton:hover {{ background-color: {t['accent_hover']}; }}
    QPushButton:disabled {{ background-color: {t['surface_alt']}; color: {t['muted']}; }}
    QPushButton#BtnCancel {{ background-color: {t['offline']}; }}
    QPushButton#BtnGlobalScan {{ background-color: {t['unstable']}; color: #111827; }}
    QPushButton#BtnPDF {{ background-color: {t['online']}; }}
    QPushButton#BtnSecondary {{ background-color: {t['surface_alt']}; color: {t['text']}; }}
    QPushButton#BtnToggle {{ background: transparent; color: {t['text']};
        font-size: 22px; padding: 4px; }}
    QComboBox, QLineEdit {{ background-color: {t['surface']}; color: {t['text']};
        border: 1px solid {t['border']}; border-radius: 8px; padding: 9px 12px; }}
    QComboBox QAbstractItemView {{ background-color: {t['surface']}; color: {t['text']};
        selection-background-color: {t['accent']}; selection-color: white; }}
    QTableWidget {{ background-color: {t['surface']}; color: {t['text']};
        border: 1px solid {t['border']}; border-radius: 8px;
        gridline-color: {t['border']}; selection-background-color: {t['accent']};
        selection-color: white; }}
    QHeaderView::section {{ background-color: {t['bg']}; color: {t['text']};
        font-weight: bold; font-size: 12px; border: none; padding: 7px 5px; }}
    QMenu {{ background-color: {t['surface']}; color: {t['text']};
        border: 1px solid {t['border']}; padding: 4px; }}
    QMenu::item {{ padding: 7px 22px; border-radius: 4px; }}
    QMenu::item:selected {{ background-color: {t['accent']}; color: white; }}
    QToolTip {{ background-color: {t['surface']}; color: {t['text']};
        border: 1px solid {t['border']}; padding: 6px; }}
    QProgressBar {{ border: none; border-radius: 6px; background-color: {t['bg']};
        color: {t['text']}; text-align: center; font-weight: bold; min-height: 18px; }}
    QProgressBar::chunk {{ background-color: {t['online']}; border-radius: 6px; }}
    QStatusBar {{ background-color: {t['surface']}; color: {t['muted']}; }}
    QScrollBar:vertical {{ border: none; background: transparent; width: 8px; }}
    QScrollBar::handle:vertical {{ background: {t['muted']};
        border-radius: 4px; min-height: 24px; }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
        border: none; background: none; }}
    QScrollBar:horizontal {{ border: none; background: transparent; height: 8px; }}
    QScrollBar::handle:horizontal {{ background: {t['muted']};
        border-radius: 4px; min-width: 24px; }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
        border: none; background: none; }}
    """
