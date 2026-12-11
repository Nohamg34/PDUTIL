"""Panneau des miniatures : glisser-déposer pour réorganiser, sélection multiple, menu contextuel."""
from __future__ import annotations

import pymupdf as fitz
from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QAbstractItemView, QListView, QListWidget, QListWidgetItem

from .model import DocModel
from .viewer import fitz_to_qpixmap

THUMB_W = 116


class ThumbList(QListWidget):
    pageActivated = Signal(int)
    orderChanged = Signal(list)          # nouvel ordre (index d'origine 0-based)
    filesDropped = Signal(list, int)     # chemins, position d'insertion (0-based)
    contextRequested = Signal(object)    # QPoint global

    def __init__(self, model: DocModel, parent=None):
        super().__init__(parent)
        self.doc_model = model
        self.setViewMode(QListView.ListMode)
        self.setIconSize(QSize(THUMB_W, int(THUMB_W * 1.45)))
        self.setSpacing(4)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setDefaultDropAction(Qt.MoveAction)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setMinimumWidth(THUMB_W + 40)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(lambda p: self.contextRequested.emit(self.mapToGlobal(p)))
        self.setStyleSheet("QListWidget{background:#f8f9fb;border:none;padding:6px;}"
                           "QListWidget::item{padding:6px;border-radius:10px;border:2px solid transparent;}"
                           "QListWidget::item:hover{background:#eef0f5;}"
                           "QListWidget::item:selected{background:#eef2ff;border:2px solid #818cf8;}")
        self.itemClicked.connect(lambda it: self.pageActivated.emit(self.row(it)))
        self.model().rowsMoved.connect(self._on_rows_moved)
        self._pending: list[int] = []
        self._timer = QTimer(self, interval=0, timeout=self._render_batch)
        model.changed.connect(self.on_model_changed)

    # ------------------------------------------------------------------ remplissage
    def on_model_changed(self, pages):
        if pages is None or self.count() != self.doc_model.page_count:
            self.rebuild()
        else:
            for p in pages:
                if p not in self._pending:
                    self._pending.append(p)
            self._timer.start()

    def rebuild(self):
        sel = self.selected_pages()
        self.blockSignals(True)
        self.clear()
        n = self.doc_model.page_count
        ph = self._placeholder()
        for i in range(n):
            it = QListWidgetItem(ph, "")
            it.setData(Qt.UserRole, i)
            it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsDragEnabled)
            it.setSizeHint(QSize(THUMB_W + 16, int(THUMB_W * 1.45) + 12))
            self.addItem(it)
        self.blockSignals(False)
        for p in sel:
            if p < n:
                self.item(p).setSelected(True)
        self._pending = list(range(n))
        self._timer.start()

    def _placeholder(self) -> QIcon:
        pm = QPixmap(THUMB_W, int(THUMB_W * 1.41))
        pm.fill(QColor("white"))
        return QIcon(pm)

    def _render_batch(self):
        doc = self.doc_model.doc
        if not doc or not self._pending:
            self._timer.stop()
            return
        for _ in range(4):
            if not self._pending:
                break
            i = self._pending.pop(0)
            if i >= doc.page_count or i >= self.count():
                continue
            page = doc[i]
            z = THUMB_W / max(page.rect.width, page.rect.height * 0.69)
            dpr = self.devicePixelRatioF()
            pix = page.get_pixmap(matrix=fitz.Matrix(z * dpr, z * dpr), alpha=False, annots=True)
            qp = fitz_to_qpixmap(pix, 1.0)
            pm = self._decorate(qp, i + 1, dpr)
            ic = QIcon()
            ic.addPixmap(pm, QIcon.Normal)
            ic.addPixmap(pm, QIcon.Selected)
            self.item(i).setIcon(ic)

    def _decorate(self, pm: QPixmap, num: int, dpr: float) -> QPixmap:
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QColor("#d1d5db"))
        p.drawRect(0, 0, pm.width() - 1, pm.height() - 1)
        f = QFont()
        f.setPixelSize(int(13 * dpr))
        f.setBold(True)
        p.setFont(f)
        label = str(num)
        w = p.fontMetrics().horizontalAdvance(label) + int(10 * dpr)
        h = int(18 * dpr)
        x, y = pm.width() - w - int(4 * dpr), pm.height() - h - int(4 * dpr)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(79, 70, 229, 225))
        p.drawRoundedRect(x, y, w, h, 4 * dpr, 4 * dpr)
        p.setPen(QColor("white"))
        p.drawText(x, y, w, h, Qt.AlignCenter, label)
        p.end()
        pm.setDevicePixelRatio(dpr)
        return pm

    # ------------------------------------------------------------------ sélection
    def selected_pages(self) -> list[int]:
        return sorted(self.row(it) for it in self.selectedItems())

    def set_current(self, index: int):
        if 0 <= index < self.count():
            self.blockSignals(True)
            if index not in self.selected_pages():
                self.setCurrentRow(index)
            self.scrollToItem(self.item(index))
            self.blockSignals(False)

    # ------------------------------------------------------------------ glisser-déposer
    def _on_rows_moved(self, *args):
        order = [self.item(i).data(Qt.UserRole) for i in range(self.count())]
        if order != list(range(len(order))):
            QTimer.singleShot(0, lambda: self.orderChanged.emit(order))

    def dragEnterEvent(self, e):  # noqa: N802
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            super().dragEnterEvent(e)

    def dragMoveEvent(self, e):  # noqa: N802
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            super().dragMoveEvent(e)

    def dropEvent(self, e):  # noqa: N802
        if e.mimeData().hasUrls():
            paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
            it = self.itemAt(e.position().toPoint())
            pos = self.row(it) + 1 if it else self.count()
            e.acceptProposedAction()
            self.filesDropped.emit(paths, pos)
            return
        super().dropEvent(e)
