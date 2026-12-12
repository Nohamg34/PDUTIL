"""Vue principale : pages en défilement continu + outils d'annotation à la souris."""
from __future__ import annotations

import getpass
import math

import pymupdf as fitz
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (QBrush, QColor, QCursor, QImage, QPainter, QPainterPath, QPen, QPixmap,
                           QTransform)
from PySide6.QtWidgets import (QColorDialog, QFileDialog, QGraphicsEllipseItem, QToolTip,
                               QGraphicsItem, QGraphicsLineItem, QGraphicsPathItem, QGraphicsPixmapItem,
                               QGraphicsRectItem, QGraphicsScene, QGraphicsView, QInputDialog, QMenu, QMessageBox)

from .. import core
from .model import DocModel
from .widgets import PropsBar

GAP = 18
DRAW_TOOLS = {"arrow", "line", "rect", "ellipse", "highlight", "image", "signature", "redact", "link"}
REVIEW_TOOLS = {"strike": "delete", "replace": "replace", "comment": "comment"}
REVIEW_COLORS = {"delete": "#ef4444", "replace": "#f59e0b", "comment": "#8b5cf6"}
IMAGE_FILTER = "Images (*.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff *.webp)"
HANDLE = 8          # taille des poignées (pixels écran)
HANDLE_HIT = 9      # tolérance de clic sur une poignée (pixels écran)
BOX_TYPES = {"Square", "Circle", "FreeText", "Stamp", "Ink", "Polygon", "PolyLine", "Redact"}
LOCKED_TYPES = {"Highlight", "Underline", "StrikeOut", "Squiggly", "Caret"}
HANDLE_CURSORS = {"nw": Qt.SizeFDiagCursor, "se": Qt.SizeFDiagCursor, "ne": Qt.SizeBDiagCursor,
                  "sw": Qt.SizeBDiagCursor, "n": Qt.SizeVerCursor, "s": Qt.SizeVerCursor,
                  "e": Qt.SizeHorCursor, "w": Qt.SizeHorCursor, "p1": Qt.SizeAllCursor, "p2": Qt.SizeAllCursor}
STYLE_COLORS = [("Rouge", "#e53935"), ("Orange", "#fb8c00"), ("Jaune", "#fdd835"), ("Vert", "#43a047"),
                ("Bleu", "#1e88e5"), ("Violet", "#8e24aa"), ("Noir", "#000000"), ("Gris", "#757575"),
                ("Blanc", "#ffffff")]
KEEP_SELECTION_TOOLS = {"select", "rect", "ellipse", "arrow", "line", "text", "image"}


def _user() -> str:
    try:
        return getpass.getuser()
    except Exception:  # noqa: BLE001
        return "Utilisateur"


class PageItem(QGraphicsItem):
    def __init__(self, index: int, w: float, h: float):
        super().__init__()
        self.index, self.w, self.h = index, w, h
        self.pix: QPixmap | None = None
        self.pix_zoom: float | None = None

    def boundingRect(self):  # noqa: N802
        return QRectF(-5, -5, self.w + 10, self.h + 12)

    def page_rect(self) -> QRectF:
        return QRectF(self.pos().x(), self.pos().y(), self.w, self.h)

    def paint(self, p: QPainter, opt, widget=None):
        for i, a in ((4, 10), (2, 18), (1, 26)):
            p.fillRect(QRectF(-i + 1, -i + 2, self.w + 2 * i - 2, self.h + 2 * i), QColor(15, 23, 42, a))
        p.fillRect(QRectF(0, 0, self.w, self.h), Qt.white)
        if self.pix:
            p.drawPixmap(QRectF(0, 0, self.w, self.h), self.pix, QRectF(self.pix.rect()))


def fitz_to_qpixmap(pix: fitz.Pixmap, dpr: float = 1.0) -> QPixmap:
    fmt = QImage.Format_RGB888 if pix.n == 3 else QImage.Format_RGBA8888
    img = QImage(pix.samples, pix.width, pix.height, pix.stride, fmt).copy()
    qp = QPixmap.fromImage(img)
    qp.setDevicePixelRatio(dpr)
    return qp


class PageView(QGraphicsView):
    pageChanged = Signal(int)
    zoomChanged = Signal(float)
    status = Signal(str)
    signatureRequested = Signal(int, list)  # page, rect (espace visible)
    linkRequested = Signal(int, list)

    def __init__(self, model: DocModel, props: PropsBar, parent=None):
        super().__init__(parent)
        self.model = model
        self.props = props
        self.setScene(QGraphicsScene(self))
        self.setBackgroundBrush(QColor("#e9ebf1"))
        self.setFrameShape(QGraphicsView.NoFrame)
        self.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        self.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        self.setViewportUpdateMode(QGraphicsView.SmartViewportUpdate)
        self.setAcceptDrops(False)
        self.viewport().setAcceptDrops(False)
        self.zoom = 1.25
        self.items: list[PageItem] = []
        self.tool = "select"
        self._cur_page = 0
        self._draw: dict | None = None
        self._drag: dict | None = None
        self._pan: QPointF | None = None
        self._sel: tuple[int, int] | None = None  # (page, xref)
        self._sel_item: QGraphicsRectItem | None = None
        self._sel_info: dict | None = None
        self._handles: list = []
        self._ghost: list = []
        self._clip: tuple[int, int] | None = None  # annotation copiée (page, xref)
        self._paste_n = 0
        self._timer = QTimer(self, singleShot=True, interval=25, timeout=self.render_visible)
        self.verticalScrollBar().valueChanged.connect(self._on_scroll)
        self.horizontalScrollBar().valueChanged.connect(lambda _: self._timer.start())
        model.changed.connect(self.on_model_changed)

    # ================================================================== mise en page
    def rebuild(self, keep_page: int | None = None):
        cur = self._cur_page if keep_page is None else keep_page
        self._sel_item = None
        self._handles = []
        self._ghost = []
        self._draw = None
        self.scene().clear()
        self.items = []
        doc = self.model.doc
        if not doc:
            self.scene().setSceneRect(QRectF(0, 0, 1, 1))
            self._sel = None
            return
        y, maxw = GAP, 1.0
        for i, page in enumerate(doc):
            r = page.rect
            w, h = r.width * self.zoom, r.height * self.zoom
            it = PageItem(i, w, h)
            it.setPos(-w / 2, y)
            self.scene().addItem(it)
            self.items.append(it)
            y += h + GAP
            maxw = max(maxw, w)
        self.scene().setSceneRect(-maxw / 2 - GAP, 0, maxw + 2 * GAP, y)
        self._refresh_selection()
        self.goto(min(cur, len(self.items) - 1))
        self._timer.start()

    def on_model_changed(self, pages):
        if pages is None or not self.items or len(self.items) != self.model.page_count:
            self.rebuild()
            return
        for p in pages:
            if 0 <= p < len(self.items):
                it = self.items[p]
                r = self.model.doc[p].rect
                if abs(r.width * self.zoom - it.w) > 0.5 or abs(r.height * self.zoom - it.h) > 0.5:
                    self.rebuild()
                    return
                it.pix_zoom = None
        self._refresh_selection()
        self._timer.start()

    def render_visible(self):
        doc = self.model.doc
        if not doc or not self.items:
            return
        vis = self.mapToScene(self.viewport().rect()).boundingRect()
        near = vis.adjusted(0, -vis.height() * 0.5, 0, vis.height() * 0.5)
        far = vis.adjusted(0, -vis.height() * 4, 0, vis.height() * 4)
        dpr = self.devicePixelRatioF()
        for it in self.items:
            r = it.page_rect()
            if r.intersects(near):
                if it.pix is None or it.pix_zoom != self.zoom:
                    try:
                        pix = doc[it.index].get_pixmap(matrix=fitz.Matrix(self.zoom * dpr, self.zoom * dpr),
                                                       alpha=False, annots=True)
                        it.pix = fitz_to_qpixmap(pix, dpr)
                        it.pix_zoom = self.zoom
                        it.update()
                    except Exception as e:  # noqa: BLE001
                        self.status.emit(f"Erreur de rendu page {it.index + 1} : {e}")
            elif not r.intersects(far) and it.pix is not None:
                it.pix = None
                it.pix_zoom = None

    def _on_scroll(self, _v):
        self._timer.start()
        p = self.current_page()
        if p != self._cur_page:
            self._cur_page = p
            self.pageChanged.emit(p)

    def current_page(self) -> int:
        if not self.items:
            return 0
        c = self.mapToScene(self.viewport().rect().center())
        best, dist = 0, math.inf
        for it in self.items:
            r = it.page_rect()
            if r.top() <= c.y() <= r.bottom() + GAP:
                return it.index
            d = min(abs(c.y() - r.top()), abs(c.y() - r.bottom()))
            if d < dist:
                best, dist = it.index, d
        return best

    def goto(self, index: int):
        if not self.items:
            return
        index = max(0, min(index, len(self.items) - 1))
        self.verticalScrollBar().setValue(int(self.items[index].pos().y() - GAP / 2))
        self._cur_page = index
        self.pageChanged.emit(index)
        self._timer.start()

    def ensure_page_visible(self, index: int):
        if not (0 <= index < len(self.items)):
            return
        vis = self.mapToScene(self.viewport().rect()).boundingRect()
        if not vis.intersects(self.items[index].page_rect()):
            self.goto(index)

    # ================================================================== zoom
    def set_zoom(self, z: float):
        z = max(0.1, min(8.0, z))
        if abs(z - self.zoom) < 1e-3:
            return
        cur = self.current_page()
        frac = 0.0
        if self.items:
            it = self.items[cur]
            top = self.mapToScene(0, 0).y()
            frac = (top - it.pos().y()) / max(1.0, it.h)
        self.zoom = z
        self.rebuild(cur)
        if self.items:
            it = self.items[cur]
            self.verticalScrollBar().setValue(int(it.pos().y() + frac * it.h))
        self.zoomChanged.emit(z)

    def zoom_in(self):
        self.set_zoom(self.zoom * 1.2)

    def zoom_out(self):
        self.set_zoom(self.zoom / 1.2)

    def fit_width(self):
        if not self.model.doc:
            return
        w = max(p.rect.width for p in self.model.doc)
        avail = self.viewport().width() - 2 * GAP - 4
        self.set_zoom(avail / w)

    def fit_page(self):
        if not self.model.doc:
            return
        r = self.model.doc[self.current_page()].rect
        self.set_zoom(min((self.viewport().width() - 2 * GAP) / r.width,
                          (self.viewport().height() - 2 * GAP) / r.height))

    def wheelEvent(self, e):  # noqa: N802
        if e.modifiers() & Qt.ControlModifier:
            self.set_zoom(self.zoom * (1.15 if e.angleDelta().y() > 0 else 1 / 1.15))
            e.accept()
            return
        super().wheelEvent(e)

    def resizeEvent(self, e):  # noqa: N802
        super().resizeEvent(e)
        self._timer.start()

    # ================================================================== outils
    def set_tool(self, tool: str):
        self.tool = tool
        self.props.set_tool(tool)
        self.setDragMode(QGraphicsView.ScrollHandDrag if tool == "hand" else QGraphicsView.NoDrag)
        cursors = {"select": Qt.ArrowCursor, "hand": Qt.OpenHandCursor, "text": Qt.IBeamCursor,
                   "eraser": Qt.PointingHandCursor, "strike": Qt.IBeamCursor, "replace": Qt.IBeamCursor,
                   "comment": Qt.IBeamCursor, "insert": Qt.IBeamCursor}
        self.viewport().setCursor(QCursor(cursors.get(tool, Qt.CrossCursor)))
        if tool not in KEEP_SELECTION_TOOLS:
            self.clear_selection()

    def _hit(self, view_pos, clamp_to: int | None = None):
        """(index de page, point en points PDF) sous la souris, ou None."""
        sp = self.mapToScene(view_pos)
        cands = [self.items[clamp_to]] if clamp_to is not None else self.items
        for it in cands:
            r = it.page_rect()
            if clamp_to is not None or r.contains(sp):
                x = min(max(sp.x(), r.left()), r.right())
                y = min(max(sp.y(), r.top()), r.bottom())
                return it.index, QPointF((x - r.left()) / self.zoom, (y - r.top()) / self.zoom)
        return None

    def _to_scene(self, page: int, pt: QPointF) -> QPointF:
        it = self.items[page]
        return QPointF(it.pos().x() + pt.x() * self.zoom, it.pos().y() + pt.y() * self.zoom)

    def _pen(self, s: dict) -> QPen:
        c = QColor(s.get("color") or "#e53935")
        pen = QPen(c, max(1.0, s.get("width", 2) * self.zoom))
        pen.setCapStyle(Qt.RoundCap)
        return pen

    def _run(self, name: str, **params):
        try:
            return self.model.op(name, **params)
        except core.PdfError as e:
            QMessageBox.warning(self, "PDUtil", str(e))
        except Exception as e:  # noqa: BLE001
            QMessageBox.critical(self, "PDUtil", f"Erreur : {e}")
        return None

    # ------------------------------------------------------------------ souris
    def mousePressEvent(self, e):  # noqa: N802
        if not self.model.doc:
            return super().mousePressEvent(e)
        if e.button() == Qt.MiddleButton:
            self._pan = e.position()
            self.viewport().setCursor(Qt.ClosedHandCursor)
            return
        if e.button() != Qt.LeftButton or self.tool == "hand":
            return super().mousePressEvent(e)
        hit = self._hit(e.position().toPoint())
        if not hit:
            if self.tool == "select":
                self.clear_selection()
            return super().mousePressEvent(e)
        page, pt = hit
        t = self.tool
        s = self.props.get()
        # poignée ou corps de l'annotation sélectionnée : on la manipule, quel que soit l'outil
        if self._sel and self._start_manipulation(e, page, pt):
            return
        if t == "select":
            xref = core.annotation_at(self.model.doc, page, pt.x(), pt.y())
            if xref:
                self.select_annotation(page, xref)
                self._start_manipulation(e, page, pt, force_move=True)
            else:
                self.clear_selection()
            return
        self.clear_selection()
        if t == "eraser":
            xref = core.annotation_at(self.model.doc, page, pt.x(), pt.y())
            if xref:
                self._run("delete_annotation", page=page + 1, id=xref)
        elif t == "text":
            text, ok = QInputDialog.getMultiLineText(self, "Ajouter du texte", "Texte :")
            if ok and text.strip():
                self._select_result(page, self._run("add_text", page=page + 1, x=pt.x(), y=pt.y(), text=text,
                                                    fontsize=s["fontsize"], color=s["color"], fill=s.get("fill"),
                                                    opacity=s.get("opacity")))
        elif t == "note":
            text, ok = QInputDialog.getMultiLineText(self, "Ajouter une note", "Note :")
            if ok and text.strip():
                self._run("add_note", page=page + 1, x=pt.x(), y=pt.y(), text=text, color=s["color"])
        elif t in REVIEW_TOOLS:
            item = QGraphicsPathItem()
            c = QColor(REVIEW_COLORS[REVIEW_TOOLS[t]])
            c.setAlpha(70)
            item.setBrush(c)
            item.setPen(Qt.NoPen)
            item.setZValue(5)
            self.scene().addItem(item)
            words = self.model.doc[page].get_text("words", sort=True)
            self._draw = {"page": page, "start": pt, "end": pt, "item": item, "words": words, "sel": []}
            self._update_text_selection()
        elif t == "insert":
            text, ok = QInputDialog.getMultiLineText(self, "Insérer du texte", "Texte à insérer à cet endroit :")
            if ok and text.strip():
                self._add_review(page, "insert", point=[pt.x(), pt.y()], replacement=text)
        elif t == "freehand":
            path = QPainterPath(self._to_scene(page, pt))
            item = QGraphicsPathItem(path)
            item.setPen(self._pen(s))
            item.setOpacity(s.get("opacity", 1))
            self.scene().addItem(item)
            self._draw = {"page": page, "points": [pt], "item": item, "path": path}
        elif t in DRAW_TOOLS:
            a = self._to_scene(page, pt)
            if t in ("arrow", "line"):
                item = QGraphicsLineItem(a.x(), a.y(), a.x(), a.y())
                item.setPen(self._pen(s))
            elif t == "ellipse":
                item = QGraphicsEllipseItem(QRectF(a, a))
                item.setPen(self._pen(s))
                if s.get("fill"):
                    item.setBrush(QColor(s["fill"]))
            else:
                item = QGraphicsRectItem(QRectF(a, a))
                if t == "highlight":
                    c = QColor(s["color"])
                    c.setAlpha(110)
                    item.setBrush(c)
                    item.setPen(Qt.NoPen)
                elif t in ("image", "signature", "link"):
                    pen = QPen(QColor("#1e88e5"), 1.5, Qt.DashLine)
                    item.setPen(pen)
                elif t == "redact":
                    item.setPen(QPen(QColor("#dc2626"), 1.5))
                    item.setBrush(QColor(17, 24, 39, 90))
                else:
                    item.setPen(self._pen(s))
                    if s.get("fill"):
                        item.setBrush(QColor(s["fill"]))
            item.setOpacity(s.get("opacity", 1) if t not in ("image", "signature", "redact", "link") else 1)
            self.scene().addItem(item)
            self._draw = {"page": page, "start": pt, "end": pt, "item": item}

    def mouseMoveEvent(self, e):  # noqa: N802
        if self._pan is not None:
            d = e.position() - self._pan
            self._pan = e.position()
            self.horizontalScrollBar().setValue(int(self.horizontalScrollBar().value() - d.x()))
            self.verticalScrollBar().setValue(int(self.verticalScrollBar().value() - d.y()))
            return
        if self._drag:
            hit = self._hit(e.position().toPoint(), clamp_to=self._drag["page"])
            if hit:
                self._update_manipulation(hit[1], e.modifiers())
            return
        if self._draw:
            hit = self._hit(e.position().toPoint(), clamp_to=self._draw["page"])
            if not hit:
                return
            pt = hit[1]
            item = self._draw["item"]
            if self.tool in REVIEW_TOOLS:
                self._draw["end"] = pt
                self._update_text_selection()
                return
            if self.tool == "freehand":
                self._draw["points"].append(pt)
                self._draw["path"].lineTo(self._to_scene(self._draw["page"], pt))
                item.setPath(self._draw["path"])
            else:
                if e.modifiers() & Qt.ShiftModifier:
                    st = self._draw["start"]
                    if self.tool in ("arrow", "line"):
                        pt = _snap_angle(st, pt)
                    elif self.tool in ("rect", "ellipse"):
                        side = max(abs(pt.x() - st.x()), abs(pt.y() - st.y()))
                        pt = QPointF(st.x() + math.copysign(side, (pt.x() - st.x()) or 1),
                                     st.y() + math.copysign(side, (pt.y() - st.y()) or 1))
                self._draw["end"] = pt
                a = self._to_scene(self._draw["page"], self._draw["start"])
                b = self._to_scene(self._draw["page"], pt)
                if isinstance(item, QGraphicsLineItem):
                    item.setLine(a.x(), a.y(), b.x(), b.y())
                else:
                    item.setRect(QRectF(a, b).normalized())
            return
        self._hover_cursor(e)
        self._hover_tip(e)
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):  # noqa: N802
        if e.button() == Qt.MiddleButton and self._pan is not None:
            self._pan = None
            self.set_tool(self.tool)
            return
        if self._drag:
            drag, self._drag = self._drag, None
            self._finish_manipulation(drag)
            return
        if self._draw:
            draw, self._draw = self._draw, None
            self.scene().removeItem(draw["item"])
            self._commit_draw(draw)
            return
        super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e):  # noqa: N802
        if self.model.doc and (self.tool == "select" or self._sel):
            hit = self._hit(e.position().toPoint())
            if hit:
                page, pt = hit
                xref = core.annotation_at(self.model.doc, page, pt.x(), pt.y())
                if xref:
                    self.edit_annotation_text(page, xref)
                    return
        super().mouseDoubleClickEvent(e)

    def _update_text_selection(self):
        d = self._draw
        a, b = d["start"], d["end"]
        if math.hypot(b.x() - a.x(), b.y() - a.y()) < 3:
            sel = core.select_words(self.model.doc, d["page"], point=[a.x(), a.y()], words=d["words"])
        else:
            sel = core.select_words_flow(self.model.doc, d["page"], [a.x(), a.y()], [b.x(), b.y()], d["words"])
        d["sel"] = sel
        path = QPainterPath()
        pg = self.model.doc[d["page"]]
        for r in core.line_rects_visible(pg, sel):
            tl = self._to_scene(d["page"], QPointF(r[0] - 1, r[1] - 1))
            br = self._to_scene(d["page"], QPointF(r[2] + 1, r[3] + 1))
            path.addRoundedRect(QRectF(tl, br), 2, 2)
        d["item"].setPath(path)

    def _add_review(self, page: int, kind: str, **kw):
        label = core.REVIEW_KINDS[kind][2].lower()
        try:
            self.model.apply(lambda doc: core.add_review_mark(doc, page, kind, author=_user(), **kw), [page],
                             f"correction « {label} » ajoutée (page {page + 1})")
        except core.PdfError as e:
            QMessageBox.warning(self, "PDUtil", str(e))

    def _commit_review(self, d: dict):
        kind = REVIEW_TOOLS[self.tool]
        words = d["sel"]
        if not words:
            self.status.emit("Aucun texte sous la sélection (ce document est peut-être une image scannée).")
            return
        selected = core.words_text(words)
        if kind == "delete":
            self._add_review(d["page"], kind, words=words)
        elif kind == "replace":
            text, ok = QInputDialog.getMultiLineText(self, "Remplacer", f"Remplacer « {selected} » par :", selected)
            if ok and text != selected:
                self._add_review(d["page"], kind, words=words, replacement=text)
        else:
            text, ok = QInputDialog.getMultiLineText(self, "Commentaire", f"Commentaire sur « {selected} » :")
            if ok:
                self._add_review(d["page"], kind, words=words, comment=text)

    def _hover_tip(self, e):
        if not self.model.doc or self.tool not in ("select", "eraser", "hand"):
            return
        hit = self._hit(e.position().toPoint())
        if not hit:
            QToolTip.hideText()
            return
        page, pt = hit
        xref = core.annotation_at(self.model.doc, page, pt.x(), pt.y(), tolerance=1)
        key = (page, xref)
        if key == getattr(self, "_tip_key", None):
            return
        self._tip_key = key
        if not xref:
            QToolTip.hideText()
            return
        info = None
        for m in core.review_marks(self.model.doc, [page], "all"):
            if m["id"] == xref:
                info = m
        if info:
            k = info["kind"]
            if k == "delete":
                tip = f"<b>Supprimer</b> : « {info['text']} »"
            elif k == "replace":
                tip = f"<b>Remplacer</b> « {info['text']} »<br>par « {info['replacement']} »"
            elif k == "insert":
                tip = f"<b>Insérer</b> : « {info['insert_text']} »"
            else:
                tip = f"<b>Commentaire</b> sur « {info['text']} »<br>{info['comment']}"
            tip += f"<br><i>{info['status_fr']} — {info['author']}</i>"
        else:
            a = core.annotation_info(self.model.doc, page, xref)
            if not a or not a.get("content"):
                QToolTip.hideText()
                return
            tip = a["content"]
        QToolTip.showText(e.globalPosition().toPoint(), tip.replace("\n", "<br>"), self)

    def _commit_draw(self, d: dict):
        t = self.tool
        s = self.props.get()
        page = d["page"]
        if t in REVIEW_TOOLS:
            self._commit_review(d)
            return
        if t == "freehand":
            pts = [[p.x(), p.y()] for p in d["points"]]
            if len(pts) >= 2:
                self._run("add_freehand", page=page + 1, strokes=[pts], color=s["color"], width=s["width"],
                          opacity=s.get("opacity"))
            return
        a, b = d["start"], d["end"]
        dist = math.hypot(b.x() - a.x(), b.y() - a.y())
        rect = [min(a.x(), b.x()), min(a.y(), b.y()), max(a.x(), b.x()), max(a.y(), b.y())]
        if t in ("arrow", "line"):
            if dist < 3:
                return
            name = "add_arrow" if t == "arrow" else "add_line"
            self._select_result(page, self._run(name, page=page + 1, x1=a.x(), y1=a.y(), x2=b.x(), y2=b.y(),
                                                color=s["color"], width=s["width"], opacity=s.get("opacity")))
        elif t in ("rect", "ellipse"):
            if dist < 3:
                return
            self._select_result(page, self._run("add_rectangle" if t == "rect" else "add_ellipse", page=page + 1,
                                                rect=rect, color=s["color"], fill=s.get("fill"),
                                                width=s["width"], opacity=s.get("opacity")))
        elif t == "highlight":
            self._highlight(page, rect, dist < 3, a, s)
        elif t == "image":
            self._place_image(page, rect if dist >= 5 else None, a)
        elif t == "signature":
            if dist < 8:
                rect = [a.x() - 90, a.y() - 35, a.x() + 90, a.y() + 35]
            self.signatureRequested.emit(page, rect)
        elif t == "redact":
            if dist >= 3:
                self._run("mark_redaction", page=page + 1, rect=rect)
        elif t == "link":
            if dist >= 4:
                self.linkRequested.emit(page, rect)

    def _highlight(self, page: int, rect, is_click: bool, pt: QPointF, s: dict):
        """Surligne les mots touchés par la zone (ou le mot cliqué) ; sinon la zone elle-même."""
        pg = self.model.doc[page]
        words = pg.get_text("words")
        if is_click:
            sel = fitz.Rect(pt.x() - 1, pt.y() - 1, pt.x() + 1, pt.y() + 1)
        else:
            sel = fitz.Rect(rect)
        lines: dict[tuple, fitz.Rect] = {}
        for w in words:
            wr = fitz.Rect(w[:4]) * pg.rotation_matrix
            wr.normalize()
            if wr.intersects(sel):
                key = (w[5], w[6])
                lines[key] = lines[key] | wr if key in lines else wr
        rects = [list(r) for r in lines.values()] or ([] if is_click else [rect])
        if not rects:
            return

        def do(doc):
            for r in rects:
                core.add_markup(doc, page, "highlight", r, None, s["color"], s.get("opacity"))

        self.model.apply(do, [page])

    def _place_image(self, page: int, rect, click: QPointF):
        path, _ = QFileDialog.getOpenFileName(self, "Choisir une image", "", IMAGE_FILTER)
        if not path:
            return
        if rect is None:
            iw, ih = core._image_size_pt(path)
            r = self.model.doc[page].rect
            sc = min(1.0, 0.5 * r.width / iw, 0.5 * r.height / ih)
            w, h = iw * sc, ih * sc
            rect = [click.x() - w / 2, click.y() - h / 2, click.x() + w / 2, click.y() + h / 2]
        self._select_result(page, self._run("insert_image", page=page + 1, image=path, rect=rect, movable=True))

    # ------------------------------------------------------------------ sélection
    def select_annotation(self, page: int, xref: int):
        self._sel = (page, xref)
        self._refresh_selection()

    def _select_result(self, page: int, res):
        if isinstance(res, dict) and res.get("id"):
            self.select_annotation(res.get("page", page + 1) - 1, res["id"])

    def clear_selection(self):
        self._sel = None
        self._sel_info = None
        self._clear_overlay()

    def selected_annotation(self):
        return self._sel

    def _clear_overlay(self):
        items = ([self._sel_item] if self._sel_item is not None else []) + [h for _, h in self._handles]
        for it in items:
            try:
                self.scene().removeItem(it)
            except RuntimeError:
                pass
        self._sel_item = None
        self._handles = []

    def _refresh_selection(self):
        self._clear_overlay()
        if not self._sel or not self.model.doc or self._sel[0] >= len(self.items):
            self._sel = None
            self._sel_info = None
            return
        page, xref = self._sel
        info = core.annotation_info(self.model.doc, page, xref)
        if not info:
            self._sel = None
            self._sel_info = None
            return
        t = info["type"]
        mode = "line" if t == "Line" else "box" if t in BOX_TYPES else "locked" if t in LOCKED_TYPES else "move"
        info["mode"] = mode
        info["line"] = core.line_points(self.model.doc, page, xref) if mode == "line" else None
        info["keep_ratio"] = t == "Stamp"
        self._sel_info = info
        self._draw_overlay(page, QRectF(QPointF(*info["rect"][:2]), QPointF(*info["rect"][2:])), info["line"])
        hints = {"box": "glisse pour déplacer · poignées pour redimensionner (Maj : proportions)",
                 "line": "glisse pour déplacer · tire une extrémité (Maj : angles de 15°)",
                 "move": "glisse pour déplacer",
                 "locked": "liée au texte, elle ne se déplace pas"}
        extra = " · Alt+glisser : copie · Ctrl+C / Ctrl+V" if mode != "locked" else ""
        self.status.emit(f"{info['type_fr'].capitalize()} — {hints[mode]}{extra} · clic droit : options · "
                         f"Suppr : effacer")

    def _draw_overlay(self, page: int, r: QRectF, line=None):
        """Cadre + poignées autour de r (points PDF, espace visible de la page)."""
        self._clear_overlay()
        z = self.zoom
        origin = self.items[page].pos()
        sc = QRectF(origin.x() + r.left() * z - 3, origin.y() + r.top() * z - 3, r.width() * z + 6,
                    r.height() * z + 6)
        mode = self._sel_info["mode"] if self._sel_info else "box"
        pts = []
        if mode == "line" and line:
            pts = [("p1", self._to_scene(page, QPointF(line[0], line[1]))),
                   ("p2", self._to_scene(page, QPointF(line[2], line[3])))]
            guide = QGraphicsLineItem(pts[0][1].x(), pts[0][1].y(), pts[1][1].x(), pts[1][1].y())
            guide.setPen(QPen(QColor(79, 70, 229, 140), 1, Qt.DashLine))
            guide.setZValue(10)
            self.scene().addItem(guide)
            self._sel_item = guide
        else:
            frame = QGraphicsRectItem(sc)
            frame.setPen(QPen(QColor("#4f46e5" if mode != "locked" else "#9ca3af"), 1.2, Qt.DashLine))
            frame.setBrush(QBrush(QColor(79, 70, 229, 16)))
            frame.setZValue(10)
            self.scene().addItem(frame)
            self._sel_item = frame
        if mode == "box":
            cx, cy = sc.center().x(), sc.center().y()
            pts = [("nw", sc.topLeft()), ("n", QPointF(cx, sc.top())), ("ne", sc.topRight()),
                   ("e", QPointF(sc.right(), cy)), ("se", sc.bottomRight()), ("s", QPointF(cx, sc.bottom())),
                   ("sw", sc.bottomLeft()), ("w", QPointF(sc.left(), cy))]
        # les poignées gardent la même taille à l'écran quel que soit le zoom
        for name, p in pts:
            if name in ("p1", "p2"):
                h = QGraphicsEllipseItem(-HANDLE / 2 - 1, -HANDLE / 2 - 1, HANDLE + 2, HANDLE + 2)
            else:
                h = QGraphicsRectItem(-HANDLE / 2, -HANDLE / 2, HANDLE, HANDLE)
            h.setFlag(QGraphicsItem.ItemIgnoresTransformations)
            h.setPen(QPen(QColor("#4f46e5"), 1.4))
            h.setBrush(QColor("white"))
            h.setPos(p)
            h.setZValue(12)
            self.scene().addItem(h)
            self._handles.append((name, h))

    def _handle_at(self, view_pos) -> str | None:
        best, dist = None, HANDLE_HIT
        for name, h in self._handles:
            vp = self.mapFromScene(h.pos())
            d = max(abs(vp.x() - view_pos.x()), abs(vp.y() - view_pos.y()))
            if d <= dist:
                best, dist = name, d
        return best

    def _inside_selection(self, page: int, pt: QPointF) -> bool:
        if not self._sel or self._sel[0] != page or not self._sel_info:
            return False
        if self._sel_info["mode"] == "line":
            x1, y1, x2, y2 = self._sel_info["line"]
            return _dist_to_segment(pt, QPointF(x1, y1), QPointF(x2, y2)) <= max(4, 7 / self.zoom)
        r = self._sel_info["rect"]
        return r[0] - 2 <= pt.x() <= r[2] + 2 and r[1] - 2 <= pt.y() <= r[3] + 2

    # ------------------------------------------------------------------ manipulation
    def _start_manipulation(self, e, page: int, pt: QPointF, force_move: bool = False) -> bool:
        info = self._sel_info
        if not info or not self._sel or self._sel[0] != page:
            return False
        handle = self._handle_at(e.position())
        if handle is None and not (force_move or self._inside_selection(page, pt)):
            return False
        if info["mode"] == "locked":
            return True  # sélectionnée, mais on ne la déplace pas
        r = info["rect"]
        self._drag = {"page": page, "xref": self._sel[1], "start": pt, "handle": handle, "moved": False,
                      "kind": "line" if handle in ("p1", "p2") else "resize" if handle else "move",
                      "rect": QRectF(QPointF(r[0], r[1]), QPointF(r[2], r[3])), "line": info["line"],
                      "new_rect": None, "new_line": None, "ghost": None, "preview_line": None,
                      "copy": bool(e.modifiers() & Qt.AltModifier)}
        return True

    def _page_size(self, page: int) -> tuple[float, float]:
        r = self.model.doc[page].rect
        return r.width, r.height

    def _update_manipulation(self, pt: QPointF, mods):
        d = self._drag
        delta = pt - d["start"]
        if not d["moved"]:
            if max(abs(delta.x()), abs(delta.y())) * self.zoom < 3:
                return  # simple clic : pas de déplacement involontaire
            d["moved"] = True
            self._make_ghost(d)
        shift = bool(mods & Qt.ShiftModifier)
        r0: QRectF = d["rect"]
        pw, ph = self._page_size(d["page"])
        if d["kind"] == "move":
            if shift:  # horizontal ou vertical seulement
                delta = QPointF(delta.x(), 0) if abs(delta.x()) >= abs(delta.y()) else QPointF(0, delta.y())
            # l'annotation reste sur la page
            dx = min(max(delta.x(), -r0.left()), pw - r0.right())
            dy = min(max(delta.y(), -r0.top()), ph - r0.bottom())
            d["new_rect"] = r0.translated(dx, dy)
            if d["line"]:
                x1, y1, x2, y2 = d["line"]
                d["new_line"] = [x1 + dx, y1 + dy, x2 + dx, y2 + dy]
        elif d["kind"] == "resize":
            new = _resize_rect(r0, d["handle"], delta, self._sel_info["keep_ratio"] != shift)
            d["new_rect"] = new.intersected(QRectF(0, 0, pw, ph))
        else:  # extrémité de ligne
            x1, y1, x2, y2 = d["line"]
            fixed = QPointF(x2, y2) if d["handle"] == "p1" else QPointF(x1, y1)
            p = QPointF(min(max(pt.x(), 0), pw), min(max(pt.y(), 0), ph))
            if shift:
                p = _snap_angle(fixed, p)
            d["new_line"] = [p.x(), p.y(), x2, y2] if d["handle"] == "p1" else [x1, y1, p.x(), p.y()]
            nl = d["new_line"]
            d["new_rect"] = QRectF(QPointF(min(nl[0], nl[2]), min(nl[1], nl[3])),
                                   QPointF(max(nl[0], nl[2]), max(nl[1], nl[3])))
        self._update_ghost(d)

    def _make_ghost(self, d: dict):
        """Aperçu fidèle pendant le glissement : l'annotation suit la souris et sa place d'origine est
        masquée (rendu de la page sans elle)."""
        self._clear_ghost()
        page, xref = d["page"], d["xref"]
        pg = self.model.doc[page]
        annot = next((a for a in pg.annots() or [] if a.xref == xref), None)
        if annot is None:
            return
        dpr = self.devicePixelRatioF()
        m = fitz.Matrix(self.zoom * dpr, self.zoom * dpr)
        rot = QTransform().rotate(pg.rotation)
        origin = self.items[page].pos()
        vis = annot.rect * pg.rotation_matrix
        vis.normalize()
        try:
            ghost = fitz_to_qpixmap(annot.get_pixmap(matrix=m, alpha=True), dpr)
            if not d["copy"]:
                flags = annot.flags
                annot.set_flags(flags | fitz.PDF_ANNOT_IS_HIDDEN)
                try:
                    mask = fitz_to_qpixmap(pg.get_pixmap(matrix=m, clip=annot.rect, alpha=False), dpr)
                finally:
                    annot.set_flags(flags)
                if pg.rotation:
                    mask = mask.transformed(rot, Qt.SmoothTransformation)
                    mask.setDevicePixelRatio(dpr)
                mi = QGraphicsPixmapItem(mask)
                mi.setPos(origin.x() + vis.x0 * self.zoom, origin.y() + vis.y0 * self.zoom)
                mi.setZValue(4)
                self.scene().addItem(mi)
                self._ghost.append(mi)
            if pg.rotation:
                ghost = ghost.transformed(rot, Qt.SmoothTransformation)
                ghost.setDevicePixelRatio(dpr)
            gi = QGraphicsPixmapItem(ghost)
            gi.setTransformationMode(Qt.SmoothTransformation)
            gi.setOpacity(0.92)
            gi.setZValue(6)
            gi.setPos(origin.x() + vis.x0 * self.zoom, origin.y() + vis.y0 * self.zoom)
            self.scene().addItem(gi)
            self._ghost.append(gi)
            d["ghost"] = gi
            d["ghost_off"] = QPointF(vis.x0 - d["rect"].left(), vis.y0 - d["rect"].top())
            d["ghost_size"] = (vis.width, vis.height)
        except Exception:  # noqa: BLE001  (aperçu seulement : le cadre suffit)
            d["ghost"] = None
        if d["kind"] == "line":
            ln = QGraphicsLineItem()
            col = QColor((self._sel_info or {}).get("color") or "#e53935")
            pen = QPen(col, max(1.5, 2 * self.zoom))
            pen.setCapStyle(Qt.RoundCap)
            ln.setPen(pen)
            ln.setZValue(6)
            self.scene().addItem(ln)
            self._ghost.append(ln)
            d["preview_line"] = ln
            if d["ghost"] is not None:
                d["ghost"].setVisible(False)

    def _update_ghost(self, d: dict):
        page = d["page"]
        new: QRectF = d["new_rect"]
        z = self.zoom
        origin = self.items[page].pos()
        g = d.get("ghost")
        if g is not None and g.isVisible():
            r0: QRectF = d["rect"]
            sx = new.width() / r0.width() if r0.width() > 0.01 else 1
            sy = new.height() / r0.height() if r0.height() > 0.01 else 1
            g.setTransform(QTransform.fromScale(sx, sy))
            off = d.get("ghost_off", QPointF())
            g.setPos(origin.x() + (new.left() + off.x() * sx) * z, origin.y() + (new.top() + off.y() * sy) * z)
        if d.get("preview_line") is not None and d["new_line"]:
            a = self._to_scene(page, QPointF(d["new_line"][0], d["new_line"][1]))
            b = self._to_scene(page, QPointF(d["new_line"][2], d["new_line"][3]))
            d["preview_line"].setLine(a.x(), a.y(), b.x(), b.y())
        self._draw_overlay(page, new, d["new_line"])

    def _clear_ghost(self):
        for it in self._ghost:
            try:
                self.scene().removeItem(it)
            except RuntimeError:
                pass
        self._ghost = []

    def _finish_manipulation(self, d: dict):
        if not d["moved"] or d["new_rect"] is None:
            self._clear_ghost()
            self._refresh_selection()
            return
        page, xref = d["page"], d["xref"]
        r0: QRectF = d["rect"]
        new: QRectF = d["new_rect"]
        if d["kind"] == "move":
            dx, dy = new.left() - r0.left(), new.top() - r0.top()
            name = "duplicate_annotation" if d["copy"] else "move_annotation"
            res = self._run(name, page=page + 1, id=xref, dx=dx, dy=dy)
        elif d["kind"] == "resize":
            res = self._run("resize_annotation", page=page + 1, id=xref,
                            rect=[new.left(), new.top(), new.right(), new.bottom()])
        else:
            x1, y1, x2, y2 = d["new_line"]
            res = self._run("set_line_points", page=page + 1, id=xref, x1=x1, y1=y1, x2=x2, y2=y2)
        # page redessinée tout de suite : l'aperçu laisse place au résultat sans clignoter
        self.render_visible()
        self._clear_ghost()
        if res:
            self.select_annotation(page, res["id"])
        else:
            self._refresh_selection()

    def _hover_cursor(self, e):
        if not self.model.doc or self.tool == "hand":
            return
        h = self._handle_at(e.position()) if self._handles else None
        if h and self._sel_info and self._sel_info["mode"] in ("box", "line"):
            self.viewport().setCursor(HANDLE_CURSORS[h])
            return
        hit = self._hit(e.position().toPoint())
        cur = None
        if hit and self._inside_selection(*hit) and self._sel_info["mode"] != "locked":
            cur = Qt.SizeAllCursor
        elif hit and self.tool == "select":
            xref = core.annotation_at(self.model.doc, hit[0], hit[1].x(), hit[1].y())
            cur = Qt.SizeAllCursor if xref else Qt.ArrowCursor
        self.viewport().setCursor(QCursor(cur) if cur is not None else self._tool_cursor())

    def _tool_cursor(self):
        cursors = {"select": Qt.ArrowCursor, "hand": Qt.OpenHandCursor, "text": Qt.IBeamCursor,
                   "eraser": Qt.PointingHandCursor, "strike": Qt.IBeamCursor, "replace": Qt.IBeamCursor,
                   "comment": Qt.IBeamCursor, "insert": Qt.IBeamCursor}
        return QCursor(cursors.get(self.tool, Qt.CrossCursor))

    # ------------------------------------------------------------------ clic droit, copier / coller
    def contextMenuEvent(self, e):  # noqa: N802
        if not self.model.doc:
            return
        hit = self._hit(e.pos())
        if not hit:
            return
        page, pt = hit
        if self._inside_selection(page, pt):
            xref = self._sel[1]
        else:
            xref = core.annotation_at(self.model.doc, page, pt.x(), pt.y())
            if xref:
                self.select_annotation(page, xref)
        menu = QMenu(self)
        if xref and self._sel_info:
            info = self._sel_info
            t = info["type"]
            if t in ("FreeText", "Text"):
                menu.addAction("Modifier le texte…", lambda: self.edit_annotation_text(page, xref))
            if t not in ("Stamp", "Caret"):
                cm = menu.addMenu("Couleur du texte" if t == "FreeText" else "Couleur")
                for name, c in STYLE_COLORS:
                    cm.addAction(_swatch(c), name, lambda c=c: self._style(color=c))
                cm.addSeparator()
                cm.addAction("Autre couleur…", lambda: self._pick_color("color"))
            if t in ("Square", "Circle", "FreeText", "Polygon"):
                fm = menu.addMenu("Remplissage")
                fm.addAction("Aucun (transparent)", lambda: self._style(fill="none"))
                for name, c in STYLE_COLORS:
                    fm.addAction(_swatch(c), name, lambda c=c: self._style(fill=c))
                fm.addSeparator()
                fm.addAction("Autre couleur…", lambda: self._pick_color("fill"))
            if t in ("Square", "Circle", "Line", "Ink", "Polygon", "PolyLine"):
                wm = menu.addMenu("Épaisseur du trait")
                for w in (0.5, 1, 2, 3, 5, 8):
                    wm.addAction(f"{w:g} pt", lambda w=w: self._style(width=w))
            if info["mode"] != "locked":
                om = menu.addMenu("Opacité")
                for o in (100, 75, 50, 25):
                    om.addAction(f"{o} %", lambda o=o: self._style(opacity=o / 100))
                menu.addSeparator()
                menu.addAction("Dupliquer", self.duplicate_selected)
                menu.addAction("Copier\tCtrl+C", self.copy_selected)
            menu.addSeparator()
            menu.addAction("Supprimer\tSuppr", self.delete_selected)
        if self._clip:
            if not menu.isEmpty():
                menu.addSeparator()
            menu.addAction("Coller ici\tCtrl+V", lambda: self.paste(page, pt))
        if not menu.isEmpty():
            menu.exec(e.globalPos())

    def _style(self, **kw):
        if not self._sel:
            return
        page, xref = self._sel
        self._select_result(page, self._run("set_annotation_style", page=page + 1, id=xref, **kw))

    def _pick_color(self, key: str):
        c = QColorDialog.getColor(QColor((self._sel_info or {}).get("color") or "#e53935"), self, "Couleur")
        if c.isValid():
            self._style(**{key: c.name()})

    def duplicate_selected(self):
        if self._sel and self._sel_info and self._sel_info["mode"] != "locked":
            page, xref = self._sel
            self._select_result(page, self._run("duplicate_annotation", page=page + 1, id=xref))

    def copy_selected(self) -> bool:
        if not self._sel or not self._sel_info or self._sel_info["mode"] == "locked":
            return False
        self._clip = self._sel
        self._paste_n = 0
        self.status.emit("Annotation copiée : Ctrl+V pour la coller sur la page affichée")
        return True

    def paste(self, page: int | None = None, at: QPointF | None = None) -> bool:
        if not self._clip or not self.model.doc:
            return False
        src_page, xref = self._clip
        info = core.annotation_info(self.model.doc, src_page, xref) if src_page < self.model.page_count else None
        if not info:
            self._clip = None
            return False
        page = self.current_page() if page is None else page
        kw = {}
        if at is not None:
            kw = {"dx": at.x() - info["rect"][0], "dy": at.y() - info["rect"][1]}
        elif page == src_page:
            self._paste_n += 1
            kw = {"dx": 14 * self._paste_n, "dy": 14 * self._paste_n}
        res = self._run("duplicate_annotation", page=src_page + 1, id=xref,
                        to_page=page + 1 if page != src_page else None, **kw)
        self._select_result(page, res)
        return bool(res)

    def delete_selected(self) -> bool:
        if not self._sel:
            return False
        page, xref = self._sel
        self.clear_selection()
        self._run("delete_annotation", page=page + 1, id=xref)
        return True

    def nudge_selected(self, dx: float, dy: float):
        if self._sel:
            page, xref = self._sel
            res = self._run("move_annotation", page=page + 1, id=xref, dx=dx, dy=dy)
            if res:
                self.select_annotation(page, res["id"])

    def edit_annotation_text(self, page: int, xref: int):
        info = core.annotation_info(self.model.doc, page, xref)
        if not info or info["type"] not in ("FreeText", "Text"):
            return
        text, ok = QInputDialog.getMultiLineText(self, "Modifier le texte", "Texte :", info.get("content", ""))
        if ok:
            self._run("set_annotation_text", page=page + 1, id=xref, text=text)

    def keyPressEvent(self, e):  # noqa: N802
        k = e.key()
        if k in (Qt.Key_Delete, Qt.Key_Backspace) and self.delete_selected():
            return
        ctrl = bool(e.modifiers() & Qt.ControlModifier)
        if ctrl and k == Qt.Key_C and self.copy_selected():
            return
        if ctrl and k == Qt.Key_V and self.paste():
            return
        if self._drag and k == Qt.Key_Escape:
            self._drag = None
            self._clear_ghost()
            self._refresh_selection()
            return
        if self._sel and k in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down):
            step = 10 if e.modifiers() & Qt.ShiftModifier else 1
            dx = {Qt.Key_Left: -step, Qt.Key_Right: step}.get(k, 0)
            dy = {Qt.Key_Up: -step, Qt.Key_Down: step}.get(k, 0)
            self.nudge_selected(dx, dy)
            return
        if k == Qt.Key_Escape:
            if self._draw:
                self.scene().removeItem(self._draw["item"])
                self._draw = None
            self.clear_selection()
            return
        super().keyPressEvent(e)


def _snap_angle(a: QPointF, b: QPointF, step: float = 15) -> QPointF:
    """b ramené sur l'angle multiple de `step` degrés le plus proche, autour de a."""
    dx, dy = b.x() - a.x(), b.y() - a.y()
    length = math.hypot(dx, dy)
    ang = round(math.degrees(math.atan2(dy, dx)) / step) * step
    return QPointF(a.x() + length * math.cos(math.radians(ang)), a.y() + length * math.sin(math.radians(ang)))


def _dist_to_segment(p: QPointF, a: QPointF, b: QPointF) -> float:
    dx, dy = b.x() - a.x(), b.y() - a.y()
    length2 = dx * dx + dy * dy
    t = 0 if length2 == 0 else max(0, min(1, ((p.x() - a.x()) * dx + (p.y() - a.y()) * dy) / length2))
    return math.hypot(p.x() - (a.x() + t * dx), p.y() - (a.y() + t * dy))


def _resize_rect(r: QRectF, handle: str, d: QPointF, keep_ratio: bool, min_size: float = 4) -> QRectF:
    """Nouveau cadre quand on tire la poignée `handle` (nw, n, ne, e, se, s, sw, w) de d."""
    x0, y0, x1, y1 = r.left(), r.top(), r.right(), r.bottom()
    if "w" in handle:
        x0 = min(x0 + d.x(), x1 - min_size)
    if "e" in handle:
        x1 = max(x1 + d.x(), x0 + min_size)
    if handle.startswith("n"):
        y0 = min(y0 + d.y(), y1 - min_size)
    if handle.startswith("s"):
        y1 = max(y1 + d.y(), y0 + min_size)
    if keep_ratio and r.width() > 0 and r.height() > 0:
        ratio = r.width() / r.height()
        w, h = x1 - x0, y1 - y0
        if handle in ("n", "s"):
            w = h * ratio
            cx = r.center().x()
            x0, x1 = cx - w / 2, cx + w / 2
        elif handle in ("e", "w"):
            h = w / ratio
            cy = r.center().y()
            y0, y1 = cy - h / 2, cy + h / 2
        else:
            if w / ratio > h:
                h = w / ratio
            else:
                w = h * ratio
            if "w" in handle:
                x0 = x1 - w
            else:
                x1 = x0 + w
            if handle.startswith("n"):
                y0 = y1 - h
            else:
                y1 = y0 + h
    return QRectF(QPointF(x0, y0), QPointF(x1, y1))


def _swatch(c: str):
    from .icons import color_swatch
    return color_swatch(QColor(c), 14)
