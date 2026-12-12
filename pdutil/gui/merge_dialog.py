"""Fenêtre « Fusionner / assembler » : toutes les pages en vignettes, glisser-déposer pour l'ordre,
images à maintenir l'une sur l'autre pour les réunir sur une même page."""
from __future__ import annotations

import os
from pathlib import Path

import pymupdf as fitz
from PySide6.QtCore import QElapsedTimer, QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QCursor, QDrag, QGuiApplication, QIcon, QImage, QKeySequence, QPainter, QPen,
                           QPixmap, QShortcut)
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QFileDialog, QHBoxLayout, QInputDialog,
                               QLabel, QLineEdit, QListView, QListWidget, QListWidgetItem, QMenu, QMessageBox,
                               QPushButton, QSlider, QVBoxLayout)

from .. import core

ALL_FILTER = "PDF et images (*.pdf *.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff *.webp);;Tous les fichiers (*.*)"
SOURCE_COLORS = ["#4f46e5", "#0891b2", "#16a34a", "#d97706", "#db2777", "#7c3aed", "#dc2626", "#0d9488"]
HOLD_MS = 450  # temps de maintien d'une image sur une autre pour les réunir
ROLE = Qt.UserRole


def _is_image_spec(spec: dict) -> bool:
    return spec["kind"] in ("image", "images")


class PageGrid(QListWidget):
    """Grille de vignettes avec réorganisation et réunion d'images par maintien."""
    filesDropped = Signal(list, int)          # chemins, index d'insertion
    combineRequested = Signal(list, object)   # items glissés (ou chemins), item cible
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setViewMode(QListView.IconMode)
        self.setFlow(QListView.LeftToRight)
        self.setWrapping(True)
        self.setResizeMode(QListView.Adjust)
        self.setMovement(QListView.Static)
        # pas de setUniformItemSizes : la taille serait mesurée sur la 1re case avant sa vignette
        # (vignettes coupées) ; chaque case reçoit à la place la même sizeHint
        self.setSpacing(10)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)
        self.setDropIndicatorShown(False)
        self.setDragDropMode(QAbstractItemView.DragDrop)
        self.setDefaultDropAction(Qt.MoveAction)
        self.setStyleSheet("QListWidget { background: #eef0f5; border: none; }"
                           "QListWidget::item { border-radius: 8px; padding: 6px; color: #374151; }"
                           "QListWidget::item:selected { background: #e0e7ff; color: #1e1b4b; }"
                           "QListWidget::item:hover { background: #f5f6fb; }")
        self._indicator: QRect | None = None
        self._hold_item: QListWidgetItem | None = None
        self._hold_timer = QElapsedTimer()
        self._combine_item: QListWidgetItem | None = None
        self._tick = QTimer(self, interval=60, timeout=self._check_hold)
        self._last_pos = QPoint()
        self._drag_ok_images = False

    # ------------------------------------------------------------------ taille
    def set_thumb_size(self, w: int):
        h = int(w * 1.38)
        self.setIconSize(QSize(w, h))
        self.setGridSize(QSize(w + 34, h + 46))
        for i in range(self.count()):
            self.item(i).setSizeHint(self.cell_size())
        self.doItemsLayout()

    def cell_size(self) -> QSize:
        g = self.gridSize()
        return QSize(g.width() - 8, g.height() - 8)

    # ------------------------------------------------------------------ glisser
    def startDrag(self, actions):  # noqa: N802
        # Remplace celui de Qt : après un glisser « Déplacer », QAbstractItemView supprime les éléments
        # sélectionnés (pensant que le dépôt a copié les données ailleurs). Or dropEvent a déjà déplacé
        # ces éléments lui-même : ils disparaissaient.
        items = self.selectedItems()
        if not items:
            return
        drag = QDrag(self)
        drag.setMimeData(self.mimeData(items))
        pm = self._drag_pixmap(items)
        if pm is not None:
            drag.setPixmap(pm)
            sz = pm.deviceIndependentSize()
            drag.setHotSpot(QPoint(int(sz.width() / 2), int(sz.height() / 2)))
        drag.exec(Qt.MoveAction, Qt.MoveAction)
        self._reset_drag()

    def _drag_pixmap(self, items) -> QPixmap | None:
        ic = items[0].icon()
        if ic.isNull():
            return None
        isz = self.iconSize()
        pm = ic.pixmap(QSize(int(isz.width() * 0.6), int(isz.height() * 0.6)))
        if len(items) > 1:  # pastille avec le nombre de pages glissées
            pm = QPixmap(pm)
            p = QPainter(pm)
            p.setRenderHint(QPainter.Antialiasing)
            d = pm.deviceIndependentSize()
            r = QRect(int(d.width()) - 30, 4, 26, 26)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#4f46e5"))
            p.drawEllipse(r)
            p.setPen(QColor("white"))
            f = p.font()
            f.setBold(True)
            p.setFont(f)
            p.drawText(r, Qt.AlignCenter, str(len(items)))
            p.end()
        return pm

    def _dragged_items(self, e) -> list[QListWidgetItem]:
        return self.selectedItems() if e.source() is self else []

    def _dragged_are_images(self, e) -> bool:
        if e.source() is self:
            items = self.selectedItems()
            return bool(items) and all(_is_image_spec(i.data(ROLE)) for i in items)
        if e.mimeData().hasUrls():
            paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
            return bool(paths) and all(core.is_image(p) for p in paths)
        return False

    def dragEnterEvent(self, e):  # noqa: N802
        if e.source() is self or e.mimeData().hasUrls():
            self._drag_ok_images = self._dragged_are_images(e)
            e.setDropAction(Qt.MoveAction if e.source() is self else Qt.CopyAction)
            e.accept()
            self._tick.start()
        else:
            e.ignore()

    def dragMoveEvent(self, e):  # noqa: N802
        pos = e.position().toPoint()
        self._last_pos = pos
        it = self.itemAt(pos)
        center = False
        if it is not None and self._drag_ok_images and _is_image_spec(it.data(ROLE)) \
                and it not in self._dragged_items(e):
            r = self.visualItemRect(it)
            inner = r.adjusted(r.width() // 5, r.height() // 6, -r.width() // 5, -r.height() // 6)
            center = inner.contains(pos)
        if center:
            if self._hold_item is not it:
                self._hold_item = it
                self._hold_timer.start()
                self._set_combine(None)
            self._indicator = None
        else:
            self._hold_item = None
            self._set_combine(None)
            self._indicator = self._indicator_rect(pos)
        self.viewport().update()
        e.setDropAction(Qt.MoveAction if e.source() is self else Qt.CopyAction)
        e.accept()

    def _check_hold(self):
        self._auto_scroll()
        if self._hold_item is not None and self._combine_item is None and self._hold_timer.elapsed() >= HOLD_MS:
            self._set_combine(self._hold_item)

    def _auto_scroll(self):
        """Fait défiler la grille quand on glisse près du bord haut ou bas (Qt ne le fait plus,
        dragMoveEvent étant remplacé)."""
        y, h, m = self._last_pos.y(), self.viewport().height(), 48
        step = -(m - y) if y < m else (y - (h - m)) if y > h - m else 0
        if not step:
            return
        sb = self.verticalScrollBar()
        old = sb.value()
        sb.setValue(old + max(-40, min(40, step)))
        if sb.value() != old:
            self._hold_item = None
            self._set_combine(None)
            self._indicator = self._indicator_rect(self._last_pos)
            self.viewport().update()

    def _set_combine(self, it):
        if self._combine_item is it:
            return
        self._combine_item = it
        self.viewport().update()

    def dragLeaveEvent(self, e):  # noqa: N802
        self._reset_drag()
        super().dragLeaveEvent(e)

    def _reset_drag(self):
        self._tick.stop()
        self._indicator = None
        self._hold_item = None
        self._combine_item = None
        self.viewport().update()

    def _insert_index(self, pos: QPoint) -> int:
        """Index d'insertion sous la souris (vignettes rangées ligne par ligne)."""
        for i in range(self.count()):
            r = self.visualItemRect(self.item(i))
            if pos.y() < r.top() - 6:
                return i
            if pos.y() <= r.bottom() + 6 and pos.x() < r.center().x():
                return i
        return self.count()

    def _indicator_rect(self, pos: QPoint) -> QRect | None:
        if not self.count():
            return None
        i = self._insert_index(pos)
        if i < self.count():
            r = self.visualItemRect(self.item(i))
            # souris en fin de ligne : la barre se dessine après la dernière case de cette ligne
            if i > 0 and pos.y() < r.top() - 6:
                p = self.visualItemRect(self.item(i - 1))
                return QRect(p.right() + 4, p.top() + 4, 4, p.height() - 8)
            return QRect(r.left() - 7, r.top() + 4, 4, r.height() - 8)
        r = self.visualItemRect(self.item(self.count() - 1))
        return QRect(r.right() + 4, r.top() + 4, 4, r.height() - 8)

    def dropEvent(self, e):  # noqa: N802
        pos = e.position().toPoint()
        target = self._combine_item
        index = self._insert_index(pos)
        self._reset_drag()
        if e.source() is self:
            items = self.selectedItems()
            if not items:
                return
            if target is not None:
                self.combineRequested.emit(items, target)
            else:
                rows = sorted(self.row(i) for i in items)
                taken = []
                for r in reversed(rows):
                    if r < index:
                        index -= 1
                    taken.insert(0, self.takeItem(r))
                for k, it in enumerate(taken):
                    self.insertItem(index + k, it)
                    it.setSelected(True)
                self.changed.emit()
            e.setDropAction(Qt.MoveAction)
            e.accept()
            return
        if e.mimeData().hasUrls():
            paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
            if target is not None:
                self.combineRequested.emit(paths, target)
            else:
                self.filesDropped.emit(paths, index)
            e.setDropAction(Qt.CopyAction)
            e.accept()

    def paintEvent(self, e):  # noqa: N802
        super().paintEvent(e)
        p = QPainter(self.viewport())
        p.setRenderHint(QPainter.Antialiasing)
        if self._indicator is not None:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#4f46e5"))
            p.drawRoundedRect(self._indicator, 2, 2)
        it = self._combine_item or self._hold_item
        if it is not None:
            r = self.visualItemRect(it).adjusted(2, 2, -2, -2)
            ready = self._combine_item is not None
            p.setPen(QPen(QColor("#16a34a" if ready else "#9ca3af"), 3 if ready else 2,
                          Qt.SolidLine if ready else Qt.DashLine))
            p.setBrush(QColor(22, 163, 74, 40) if ready else Qt.NoBrush)
            p.drawRoundedRect(r, 10, 10)
            if ready:
                f = p.font()
                f.setBold(True)
                p.setFont(f)
                tw = p.fontMetrics().horizontalAdvance("Même page") + 20
                pill = QRect(r.center().x() - tw // 2, r.center().y() - 13, tw, 26)
                p.setPen(Qt.NoPen)
                p.setBrush(QColor("#16a34a"))
                p.drawRoundedRect(pill, 13, 13)
                p.setPen(QColor("white"))
                p.drawText(pill, Qt.AlignCenter, "Même page")
        p.end()


class MergeDialog(QDialog):
    """Assemble des pages de plusieurs PDF et des images, dans l'ordre voulu."""

    def __init__(self, parent=None, initial: list[str] | None = None):
        super().__init__(parent)
        self.setWindowTitle("Fusionner et réorganiser")
        self.setWindowFlag(Qt.WindowMaximizeButtonHint, True)
        self._placed = False
        self.resize(1100, 700)
        self.output: str | None = None
        self.result_doc: fitz.Document | None = None
        self.open_in_app = False
        self.sources: list[dict] = []        # {"path", "name", "color", "password"}
        self._docs: dict[str, fitz.Document] = {}
        self._queue: list[QListWidgetItem] = []
        self._render_timer = QTimer(self, interval=0, timeout=self._render_some)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 12)
        title = QLabel("Fusionner et réorganiser")
        title.setStyleSheet("font-size: 17px; font-weight: 700; color: #111827;")
        lay.addWidget(title)
        hint = QLabel("Ajoute ou glisse ici des PDF et des images. <b>Glisse les pages</b> pour changer l'ordre (même "
                      "entre deux PDF). <b>Maintiens une image sur une autre</b> pour les mettre sur la même page : "
                      "elles sont disposées et redimensionnées automatiquement.")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #4b5563;")
        lay.addWidget(hint)

        bar = QHBoxLayout()
        add = QPushButton("+  Ajouter des fichiers…")
        add.setProperty("kind", "primary")
        add.clicked.connect(self.add_files)
        bar.addWidget(add)
        for text, fn, tip in (("⟳ Pivoter", lambda: self.rotate(90), "Pivoter les pages sélectionnées"),
                              ("Dupliquer", self.duplicate, "Dupliquer les pages sélectionnées"),
                              ("Séparer les images", self.separate, "Remettre chaque image sur sa propre page"),
                              ("Retirer", self.remove, "Retirer les pages sélectionnées (Suppr)")):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            if text == "Retirer":
                b.setProperty("kind", "danger")
            bar.addWidget(b)
        bar.addSpacing(16)
        bar.addWidget(QLabel("Pages des images :"))
        self.page_size = QComboBox()
        for label, key in (("A4 (orientation auto)", "a4"), ("Lettre US", "letter"), ("A3", "a3"),
                           ("A5", "a5"), ("Taille de l'image", "image")):
            self.page_size.addItem(label, key)
        self.page_size.currentIndexChanged.connect(self._rethumb_composed)
        bar.addWidget(self.page_size)
        bar.addStretch()
        bar.addWidget(QLabel("Vignettes"))
        self.zoom = QSlider(Qt.Horizontal)
        self.zoom.setRange(90, 260)
        self.zoom.setValue(150)
        self.zoom.setFixedWidth(130)
        self.zoom.valueChanged.connect(self._zoom_changed)
        bar.addWidget(self.zoom)
        lay.addLayout(bar)

        self.grid = PageGrid(self)
        self.grid.set_thumb_size(150)
        self.grid.filesDropped.connect(self._files_dropped)
        self.grid.combineRequested.connect(self._combine)
        self.grid.changed.connect(self._update_count)
        self.grid.setContextMenuPolicy(Qt.CustomContextMenu)
        self.grid.customContextMenuRequested.connect(self._context_menu)
        self.grid.itemSelectionChanged.connect(self._update_count)
        lay.addWidget(self.grid, 1)

        self.empty = QLabel("Glisse des PDF ou des images ici, ou clique « Ajouter des fichiers… »", self.grid)
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setStyleSheet("color: #9ca3af; font-size: 15px; background: transparent;")

        foot = QHBoxLayout()
        self.legend = QHBoxLayout()
        foot.addLayout(self.legend)
        foot.addStretch()
        self.count_lbl = QLabel()
        self.count_lbl.setStyleSheet("color: #6b7280;")
        foot.addWidget(self.count_lbl)
        foot.addSpacing(12)
        cancel = QPushButton("Annuler")
        cancel.clicked.connect(self.reject)
        self.open_btn = QPushButton("Ouvrir pour modifier")
        self.open_btn.setToolTip("Ouvre le résultat dans PDUtil sans l'enregistrer tout de suite")
        self.open_btn.clicked.connect(self._open_in_app)
        self.save_btn = QPushButton("Enregistrer le PDF…")
        self.save_btn.setProperty("kind", "primary")
        self.save_btn.clicked.connect(self._save)
        for b in (cancel, self.open_btn, self.save_btn):
            foot.addWidget(b)
        lay.addLayout(foot)

        QShortcut(QKeySequence.Delete, self.grid, activated=self.remove)
        QShortcut(QKeySequence("Ctrl+R"), self, activated=lambda: self.rotate(90))
        self.setAcceptDrops(True)
        for p in initial or []:
            self.add_path(p)
        self._update_count()

    # ------------------------------------------------------------------ sources
    def showEvent(self, e):  # noqa: N802
        super().showEvent(e)
        if not self._placed:
            self._placed = True
            self._fit_screen()

    def _fit_screen(self):
        """90 % de l'écran où se trouve la fenêtre principale (ou la souris), centré, barre de titre
        comprise, sans jamais dépasser l'écran."""
        par = self.parentWidget()
        scr = (par.window().screen() if par is not None else None) \
            or QGuiApplication.screenAt(QCursor.pos()) or self.screen()
        a = scr.availableGeometry()
        title = max(0, self.frameGeometry().height() - self.height()) or 32
        border = max(0, self.frameGeometry().width() - self.width())
        w = min(max(int(a.width() * 0.9), min(self.minimumSizeHint().width(), a.width())), a.width() - border)
        h = min(int(a.height() * 0.9), a.height() - title - border)
        self.resize(w, h)
        x = a.left() + (a.width() - w - border) // 2
        y = a.top() + (a.height() - h - title - border) // 2
        self.move(max(a.left(), x), max(a.top(), y))

    def resizeEvent(self, e):  # noqa: N802
        super().resizeEvent(e)
        self.empty.setGeometry(self.grid.rect())

    def dragEnterEvent(self, e):  # noqa: N802
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):  # noqa: N802
        self._files_dropped([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()], self.grid.count())

    def add_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Ajouter des PDF ou des images", "", ALL_FILTER)
        self._files_dropped(files, self.grid.count())

    def _files_dropped(self, paths: list, index: int):
        for p in paths:
            index += self.add_path(p, index)

    def _source(self, path: str, password: str | None = None) -> dict:
        for s in self.sources:
            if os.path.normcase(s["path"]) == os.path.normcase(path):
                return s
        letter = chr(ord("A") + len(self.sources) % 26)
        s = {"path": path, "name": Path(path).name, "letter": letter, "password": password,
             "color": SOURCE_COLORS[len(self.sources) % len(SOURCE_COLORS)]}
        self.sources.append(s)
        chip = QLabel(f"<span style='color:{s['color']}'>■</span> {letter} : {s['name']}")
        chip.setStyleSheet("color: #374151; margin-right: 10px;")
        self.legend.addWidget(chip)
        return s

    def _doc(self, src: dict) -> fitz.Document:
        if src["path"] not in self._docs:
            self._docs[src["path"]] = core.open_doc(src["path"], src.get("password"))
        return self._docs[src["path"]]

    def add_path(self, path: str, index: int | None = None) -> int:
        """Ajoute toutes les pages d'un PDF (ou une image). Renvoie le nombre de vignettes ajoutées."""
        index = self.grid.count() if index is None else index
        if os.path.isdir(path) or not os.path.exists(path):
            return 0
        try:
            if core.is_image(path):
                src = self._source(path)
                self._insert(index, {"kind": "image", "images": [path], "rotate": 0, "src": [src]})
                return 1
            password = None
            while True:
                try:
                    doc = core.open_doc(path, password)
                    break
                except core.PasswordRequired as e:
                    pw, ok = QInputDialog.getText(self, "PDF protégé", f"{e}\nMot de passe :", QLineEdit.Password)
                    if not ok:
                        return 0
                    password = pw
            src = self._source(path, password)
            self._docs[path] = doc
            for i in range(doc.page_count):
                self._insert(index + i, {"kind": "pdf", "path": path, "page": i + 1, "rotate": 0, "src": [src]})
            return doc.page_count
        except core.PdfError as e:
            QMessageBox.warning(self, "PDUtil", str(e))
            return 0

    # ------------------------------------------------------------------ vignettes
    def _insert(self, index: int, spec: dict) -> QListWidgetItem:
        it = QListWidgetItem()
        it.setData(ROLE, spec)
        it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsDragEnabled)
        it.setTextAlignment(Qt.AlignHCenter | Qt.AlignTop)
        it.setSizeHint(self.grid.cell_size())
        self._label(it)
        self.grid.insertItem(index, it)
        self._queue.append(it)
        self._render_timer.start()
        self._update_count()
        return it

    def _label(self, it: QListWidgetItem):
        spec = it.data(ROLE)
        src = spec["src"][0]
        if spec["kind"] == "pdf":
            text = f"{src['letter']} · page {spec['page']}"
        elif len(spec["images"]) == 1:
            name = Path(spec["images"][0]).name
            text = f"{src['letter']} · {name if len(name) <= 18 else name[:15] + '…'}"
        else:
            text = f"{len(spec['images'])} images, 1 page"
        it.setText(text)
        it.setForeground(QColor(src["color"]))
        it.setToolTip("\n".join(Path(p).name for p in spec.get("images", [])) if spec["kind"] != "pdf"
                      else f"{src['name']} — page {spec['page']}")

    def _render_some(self):
        t = QElapsedTimer()
        t.start()
        while self._queue and t.elapsed() < 40:
            it = self._queue.pop(0)
            try:
                if self.grid.row(it) >= 0:
                    pm = self._thumb(it.data(ROLE))
                    ic = QIcon()
                    for mode in (QIcon.Normal, QIcon.Selected, QIcon.Active):
                        ic.addPixmap(pm, mode)  # pas de teinte bleue sur les vignettes sélectionnées
                    it.setIcon(ic)
            except RuntimeError:
                pass
        if not self._queue:
            self._render_timer.stop()

    def _thumb(self, spec: dict) -> QPixmap:
        box = self.grid.iconSize()
        dpr = self.devicePixelRatioF()
        if spec["kind"] == "pdf":
            pg = self._doc(spec["src"][0])[spec["page"] - 1]
            r = pg.rect
            z = min(box.width() / r.width, box.height() / r.height) * dpr
            pix = pg.get_pixmap(matrix=fitz.Matrix(z, z).prerotate(spec["rotate"]), alpha=False)
        else:
            tmp = fitz.open()
            if len(spec["images"]) == 1:
                core.insert_image_page(tmp, spec["images"][0], page_size=self.page_size.currentData())
            else:
                core.compose_images_page(tmp, spec["images"], page_size=self._compose_size())
            pg = tmp[0]
            r = pg.rect
            z = min(box.width() / r.width, box.height() / r.height) * dpr
            pix = pg.get_pixmap(matrix=fitz.Matrix(z, z).prerotate(spec["rotate"]), alpha=False)
        img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy()
        # carte blanche avec ombre légère, centrée dans la case
        w, h = int(box.width() * dpr), int(box.height() * dpr)
        canvas = QPixmap(w, h)
        canvas.fill(Qt.transparent)
        p = QPainter(canvas)
        x, y = (w - img.width()) // 2, (h - img.height()) // 2
        p.fillRect(x + 2, y + 3, img.width(), img.height(), QColor(15, 23, 42, 40))
        p.drawImage(x, y, img)
        p.setPen(QColor("#d1d5db"))
        p.drawRect(x, y, img.width() - 1, img.height() - 1)
        p.end()
        canvas.setDevicePixelRatio(dpr)
        return canvas

    def _compose_size(self):
        s = self.page_size.currentData()
        return "a4" if s == "image" else s

    def _rethumb(self, items):
        for it in items:
            if it not in self._queue:
                self._queue.append(it)
        self._render_timer.start()

    def _rethumb_composed(self):
        self._rethumb([self.grid.item(i) for i in range(self.grid.count()) if self.grid.item(i).data(ROLE)["kind"]
                       != "pdf"])

    def _zoom_changed(self, v: int):
        self.grid.set_thumb_size(v)
        self._rethumb([self.grid.item(i) for i in range(self.grid.count())])

    # ------------------------------------------------------------------ actions
    def _combine(self, dragged: list, target: QListWidgetItem):
        tspec = dict(target.data(ROLE))
        ims = list(tspec["images"])
        srcs = list(tspec["src"])
        for d in dragged:
            if isinstance(d, str):
                if core.is_image(d):
                    ims.append(d)
                    srcs.append(self._source(d))
            else:
                ds = d.data(ROLE)
                ims += ds["images"]
                srcs += ds["src"]
        if len(ims) > 12:
            QMessageBox.information(self, "PDUtil", "12 images au maximum sur une même page.")
            return
        for d in dragged:
            if not isinstance(d, str):
                self.grid.takeItem(self.grid.row(d))
        tspec.update(kind="images", images=ims, src=srcs)
        target.setData(ROLE, tspec)
        self._label(target)
        self.grid.clearSelection()
        target.setSelected(True)
        self.grid.scrollToItem(target)
        self._rethumb([target])
        self._update_count()

    def separate(self):
        for it in list(self.grid.selectedItems()):
            spec = it.data(ROLE)
            if spec["kind"] != "images" or len(spec["images"]) < 2:
                continue
            row = self.grid.row(it)
            self.grid.takeItem(row)
            for k, (im, src) in enumerate(zip(spec["images"], spec["src"])):
                self._insert(row + k, {"kind": "image", "images": [im], "rotate": 0, "src": [src]})

    def rotate(self, deg: int):
        items = self.grid.selectedItems()
        for it in items:
            spec = dict(it.data(ROLE))
            spec["rotate"] = (spec["rotate"] + deg) % 360
            it.setData(ROLE, spec)
        self._rethumb(items)

    def duplicate(self):
        for it in sorted(self.grid.selectedItems(), key=self.grid.row, reverse=True):
            self._insert(self.grid.row(it) + 1, dict(it.data(ROLE)))

    def remove(self):
        for it in self.grid.selectedItems():
            self.grid.takeItem(self.grid.row(it))
        self._update_count()

    def _context_menu(self, pos):
        it = self.grid.itemAt(pos)
        if it is None:
            return
        if not it.isSelected():
            self.grid.clearSelection()
            it.setSelected(True)
        m = QMenu(self)
        m.addAction("Pivoter à droite\tCtrl+R", lambda: self.rotate(90))
        m.addAction("Pivoter à gauche", lambda: self.rotate(270))
        m.addAction("Dupliquer", self.duplicate)
        if any(i.data(ROLE)["kind"] == "images" for i in self.grid.selectedItems()):
            m.addAction("Séparer les images", self.separate)
        m.addSeparator()
        m.addAction("Retirer\tSuppr", self.remove)
        m.exec(self.grid.viewport().mapToGlobal(pos))

    def _update_count(self):
        n = self.grid.count()
        self.empty.setVisible(n == 0)
        sel = len(self.grid.selectedItems())
        self.count_lbl.setText(f"{n} page(s)" + (f" · {sel} sélectionnée(s)" if sel > 1 else ""))
        self.save_btn.setEnabled(n > 0)
        self.open_btn.setEnabled(n > 0)

    # ------------------------------------------------------------------ résultat
    def items(self) -> list[dict]:
        out = []
        for i in range(self.grid.count()):
            spec = self.grid.item(i).data(ROLE)
            if spec["kind"] == "pdf":
                d = {"path": spec["path"], "page": spec["page"], "password": spec["src"][0].get("password")}
            else:
                d = {"images": list(spec["images"])}
            if spec["rotate"]:
                d["rotate"] = spec["rotate"]
            out.append(d)
        return out

    def build(self) -> fitz.Document:
        size = self.page_size.currentData()
        return core.assemble(self.items(), None, page_size=size)

    def _save(self):
        first = Path(self.sources[0]["path"]) if self.sources else Path("document.pdf")
        out, _ = QFileDialog.getSaveFileName(self, "Enregistrer le PDF", str(first.with_name(first.stem + "_fusion.pdf")),
                                             "PDF (*.pdf)")
        if not out:
            return
        if not out.lower().endswith(".pdf"):
            out += ".pdf"
        try:
            doc = self.build()
            core.save_doc(doc, out)
            doc.close()
        except Exception as e:  # noqa: BLE001
            QMessageBox.critical(self, "PDUtil", str(e))
            return
        self.output = out
        self.accept()

    def _open_in_app(self):
        try:
            self.result_doc = self.build()
        except Exception as e:  # noqa: BLE001
            QMessageBox.critical(self, "PDUtil", str(e))
            return
        self.open_in_app = True
        self.accept()

    def done(self, r):  # noqa: D401
        self._render_timer.stop()
        for d in self._docs.values():
            try:
                d.close()
            except Exception:  # noqa: BLE001
                pass
        self._docs.clear()
        super().done(r)
