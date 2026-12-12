"""Lecteur PDF léger : s'ouvre vite au double-clic, avec un bouton « Modifier » vers l'éditeur complet.

N'importe ni l'éditeur ni le moteur d'édition (seulement Qt et PyMuPDF) pour démarrer le plus vite possible.
"""
from __future__ import annotations

import os
import time
from pathlib import Path

import pymupdf as fitz
from PySide6.QtCore import QFileSystemWatcher, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QImage, QKeySequence, QPainter, QPixmap, QShortcut
from PySide6.QtWidgets import (QFileDialog, QGraphicsItem, QGraphicsRectItem, QGraphicsScene, QGraphicsView,
                               QInputDialog, QLabel, QLineEdit, QMainWindow, QMessageBox, QSizePolicy, QToolBar,
                               QToolButton, QWidget)

GAP = 16
PDF_FILTER = "PDF (*.pdf);;Tous les fichiers (*.*)"
READER_STYLE = """
* { font-family: "Segoe UI"; font-size: 10pt; }
QMainWindow { background: #e9ebf1; }
QToolBar#readerBar { background: #ffffff; border: none; border-bottom: 1px solid #e5e7eb; padding: 5px 10px; spacing: 6px; }
QToolBar#readerBar QToolButton { border: 1px solid transparent; border-radius: 7px; padding: 4px 9px; color: #1f2937; }
QToolBar#readerBar QToolButton:hover { background: #eef2ff; border-color: #e0e7ff; }
QToolBar#readerBar QToolButton#editBtn { background: #4f46e5; color: white; font-weight: 600; padding: 5px 16px; border-radius: 8px; }
QToolBar#readerBar QToolButton#editBtn:hover { background: #4338ca; border-color: #4338ca; }
QLineEdit { border: 1px solid #d1d5db; border-radius: 7px; padding: 3px 8px; background: #ffffff; }
QLabel#muted { color: #6b7280; }
QLabel#notice { color: #166534; background: #dcfce7; border-radius: 9px; padding: 2px 10px; }
"""


def open_pdf(path: str, parent=None) -> tuple[fitz.Document, str | None] | None:
    """Ouvre un PDF en mémoire (le fichier n'est pas verrouillé), en demandant le mot de passe si besoin."""
    data = Path(path).read_bytes()
    doc = fitz.open(stream=data, filetype="pdf")
    password = None
    while doc.needs_pass:
        pw, ok = QInputDialog.getText(parent, "PDF protégé",
                                      f"{Path(path).name} est protégé par mot de passe."
                                      + ("\nMot de passe incorrect." if password is not None else "")
                                      + "\nMot de passe :", QLineEdit.Password)
        if not ok:
            doc.close()
            return None
        password = pw
        doc.authenticate(pw)
    return doc, password


def _pen_icon() -> QIcon:
    """Crayon blanc dessiné en code (un symbole ✎ ferait chercher une police de secours : lent au démarrage)."""
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QPen, QPolygonF
    dpr = 2
    pm = QPixmap(18 * dpr, 18 * dpr)
    pm.fill(Qt.transparent)
    pm.setDevicePixelRatio(dpr)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(Qt.white, 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(Qt.NoBrush)
    p.drawPolygon(QPolygonF([QPointF(3, 15), QPointF(4, 11), QPointF(12.5, 2.5), QPointF(15.5, 5.5),
                             QPointF(7, 14)]))
    p.drawLine(QPointF(10.5, 4.5), QPointF(13.5, 7.5))
    p.end()
    return QIcon(pm)


class _Page(QGraphicsItem):
    def __init__(self, index: int, w: float, h: float):
        super().__init__()
        self.index, self.w, self.h = index, w, h
        self.pix: QPixmap | None = None
        self.zoom: float | None = None

    def boundingRect(self):  # noqa: N802
        return QRectF(-4, -4, self.w + 8, self.h + 10)

    def paint(self, p: QPainter, opt, widget=None):
        for i, a in ((3, 14), (1, 26)):
            p.fillRect(QRectF(-i + 1, -i + 2, self.w + 2 * i - 2, self.h + 2 * i), QColor(15, 23, 42, a))
        p.fillRect(QRectF(0, 0, self.w, self.h), Qt.white)
        if self.pix:
            p.drawPixmap(QRectF(0, 0, self.w, self.h), self.pix, QRectF(self.pix.rect()))


class ReaderView(QGraphicsView):
    pageChanged = Signal(int)
    zoomChanged = Signal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.setBackgroundBrush(QColor("#e9ebf1"))
        self.setFrameShape(QGraphicsView.NoFrame)
        self.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        self.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.viewport().setCursor(Qt.ArrowCursor)
        self.doc: fitz.Document | None = None
        self.pages: list[_Page] = []
        self.zoom = 1.0
        self.fit = "width"  # width | page | None
        self._hits: list[QGraphicsRectItem] = []
        self._timer = QTimer(self, singleShot=True, interval=15, timeout=self.render_visible)
        self.verticalScrollBar().valueChanged.connect(self._scrolled)
        self.horizontalScrollBar().valueChanged.connect(lambda _: self._timer.start())

    def set_document(self, doc: fitz.Document | None, keep_page: int = 0):
        self.doc = doc
        self.layout_pages(keep_page)

    def _top_anchor(self) -> tuple[int, float]:
        """Page affichée en haut de la vue et position dans cette page (fraction), pour la garder au relayout."""
        if not self.pages:
            return 0, 0.0
        top = self.mapToScene(self.viewport().rect().topLeft()).y() + GAP / 2
        for it in self.pages:
            if it.pos().y() + it.h + GAP / 2 > top:
                return it.index, max(0.0, (top - it.pos().y()) / max(it.h, 1))
        return len(self.pages) - 1, 0.0

    def layout_pages(self, keep_page: int | None = None):
        if keep_page is None:
            cur, frac = self._top_anchor()
        else:
            cur, frac = keep_page, 0.0
        self.scene().clear()
        self.pages, self._hits = [], []
        if self.doc is None:
            return
        if self.fit:
            self.zoom = self._fit_zoom()
        y, maxw = GAP, 1.0
        for i in range(self.doc.page_count):
            r = self.doc[i].rect
            w, h = r.width * self.zoom, r.height * self.zoom
            it = _Page(i, w, h)
            it.setPos(-w / 2, y)
            self.scene().addItem(it)
            self.pages.append(it)
            y += h + GAP
            maxw = max(maxw, w)
        self.scene().setSceneRect(-maxw / 2 - GAP, 0, maxw + 2 * GAP, y)
        cur = min(cur, len(self.pages) - 1)
        self.goto(cur, frac * self.pages[cur].h / self.zoom if cur >= 0 else 0)
        self.render_visible()
        self.zoomChanged.emit(self.zoom)

    def _fit_zoom(self) -> float:
        if self.doc is None or not self.doc.page_count:
            return 1.0
        r = self.doc[min(self._top_anchor()[0], self.doc.page_count - 1)].rect
        widest = max(self.doc[i].rect.width for i in range(min(self.doc.page_count, 200)))
        vw = max(200, self.viewport().width() - 2 * GAP - 12)
        vh = max(200, self.viewport().height() - 2 * GAP)
        z = vw / widest if self.fit == "width" else min(vw / widest, vh / r.height)
        return max(0.2, min(4.0, z if self.fit == "page" else min(z, 1.25)))

    def set_zoom(self, z: float, fit: str | None = None):
        self.fit = fit
        self.zoom = max(0.2, min(6.0, z))
        self.layout_pages()

    def render_visible(self):
        if self.doc is None or not self.pages:
            return
        vis = self.mapToScene(self.viewport().rect()).boundingRect()
        near = vis.adjusted(0, -vis.height() * 0.6, 0, vis.height() * 0.6)
        dpr = self.devicePixelRatioF()
        for it in self.pages:
            r = QRectF(it.pos().x(), it.pos().y(), it.w, it.h)
            if r.intersects(near):
                if it.pix is None or it.zoom != self.zoom:
                    try:
                        pix = self.doc[it.index].get_pixmap(matrix=fitz.Matrix(self.zoom * dpr, self.zoom * dpr),
                                                            alpha=False)
                        img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy()
                        qp = QPixmap.fromImage(img)
                        qp.setDevicePixelRatio(dpr)
                        it.pix, it.zoom = qp, self.zoom
                        it.update()
                    except Exception:  # noqa: BLE001
                        pass
            elif it.pix is not None and not r.intersects(vis.adjusted(0, -vis.height() * 4, 0, vis.height() * 4)):
                it.pix, it.zoom = None, None

    def _scrolled(self, _v):
        self._timer.start()
        self.pageChanged.emit(self.current_page())

    def current_page(self) -> int:
        if not self.pages:
            return 0
        c = self.mapToScene(self.viewport().rect().center()).y()
        for it in self.pages:
            if it.pos().y() + it.h + GAP / 2 >= c:
                return it.index
        return len(self.pages) - 1

    def goto(self, index: int, y_offset: float = 0):
        if 0 <= index < len(self.pages):
            it = self.pages[index]
            self.verticalScrollBar().setValue(int(it.pos().y() - GAP / 2 + y_offset * self.zoom))
            self._timer.start()

    def resizeEvent(self, e):  # noqa: N802
        super().resizeEvent(e)
        if self.fit and self.doc is not None:
            z = self._fit_zoom()
            if abs(z - self.zoom) > 0.01:
                self.zoom = z
                self.layout_pages()
        self._timer.start()

    def wheelEvent(self, e):  # noqa: N802
        if e.modifiers() & Qt.ControlModifier:
            self.set_zoom(self.zoom * (1.12 if e.angleDelta().y() > 0 else 1 / 1.12))
            return
        super().wheelEvent(e)

    # ------------------------------------------------------------------ recherche
    def show_hits(self, page: int, rects):
        for h in self._hits:
            self.scene().removeItem(h)
        self._hits = []
        if not 0 <= page < len(self.pages):
            return
        it = self.pages[page]
        rot = self.doc[page].rotation_matrix
        for r in rects:
            rr = fitz.Rect(r) * rot
            rr.normalize()
            h = QGraphicsRectItem(QRectF(it.pos().x() + rr.x0 * self.zoom - 2, it.pos().y() + rr.y0 * self.zoom - 1,
                                         rr.width * self.zoom + 4, rr.height * self.zoom + 2))
            h.setBrush(QColor(250, 204, 21, 110))
            h.setPen(QColor("#ca8a04"))
            h.setZValue(5)
            self.scene().addItem(h)
            self._hits.append(h)


class ReaderWindow(QMainWindow):
    """Fenêtre de lecture. editRequested(chemin, page 0-based) : bouton « Modifier »."""
    editRequested = Signal(str, int)
    closed = Signal(object)

    def __init__(self, path: str | None = None, page: int = 0):
        super().__init__()
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setStyleSheet(READER_STYLE)
        self.path: str | None = None
        self.password: str | None = None
        self.doc: fitz.Document | None = None
        self._search: tuple[str, int, int] | None = None  # (requête, page, index)
        self.watcher = QFileSystemWatcher(self)
        self.watcher.fileChanged.connect(self._file_changed)
        self._reload_timer = QTimer(self, singleShot=True, interval=350, timeout=self.reload)

        bar = QToolBar(self)
        bar.setObjectName("readerBar")
        bar.setMovable(False)
        bar.setContextMenuPolicy(Qt.PreventContextMenu)
        self.addToolBar(bar)

        def act(text, fn, sc=None, tip=None):
            a = QAction(text, self)
            a.triggered.connect(fn)
            if sc:
                a.setShortcut(QKeySequence(sc))
            a.setToolTip(tip or text)
            bar.addAction(a)
            return a

        act("Ouvrir…", self.open_dialog, "Ctrl+O", "Ouvrir un autre PDF (Ctrl+O)")
        bar.addSeparator()
        self.page_edit = QLineEdit()
        self.page_edit.setFixedWidth(46)
        self.page_edit.setAlignment(Qt.AlignCenter)
        self.page_edit.returnPressed.connect(self._goto_typed)
        bar.addWidget(self.page_edit)
        self.page_total = QLabel("/ 0")
        self.page_total.setObjectName("muted")
        bar.addWidget(self.page_total)
        bar.addSeparator()
        act("-", lambda: self.view.set_zoom(self.view.zoom / 1.2), "Ctrl+-", "Zoom arrière (Ctrl+-)")
        self.zoom_lbl = QLabel("100 %")
        self.zoom_lbl.setFixedWidth(48)
        self.zoom_lbl.setAlignment(Qt.AlignCenter)
        bar.addWidget(self.zoom_lbl)
        act("+", lambda: self.view.set_zoom(self.view.zoom * 1.2), "Ctrl++", "Zoom avant (Ctrl++)")
        act("Largeur", lambda: self.view.set_zoom(self.view.zoom, "width"), "Ctrl+1", "Ajuster à la largeur")
        act("Page entière", lambda: self.view.set_zoom(self.view.zoom, "page"), "Ctrl+2", "Page entière")
        bar.addSeparator()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Rechercher…  (Ctrl+F)")
        self.search.setFixedWidth(200)
        self.search.setClearButtonEnabled(True)
        self.search.returnPressed.connect(self.find_next)
        bar.addWidget(self.search)
        self.search_info = QLabel("")
        self.search_info.setObjectName("muted")
        bar.addWidget(self.search_info)
        act("Imprimer…", self.print_doc, "Ctrl+P", "Imprimer (Ctrl+P)")
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        bar.addWidget(spacer)
        self.notice = QLabel()
        self.notice.setObjectName("notice")
        self.notice.hide()
        bar.addWidget(self.notice)
        edit = QToolButton()
        edit.setObjectName("editBtn")
        edit.setText("Modifier")
        edit.setIcon(_pen_icon())
        edit.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        edit.setToolTip("Ouvrir ce PDF dans l'éditeur PDUtil (Ctrl+E)")
        edit.clicked.connect(self._edit)
        bar.addWidget(edit)
        QShortcut(QKeySequence("Ctrl+E"), self, activated=self._edit)
        QShortcut(QKeySequence("Ctrl+F"), self, activated=lambda: (self.search.setFocus(), self.search.selectAll()))
        QShortcut(QKeySequence("F3"), self, activated=self.find_next)
        QShortcut(QKeySequence("Ctrl+W"), self, activated=self.close)
        QShortcut(QKeySequence("Esc"), self, activated=lambda: self.view.show_hits(0, []))
        for key, fn in (("Home", lambda: self.view.goto(0)), ("End", lambda: self.view.goto(len(self.view.pages) - 1))):
            QShortcut(QKeySequence(key), self, activated=fn)

        self.view = ReaderView(self)
        self.view.pageChanged.connect(self._page_changed)
        self.view.zoomChanged.connect(lambda z: self.zoom_lbl.setText(f"{round(z * 100)} %"))
        self.setCentralWidget(self.view)
        self.setAcceptDrops(True)
        self.resize(980, 1000)
        if path:
            self.load(path, page)

    # ------------------------------------------------------------------ fichier
    def load(self, path: str, page: int = 0) -> bool:
        try:
            res = open_pdf(path, self)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "PDUtil", f"Impossible d'ouvrir {Path(path).name} :\n{e}")
            return False
        if res is None:
            return False
        if self.path and self.path in self.watcher.files():
            self.watcher.removePath(self.path)
        old = self.doc
        self.doc, self.password = res
        self.path = os.path.abspath(path)
        self.watcher.addPath(self.path)
        self.setWindowTitle(f"{Path(path).name} — PDUtil")
        self.page_total.setText(f"/ {self.doc.page_count}")
        self.view.set_document(self.doc, page)
        self._page_changed(self.view.current_page())
        self._search = None
        if old is not None:
            old.close()
        return True

    def reload(self, page: int | None = None, notice: str | None = None):
        """Relit le fichier (modifié sur le disque) en gardant la page et le zoom."""
        if not self.path or not os.path.exists(self.path):
            return
        keep = self.view.current_page() if page is None else page
        try:
            data = Path(self.path).read_bytes()
            doc = fitz.open(stream=data, filetype="pdf")
            if doc.needs_pass and not (self.password and doc.authenticate(self.password)):
                doc.close()
                return
        except Exception:  # noqa: BLE001  (fichier en cours d'écriture : on réessaiera)
            self._reload_timer.start()
            return
        old, self.doc = self.doc, doc
        self.page_total.setText(f"/ {doc.page_count}")
        if page is None:  # même position à l'écran (page et décalage dans la page)
            self.view.doc = doc
            self.view.layout_pages()
        else:
            self.view.set_document(doc, min(keep, doc.page_count - 1))
        if old is not None:
            old.close()
        if self.path not in self.watcher.files():
            self.watcher.addPath(self.path)
        self.flash(notice or f"Mis à jour à {time.strftime('%H:%M:%S')}")

    def _file_changed(self, _p):
        self._reload_timer.start()

    def flash(self, text: str, ms: int = 6000):
        self.notice.setText(text)
        self.notice.show()
        QTimer.singleShot(ms, self.notice.hide)

    def open_dialog(self):
        p, _ = QFileDialog.getOpenFileName(self, "Ouvrir un PDF", str(Path(self.path).parent) if self.path else "",
                                           PDF_FILTER)
        if p:
            self.load(p)

    def dragEnterEvent(self, e):  # noqa: N802
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):  # noqa: N802
        for u in e.mimeData().urls():
            if u.isLocalFile() and u.toLocalFile().lower().endswith(".pdf"):
                self.load(u.toLocalFile())
                return

    def _edit(self):
        if self.path:
            self.editRequested.emit(self.path, self.view.current_page())

    # ------------------------------------------------------------------ navigation
    def _page_changed(self, i: int):
        if not self.page_edit.hasFocus():
            self.page_edit.setText(str(i + 1))

    def _goto_typed(self):
        try:
            self.view.goto(int(self.page_edit.text()) - 1)
        except ValueError:
            pass
        self.view.setFocus()

    def find_next(self):
        q = self.search.text().strip()
        if not q or self.doc is None:
            return
        n = self.doc.page_count
        if self._search and self._search[0] == q:
            _, page, idx = self._search
            idx += 1
        else:
            page, idx = self.view.current_page(), 0
        for k in range(n + 1):
            p = (page + k) % n
            hits = self.doc[p].search_for(q)
            start = idx if k == 0 else 0
            if start < len(hits):
                self._search = (q, p, start)
                self.view.show_hits(p, [hits[start]])
                r = fitz.Rect(hits[start]) * self.doc[p].rotation_matrix
                self.view.goto(p, max(0, r.y0 - 120))
                self.search_info.setText(f"page {p + 1}")
                return
            idx = 0
        self.search_info.setText("introuvable")
        self._search = None

    # ------------------------------------------------------------------ impression
    def print_doc(self):
        if self.doc is None:
            return
        from PySide6.QtPrintSupport import QPrintDialog, QPrinter
        printer = QPrinter(QPrinter.HighResolution)
        printer.setDocName(Path(self.path).name if self.path else "PDF")
        dlg = QPrintDialog(printer, self)
        dlg.setMinMax(1, self.doc.page_count)
        if dlg.exec() != QPrintDialog.Accepted:
            return
        first = max(1, printer.fromPage() or 1) - 1
        last = (printer.toPage() or self.doc.page_count) - 1
        painter = QPainter(printer)
        dpi = min(300, printer.resolution())
        try:
            for i in range(first, last + 1):
                if i > first:
                    printer.newPage()
                pix = self.doc[i].get_pixmap(dpi=dpi, alpha=False)
                img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888)
                area = painter.viewport()
                sc = min(area.width() / img.width(), area.height() / img.height())
                w, h = img.width() * sc, img.height() * sc
                painter.drawImage(QRectF((area.width() - w) / 2, (area.height() - h) / 2, w, h), img)
        finally:
            painter.end()

    def closeEvent(self, e):  # noqa: N802
        self._reload_timer.stop()
        self.view._timer.stop()
        self.view.doc = None
        if self.doc is not None:
            self.doc.close()
            self.doc = None
        self.closed.emit(self)
        super().closeEvent(e)
