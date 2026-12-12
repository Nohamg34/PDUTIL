"""Chef d'orchestre de l'appli : un seul processus PDUtil pour les lecteurs, l'éditeur et le pont MCP.

- Les fenêtres de lecture (rapides) s'ouvrent au double-clic sur un PDF ;
- l'éditeur complet n'est créé qu'à la demande (bouton « Modifier », menu Démarrer, Claude) ;
- le pont local reçoit les demandes du serveur MCP et des autres lancements de PDUtil.
"""
from __future__ import annotations

import os
import sys
import threading
import time

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import QApplication

from .. import __version__, bridge
from .reader import ReaderWindow


class _Invoker(QObject):
    """Exécute une fonction sur le thread de l'interface et attend le résultat (appels du pont)."""
    _sig = Signal(object)

    def __init__(self):
        super().__init__()
        self._sig.connect(self._run, Qt.QueuedConnection)

    def _run(self, job):
        fn, ev, box = job
        try:
            box["r"] = fn()
        except Exception as e:  # noqa: BLE001
            box["e"] = e
        finally:
            ev.set()

    def call(self, fn, timeout: float = 600):
        ev, box = threading.Event(), {}
        self._sig.emit((fn, ev, box))
        if not ev.wait(timeout):
            raise bridge.BridgeError("L'application PDUtil ne répond pas.")
        if "e" in box:
            raise box["e"]
        return box.get("r")


def bring_to_front(w) -> None:
    """Met la fenêtre au premier plan, même si PDUtil n'était pas l'application active (Windows)."""
    if w.isMinimized():
        w.showNormal()
    w.show()
    w.raise_()
    w.activateWindow()
    if sys.platform == "win32":
        try:
            import ctypes
            hwnd = int(w.winId())
            user32 = ctypes.windll.user32
            # « toujours visible » le temps d'un aller-retour : la fenêtre passe devant sans rester épinglée
            flags = 0x0001 | 0x0002 | 0x0040  # SWP_NOSIZE | SWP_NOMOVE | SWP_SHOWWINDOW
            user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, flags)
            user32.SetWindowPos(hwnd, -2, 0, 0, 0, 0, flags)
            user32.SetForegroundWindow(hwnd)
        except Exception:  # noqa: BLE001
            pass


def _same(a: str | None, b: str | None) -> bool:
    return bool(a and b) and os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


class AppController(QObject):
    def __init__(self):
        super().__init__()
        self.main = None
        self.readers: list[ReaderWindow] = []
        self.invoker = _Invoker()
        self.bridge = bridge.BridgeServer(lambda m, p: self.invoker.call(lambda: self.dispatch(m, p)))
        self.bridge_port: int | None = None
        self.bridge_error: str | None = None
        QApplication.instance().aboutToQuit.connect(self.stop)

    def start_bridge(self):
        if self.bridge_port is not None:
            return
        try:
            self.bridge_port = self.bridge.start()
        except OSError as e:
            self.bridge_error = str(e)

    def stop(self):
        self.bridge.stop()

    # ------------------------------------------------------------------ fenêtres
    def ensure_main(self, show: bool = True):
        if self.main is None:
            app = QApplication.instance()
            if not app.styleSheet():
                from .app import STYLE
                app.setStyleSheet(STYLE)
            from .main_window import MainWindow
            self.main = MainWindow(self)
            self.main.destroyed.connect(lambda *_: setattr(self, "main", None))
            self.main.setAttribute(Qt.WA_DeleteOnClose)
        if show:
            bring_to_front(self.main)
        return self.main

    def open_reader(self, path: str, page: int = 0, notice: str | None = None, front: bool = True) -> ReaderWindow:
        for r in self.readers:
            if _same(r.path, path):
                r.reload(None, notice)
                if front:
                    bring_to_front(r)
                return r
        r = ReaderWindow()
        r.editRequested.connect(self.edit)
        r.closed.connect(self._reader_closed)
        self.readers.append(r)
        # décalage en cascade quand plusieurs lecteurs sont ouverts
        if len(self.readers) > 1:
            g = self.readers[-2].geometry()
            r.move(g.x() + 28, g.y() + 28)
        if not r.load(path, page):
            self.readers.remove(r)
            r.deleteLater()
            if not self.readers and self.main is None:
                QTimer.singleShot(0, QApplication.instance().quit)
            return r
        if notice:
            r.flash(notice)
        if front:
            bring_to_front(r)
        else:
            r.show()
        return r

    def _reader_closed(self, r):
        if r in self.readers:
            self.readers.remove(r)

    def edit(self, path: str, page: int = 0):
        """Bouton « Modifier » d'un lecteur (ou PDUtil.exe --edit) : ouvre le fichier dans l'éditeur."""
        main = self.ensure_main()
        if not _same(main.model.path, path):
            if not main.open_path(path, ask=True):
                return
        main.view.goto(page)
        bring_to_front(main)
        for r in list(self.readers):
            if _same(r.path, path):
                r.close()

    def show_agent_file(self, path: str, page: int | None = None):
        """Un agent (Claude) vient de modifier `path` : on le montre, ou on le met à jour s'il est déjà affiché."""
        main = self.main
        stamp = time.strftime("%H:%M:%S")
        if main is not None and _same(main.model.path, path) and not main.model.modified:
            keep = main.view.current_page() if page is None else page
            try:
                main.model.open(path, getattr(main.model, "password", None))
                main.view.goto(min(keep, main.model.page_count - 1))
                main.statusBar().showMessage(f"Fichier mis à jour par Claude ({stamp}).", 8000)
                bring_to_front(main)
                return {"shown": "editor"}
            except Exception:  # noqa: BLE001
                pass
        r = self.open_reader(path, page or 0, notice=f"Modifié par Claude à {stamp}")
        if page is not None:
            r.view.goto(page)
        return {"shown": "reader"}

    # ------------------------------------------------------------------ pont
    def dispatch(self, method: str, p: dict):
        if method == "ping":
            return "pong"
        if method == "view":
            path = p["path"]
            page = p.get("page")
            if p.get("source") == "agent":
                return self.show_agent_file(path, None if page is None else int(page))
            self.open_reader(path, int(page or 0))
            return {"shown": "reader"}
        if method in ("edit", "open_interactive"):
            self.edit(p["path"], int(p.get("page") or 0))
            return {"ok": True}
        if self.main is None:
            if method == "status":
                return {"running": True, "version": __version__, "path": None, "title": None, "page_count": 0,
                        "current_page": 1, "modified": False, "can_undo": False, "revision": 0, "review_open": 0,
                        "readers": [r.path for r in self.readers]}
            if method == "changes":
                return {"revision": 0, "changes": [], "review_open": 0, "current_page": 1, "path": None}
            if method == "screenshot" and self.readers:
                import base64
                from PySide6.QtCore import QBuffer, QIODevice
                r = self.readers[-1]
                r.view.render_visible()
                QApplication.processEvents()
                buf = QBuffer()
                buf.open(QIODevice.WriteOnly)
                r.grab().save(buf, "PNG")
                return base64.b64encode(bytes(buf.data())).decode("ascii")
            if method == "show" and self.readers:
                bring_to_front(self.readers[-1])
                return {"running": True, "version": __version__, "readers": [r.path for r in self.readers]}
        main = self.ensure_main(show=method not in ("status", "changes"))
        return main._bridge(method, p)
