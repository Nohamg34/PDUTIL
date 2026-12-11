"""Point d'entrée de l'interface graphique."""
from __future__ import annotations

import os
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QMessageBox

from .. import APP_NAME, bridge

STYLE = """
QMainWindow { background: #f4f6f8; }
QToolBar { background: #ffffff; border: none; border-bottom: 1px solid #dde2e7; spacing: 3px; padding: 3px; }
QToolButton { border-radius: 5px; padding: 3px; }
QToolButton:hover { background: #e3f2fd; }
QToolButton:checked { background: #bbdefb; }
QDockWidget::title { padding: 6px; background: #eceff1; font-weight: 600; }
QStatusBar { background: #ffffff; border-top: 1px solid #dde2e7; }
QMenu::item:selected { background: #bbdefb; color: black; }
"""


def main() -> int:
    file_arg = next((a for a in sys.argv[1:] if not a.startswith("-") and os.path.exists(a)), None)
    file_arg = os.path.abspath(file_arg) if file_arg else None

    # Instance unique : si PDUtil tourne déjà, on lui confie le fichier.
    if bridge.is_running():
        try:
            if file_arg:
                bridge.call("open_interactive", {"path": file_arg}, timeout=3600)
            else:
                bridge.call("show", timeout=10)
            return 0
        except bridge.BridgeError:
            pass

    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(APP_NAME)
    app.setStyle("Fusion")
    pal = app.palette()
    pal.setColor(QPalette.Highlight, QColor("#1e88e5"))
    app.setPalette(pal)
    app.setStyleSheet(STYLE)

    from .icons import icon
    from .main_window import MainWindow
    app.setWindowIcon(icon("app"))

    try:
        w = MainWindow()
    except Exception as e:  # noqa: BLE001
        QMessageBox.critical(None, APP_NAME, f"Erreur au démarrage : {e}")
        return 1
    w.show()
    if file_arg:
        w.open_path(file_arg, ask=False)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
