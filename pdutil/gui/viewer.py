"""Vue principale : pages en défilement continu + outils d'annotation à la souris."""
from __future__ import annotations

import getpass
import math

import pymupdf as fitz
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QCursor, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QFileDialog, QGraphicsEllipseItem, QToolTip, QGraphicsItem, QGraphicsLineItem,
                               QGraphicsPathItem, QGraphicsRectItem, QGraphicsScene, QGraphicsView,
                               QInputDialog, QMessageBox)

from .. import core
from .model import DocModel
from .widgets import PropsBar

GAP = 18
DRAW_TOOLS = {"arrow", "line", "rect", "ellipse", "highlight", "image"}
REVIEW_TOOLS = {"strike": "delete", "replace": "replace", "comment": "comment"}
REVIEW_COLORS = {"delete": "#ef4444", "replace": "#f59e0b", "comment": "#8b5cf6"}
IMAGE_FILTER = "Images (*.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff *.webp)"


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
        self._timer = QTimer(self, singleShot=True, interval=25, timeout=self.render_visible)
        self.verticalScrollBar().valueChanged.connect(self._on_scroll)
        self.horizontalScrollBar().valueChanged.connect(lambda _: self._timer.start())
        model.changed.connect(self.on_model_changed)

    # ================================================================== mise en page
    def rebuild(self, keep_page: int | None = None):
        cur = self._cur_page if keep_page is None else keep_page
        self._sel_item = None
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
        if tool != "select":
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
        if t == "select":
            xref = core.annotation_at(self.model.doc, page, pt.x(), pt.y())
            if xref:
                self.select_annotation(page, xref)
                self._drag = {"page": page, "start": pt, "moved": False,
                              "orig": self._sel_item.pos() if self._sel_item else QPointF()}
            else:
                self.clear_selection()
        elif t == "eraser":
            xref = core.annotation_at(self.model.doc, page, pt.x(), pt.y())
            if xref:
                self._run("delete_annotation", page=page + 1, id=xref)
        elif t == "text":
            text, ok = QInputDialog.getMultiLineText(self, "Ajouter du texte", "Texte :")
            if ok and text.strip():
                self._run("add_text", page=page + 1, x=pt.x(), y=pt.y(), text=text, fontsize=s["fontsize"],
                          color=s["color"], fill=s.get("fill"), opacity=s.get("opacity"))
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
                elif t == "image":
                    pen = QPen(QColor("#1e88e5"), 1.5, Qt.DashLine)
                    item.setPen(pen)
                else:
                    item.setPen(self._pen(s))
                    if s.get("fill"):
                        item.setBrush(QColor(s["fill"]))
            item.setOpacity(s.get("opacity", 1) if t != "image" else 1)
            self.scene().addItem(item)
            self._draw = {"page": page, "start": pt, "end": pt, "item": item}

    def mouseMoveEvent(self, e):  # noqa: N802
        if self._pan is not None:
            d = e.position() - self._pan
            self._pan = e.position()
            self.horizontalScrollBar().setValue(int(self.horizontalScrollBar().value() - d.x()))
            self.verticalScrollBar().setValue(int(self.verticalScrollBar().value() - d.y()))
            return
        if self._drag and self._sel_item:
            hit = self._hit(e.position().toPoint(), clamp_to=self._drag["page"])
            if hit:
                d = hit[1] - self._drag["start"]
                if abs(d.x()) + abs(d.y()) > 1:
                    self._drag["moved"] = True
                self._sel_item.setPos(self._drag["orig"] + d * self.zoom)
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
                self._draw["end"] = pt
                a = self._to_scene(self._draw["page"], self._draw["start"])
                b = self._to_scene(self._draw["page"], pt)
                if isinstance(item, QGraphicsLineItem):
                    item.setLine(a.x(), a.y(), b.x(), b.y())
                else:
                    item.setRect(QRectF(a, b).normalized())
            return
        self._hover_tip(e)
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):  # noqa: N802
        if e.button() == Qt.MiddleButton and self._pan is not None:
            self._pan = None
            self.set_tool(self.tool)
            return
        if self._drag:
            drag, self._drag = self._drag, None
            if drag["moved"] and self._sel and self._sel_item:
                d = (self._sel_item.pos() - drag["orig"]) / self.zoom
                page, xref = self._sel
                res = self._run("move_annotation", page=page + 1, id=xref, dx=d.x(), dy=d.y())
                if res:
                    self.select_annotation(page, res["id"])
                else:
                    self._refresh_selection()
            return
        if self._draw:
            draw, self._draw = self._draw, None
            self.scene().removeItem(draw["item"])
            self._commit_draw(draw)
            return
        super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e):  # noqa: N802
        if self.tool == "select" and self.model.doc:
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
            self._run(name, page=page + 1, x1=a.x(), y1=a.y(), x2=b.x(), y2=b.y(), color=s["color"],
                      width=s["width"], opacity=s.get("opacity"))
        elif t in ("rect", "ellipse"):
            if dist < 3:
                return
            self._run("add_rectangle" if t == "rect" else "add_ellipse", page=page + 1, rect=rect,
                      color=s["color"], fill=s.get("fill"), width=s["width"], opacity=s.get("opacity"))
        elif t == "highlight":
            self._highlight(page, rect, dist < 3, a, s)
        elif t == "image":
            self._place_image(page, rect if dist >= 5 else None, a)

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
        self._run("insert_image", page=page + 1, image=path, rect=rect)

    # ------------------------------------------------------------------ sélection
    def select_annotation(self, page: int, xref: int):
        self._sel = (page, xref)
        self._refresh_selection()

    def clear_selection(self):
        self._sel = None
        if self._sel_item is not None:
            self.scene().removeItem(self._sel_item)
            self._sel_item = None

    def selected_annotation(self):
        return self._sel

    def _refresh_selection(self):
        if self._sel_item is not None:
            try:
                self.scene().removeItem(self._sel_item)
            except RuntimeError:
                pass
            self._sel_item = None
        if not self._sel or not self.model.doc or self._sel[0] >= len(self.items):
            self._sel = None
            return
        info = core.annotation_info(self.model.doc, *self._sel)
        if not info:
            self._sel = None
            return
        x0, y0, x1, y1 = info["rect"]
        it = self.items[self._sel[0]]
        r = QRectF(x0 * self.zoom - 3, y0 * self.zoom - 3, (x1 - x0) * self.zoom + 6, (y1 - y0) * self.zoom + 6)
        item = QGraphicsRectItem(r)
        pen = QPen(QColor("#1e88e5"), 1.5, Qt.DashLine)
        item.setPen(pen)
        item.setBrush(QBrush(QColor(30, 136, 229, 25)))
        item.setPos(it.pos())
        item.setZValue(10)
        self.scene().addItem(item)
        self._sel_item = item
        self.status.emit(f"Sélection : {info['type_fr']} (Suppr pour effacer, flèches pour déplacer, "
                         f"double-clic pour modifier le texte)")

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
