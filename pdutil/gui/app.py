"""Point d'entrée de l'interface graphique."""
from __future__ import annotations

import os
import sys

from .. import APP_NAME, bridge

STYLE = """
* { font-family: "Segoe UI Variable Text", "Segoe UI", sans-serif; font-size: 10pt; color: #1f2937; }
QMainWindow, #welcome { background: #f3f4f8; }
QMainWindow::separator { background: #e5e7eb; width: 1px; height: 1px; }

/* barre du haut */
QToolBar#header { background: #ffffff; border: none; border-bottom: 1px solid #e5e7eb; padding: 6px 10px;
                  spacing: 4px; }
QLabel#brand { font-size: 13pt; font-weight: 700; color: #111827; padding: 0 10px 0 6px; }
QToolBar#props { background: #fafafb; border: none; border-bottom: 1px solid #e5e7eb; padding: 3px 10px;
                 spacing: 6px; }
QLabel#toolTitle { font-weight: 700; color: #4f46e5; padding-right: 8px; }
QToolBar#rail { background: #ffffff; border: none; border-right: 1px solid #e5e7eb; padding: 6px 4px; spacing: 1px; }
QToolBar::separator { background: #e5e7eb; width: 1px; height: 1px; margin: 6px 6px; }
QToolBar#rail::separator { height: 1px; margin: 3px 4px; }

QToolButton { border: 1px solid transparent; border-radius: 8px; padding: 5px 7px; background: transparent; }
QToolButton:hover { background: #eef2ff; border-color: #e0e7ff; }
QToolButton:pressed { background: #e0e7ff; }
QToolButton:checked { background: #e0e7ff; border-color: #c7d2fe; }
QToolButton:disabled { color: #9ca3af; }
QToolBar#rail QToolButton { padding: 3px; border-radius: 8px; }
QToolBar#rail QToolButton:checked { background: #e0e7ff; border: 1px solid #818cf8; }
QToolButton#chip { background: #f0fdf4; border: 1px solid #bbf7d0; border-radius: 13px; padding: 4px 12px;
                   color: #166534; font-weight: 600; }
QToolButton#chip:hover { background: #dcfce7; }
QToolButton#reviewBtn { padding: 5px 10px; }
QToolButton::menu-button { border: none; width: 14px; }

QPushButton { background: #ffffff; border: 1px solid #d1d5db; border-radius: 7px; padding: 5px 12px; }
QPushButton:hover { background: #f9fafb; border-color: #9ca3af; }
QPushButton:pressed { background: #f3f4f6; }
QPushButton:disabled { color: #9ca3af; background: #f9fafb; border-color: #e5e7eb; }
QPushButton[kind="primary"] { background: #4f46e5; color: white; border-color: #4338ca; font-weight: 600; }
QPushButton[kind="primary"]:hover { background: #4338ca; }
QPushButton[kind="primary"]:disabled { background: #c7d2fe; color: white; border-color: #c7d2fe; }
QPushButton[kind="ghost"] { border-color: transparent; background: transparent; color: #374151; padding: 4px 8px; }
QPushButton[kind="ghost"]:hover { background: #eef2ff; color: #4338ca; }
QPushButton[kind="danger"] { border-color: transparent; background: transparent; color: #b91c1c; padding: 4px 8px; }
QPushButton[kind="danger"]:hover { background: #fee2e2; }

QComboBox, QSpinBox, QDoubleSpinBox, QLineEdit, QPlainTextEdit, QTextEdit {
    background: #ffffff; border: 1px solid #d1d5db; border-radius: 7px; padding: 3px 8px;
    selection-background-color: #c7d2fe; selection-color: #111827; }
QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover, QLineEdit:hover { border-color: #a5b4fc; }
QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QLineEdit:focus, QPlainTextEdit:focus { border-color: #6366f1; }
QComboBox::drop-down { border: none; width: 18px; }
QComboBox QAbstractItemView { border: 1px solid #e5e7eb; border-radius: 6px; background: white;
                              selection-background-color: #eef2ff; selection-color: #1f2937; }

QDockWidget { titlebar-close-icon: none; }
QDockWidget::title { background: #ffffff; padding: 9px 12px; border-bottom: 1px solid #e5e7eb;
                     font-weight: 700; text-align: left; }
QDockWidget > QWidget { background: #f8f9fb; }

QListWidget { background: #f8f9fb; border: none; outline: none; }
QListWidget#reviewList::item, QListWidget#reviewList::item:selected, QListWidget#reviewList::item:hover {
    background: transparent; border: none; }

QMenuBar { background: #ffffff; border-bottom: 1px solid #f0f1f4; padding: 2px 6px; }
QMenuBar::item { padding: 4px 10px; border-radius: 6px; background: transparent; }
QMenuBar::item:selected { background: #eef2ff; }
QMenu { background: #ffffff; border: 1px solid #e5e7eb; border-radius: 10px; padding: 6px; }
QMenu::item { padding: 6px 26px 6px 12px; border-radius: 6px; }
QMenu::item:selected { background: #eef2ff; color: #312e81; }
QMenu::item:disabled { color: #9ca3af; }
QMenu::separator { height: 1px; background: #eef0f3; margin: 5px 8px; }
QMenu::icon { padding-left: 8px; }

QStatusBar { background: #ffffff; border-top: 1px solid #e5e7eb; color: #6b7280; }
QStatusBar::item { border: none; }
QLabel#statusChip { color: #4b5563; padding: 0 10px; }
QLabel#muted { color: #6b7280; }
QLabel#sectionTitle { color: #6b7280; font-weight: 600; font-size: 9pt; padding-top: 8px; }

QScrollBar:vertical { background: transparent; width: 11px; margin: 2px; }
QScrollBar:horizontal { background: transparent; height: 11px; margin: 2px; }
QScrollBar::handle { background: #cbd0d8; border-radius: 4px; min-height: 30px; min-width: 30px; }
QScrollBar::handle:hover { background: #9aa1ad; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }

QToolTip { background: #111827; color: #f9fafb; border: none; border-radius: 6px; padding: 6px 8px; }
QToolTip * { color: #f9fafb; }

#welcomeCard { background: #ffffff; border: 1px solid #e5e7eb; border-radius: 18px; }
QLabel#welcomeTitle { font-size: 24pt; font-weight: 800; color: #111827; }
QLabel#welcomeSub { color: #6b7280; font-size: 11pt; padding-bottom: 6px; }
QToolButton#bigAction { background: #f8f9ff; border: 1px solid #e0e7ff; border-radius: 14px; padding: 14px;
                        font-weight: 600; color: #312e81; }
QToolButton#bigAction:hover { background: #eef2ff; border-color: #a5b4fc; }
QPushButton#recentItem { text-align: left; border: none; border-radius: 8px; padding: 7px 10px; color: #374151;
                         background: transparent; }
QPushButton#recentItem:hover { background: #f3f4f8; color: #312e81; }
QDialog { background: #ffffff; }
QHeaderView::section { background: #f8f9fb; border: none; border-bottom: 1px solid #e5e7eb; padding: 6px;
                       font-weight: 600; }
QTableWidget { border: 1px solid #e5e7eb; border-radius: 8px; gridline-color: #f0f1f4; }
"""


def _parse(argv: list[str]) -> tuple[str, str | None, int]:
    """(mode, fichier, page). mode : view (lecteur rapide), edit (éditeur) ou app (éditeur sans fichier)."""
    mode = "view" if "--view" in argv else "edit" if "--edit" in argv else None
    page = 0
    for a in argv:
        if a.startswith("--page="):
            try:
                page = max(0, int(a.split("=", 1)[1]) - 1)
            except ValueError:
                pass
    file_arg = next((a for a in argv if not a.startswith("-") and os.path.exists(a)), None)
    file_arg = os.path.abspath(file_arg) if file_arg else None
    if mode is None:
        mode = "edit" if file_arg else "app"
    if mode == "view" and not (file_arg and file_arg.lower().endswith(".pdf")):
        mode = "edit" if file_arg else "app"
    return mode, file_arg, page


def _setup_app(style: bool = True):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QPalette
    from PySide6.QtWidgets import QApplication
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(APP_NAME)
    app.setStyle("Fusion")
    pal = app.palette()
    pal.setColor(QPalette.Highlight, QColor("#4f46e5"))
    pal.setColor(QPalette.Window, QColor("#f3f4f8"))
    pal.setColor(QPalette.Base, QColor("#ffffff"))
    pal.setColor(QPalette.ToolTipBase, QColor("#111827"))
    pal.setColor(QPalette.ToolTipText, QColor("#f9fafb"))
    app.setPalette(pal)
    if style:  # la feuille de style de l'éditeur coûte ~0,4 s au 1er affichage : le lecteur s'en passe
        app.setStyleSheet(STYLE)
    return app


def main() -> int:
    if "--set-default" in sys.argv:  # lancé par l'installateur : fenêtre Windows de choix du lecteur PDF
        from .. import winassoc
        if not winassoc.is_default():
            winassoc.ask_default()
        return 0
    mode, file_arg, page = _parse(sys.argv[1:])

    # Instance unique : si PDUtil tourne déjà, on lui confie le fichier (sans charger Qt : quasi instantané).
    if bridge.is_running():
        try:
            if mode == "view":
                bridge.call("view", {"path": file_arg, "page": page}, timeout=30)
            elif mode == "edit":
                bridge.call("edit", {"path": file_arg, "page": page}, timeout=3600)
            else:
                bridge.call("show", timeout=10)
            return 0
        except bridge.BridgeError:
            pass

    app = _setup_app(style=mode != "view")
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QMessageBox
    from .controller import AppController
    ctrl = AppController()
    if mode == "view":
        # lecteur d'abord (affiché au plus vite), le reste ensuite
        ctrl.open_reader(file_arg, page)
        QTimer.singleShot(0, ctrl.start_bridge)
        if not ctrl.readers:
            return 0
    else:
        ctrl.start_bridge()
        from .icons import icon
        app.setWindowIcon(icon("app"))
        try:
            w = ctrl.ensure_main()
        except Exception as e:  # noqa: BLE001
            QMessageBox.critical(None, APP_NAME, f"Erreur au démarrage : {e}")
            return 1
        if file_arg:
            w.open_path(file_arg, ask=False)
            if page:
                w.view.goto(page)
    if mode == "view":
        QTimer.singleShot(300, lambda: _late_icon(app))
    return app.exec()


def _late_icon(app):
    from .icons import icon
    app.setWindowIcon(icon("app"))


if __name__ == "__main__":
    sys.exit(main())
