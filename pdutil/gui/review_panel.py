"""Panneau « Corrections » : liste des demandes du mode correction (barrer, remplacer, insérer, commenter)."""
from __future__ import annotations

import html

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMessageBox,
                               QPushButton, QVBoxLayout, QWidget)

from .. import core
from ..ops import run_op
from .model import DocModel

KIND_COLORS = {"delete": "#ef4444", "replace": "#f59e0b", "insert": "#2563eb", "comment": "#8b5cf6"}
STATUS_COLORS = {"open": "#4f46e5", "done": "#16a34a", "rejected": "#9ca3af"}


class MarkCard(QFrame):
    def __init__(self, m: dict, panel: "ReviewPanel"):
        super().__init__()
        self.m = m
        self.setObjectName("markCard")
        col = KIND_COLORS[m["kind"]]
        self.setStyleSheet(f"#markCard {{ background: white; border: 1px solid #e5e7eb; border-left: 4px solid {col};"
                           f" border-radius: 8px; }}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(4)
        head = QLabel(f"<span style='color:{col};font-weight:700'>{m['kind_fr']}</span>"
                      f"<span style='color:#6b7280'> · page {m['page']} · {html.escape(m.get('author') or '')}</span>"
                      f"<span style='color:{STATUS_COLORS[m['status']]};font-weight:600'>  ● {m['status_fr']}</span>")
        lay.addWidget(head)
        k = m["kind"]
        if k == "insert":
            body = (f"Insérer <b>« {html.escape(m['insert_text'])} »</b>"
                    f"<br><span style='color:#6b7280'>près de : {html.escape(m['context'][:80])}</span>")
        elif k == "replace":
            body = (f"<s style='color:#b91c1c'>{html.escape(m['text'][:200])}</s> → "
                    f"<b style='color:#166534'>{html.escape(m['replacement'][:200])}</b>")
        elif k == "delete":
            body = f"<s style='color:#b91c1c'>{html.escape(m['text'][:300])}</s>"
        else:
            body = (f"« {html.escape(m['text'][:200])} »"
                    + (f"<br><b>{html.escape(m['comment'])}</b>" if m.get("comment") else ""))
        lbl = QLabel(body.replace("\n", "<br>"))
        lbl.setWordWrap(True)
        lbl.setTextFormat(Qt.RichText)
        lay.addWidget(lbl)
        row = QHBoxLayout()
        row.setSpacing(4)

        def btn(text, tip, fn, kind="ghost"):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.setProperty("kind", kind)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(fn)
            row.addWidget(b)

        if m["status"] == "open":
            if k in ("delete", "replace", "insert"):
                btn("Appliquer", "Supprimer / remplacer réellement le texte dans le PDF", lambda: panel.apply(m),
                    "primary")
            btn("Traité", "Marquer comme traité", lambda: panel.set_status(m, "done"))
            btn("Refuser", "Marquer comme refusé", lambda: panel.set_status(m, "rejected"))
        else:
            btn("Rouvrir", "Remettre « à faire »", lambda: panel.set_status(m, "open"))
        row.addStretch()
        btn("Suppr.", "Supprimer la marque", lambda: panel.delete(m), "danger")
        lay.addLayout(row)


class ReviewPanel(QWidget):
    activated = Signal(int, int)  # page 0-based, xref

    def __init__(self, model: DocModel, parent=None):
        super().__init__(parent)
        self.model = model
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)
        top = QHBoxLayout()
        self.count = QLabel()
        self.count.setStyleSheet("font-weight:600;")
        top.addWidget(self.count)
        top.addStretch()
        self.filter = QComboBox()
        self.filter.addItems(["À faire", "Toutes", "Traitées", "Refusées"])
        self.filter.currentIndexChanged.connect(self.refresh)
        top.addWidget(self.filter)
        lay.addLayout(top)
        hint = QLabel("Barrer <b>B</b> · Remplacer <b>M</b> · Insérer <b>K</b> · Commenter <b>C</b><br>"
                      "<span style='color:#6b7280'>Claude voit ces demandes (outil get_review) et peut les "
                      "appliquer.</span>")
        hint.setWordWrap(True)
        hint.setStyleSheet("font-size: 9pt;")
        lay.addWidget(hint)
        self.list = QListWidget()
        self.list.setObjectName("reviewList")
        self.list.setSpacing(4)
        self.list.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.list.itemClicked.connect(self._clicked)
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.apply_all = QPushButton("Appliquer toutes les corrections")
        self.apply_all.setProperty("kind", "primary")
        self.apply_all.clicked.connect(self.apply_everything)
        row.addWidget(self.apply_all)
        lay.addLayout(row)
        self._timer = QTimer(self, singleShot=True, interval=150, timeout=self.refresh)
        model.changed.connect(lambda _: self._timer.start())
        self.refresh()

    def _status_filter(self) -> str:
        return ["open", "all", "done", "rejected"][self.filter.currentIndex()]

    def refresh(self):
        self.list.clear()
        if not self.model.doc:
            self.count.setText("Aucun document")
            self.apply_all.setEnabled(False)
            return
        marks = core.review_marks(self.model.doc, None, self._status_filter())
        n_open = len(core.review_marks(self.model.doc, None, "open"))
        self.count.setText(f"{n_open} correction(s) à faire")
        self.apply_all.setEnabled(any(m["kind"] in ("delete", "replace", "insert") and m["status"] == "open" for m in marks))
        if not marks:
            it = QListWidgetItem("Aucune correction.\nUtilise les outils de correction de la barre de gauche.")
            it.setFlags(Qt.NoItemFlags)
            it.setTextAlignment(Qt.AlignCenter)
            self.list.addItem(it)
            return
        width = max(200, self.list.viewport().width() - 12)
        for m in marks:
            it = QListWidgetItem()
            it.setData(Qt.UserRole, (m["page"] - 1, m["id"]))
            card = MarkCard(m, self)
            card.setFixedWidth(width)
            card.adjustSize()
            it.setSizeHint(QSize(width, card.sizeHint().height()))
            self.list.addItem(it)
            self.list.setItemWidget(it, card)

    def resizeEvent(self, e):  # noqa: N802
        super().resizeEvent(e)
        self._timer.start()

    def _clicked(self, it: QListWidgetItem):
        data = it.data(Qt.UserRole)
        if data:
            self.activated.emit(*data)

    def _run(self, fn, desc, page):
        try:
            return self.model.apply(fn, [page], desc)
        except core.PdfError as e:
            QMessageBox.warning(self, "PDUtil", str(e))
        return None

    def _report(self, results):
        warns = []
        for r in results or []:
            if r.get("error"):
                warns.append("• " + r["error"])
            for w in r.get("warnings", []):
                warns.append("• " + w)
        if warns:
            QMessageBox.information(self, "PDUtil", "Corrections appliquées, à vérifier :\n\n" + "\n".join(warns[:12]))

    def apply(self, m):
        p = m["page"] - 1
        res = self._run(lambda d: core.apply_review_mark(d, p, m["id"]), f"correction appliquée (page {m['page']})", p)
        if res:
            self._report([res])

    def set_status(self, m, status):
        p = m["page"] - 1
        self._run(lambda d: core.set_review_status(d, p, m["id"], status),
                  f"correction marquée « {core.STATUS_FR[status]} » (page {m['page']})", p)

    def delete(self, m):
        p = m["page"] - 1
        self._run(lambda d: core.delete_annotation(d, p, m["id"]), f"correction supprimée (page {m['page']})", p)

    def apply_everything(self):
        marks = [m for m in core.review_marks(self.model.doc, None, "open")
                 if m["kind"] in ("delete", "replace", "insert")]
        if not marks:
            return
        if QMessageBox.question(self, "PDUtil", f"Appliquer {len(marks)} correction(s) ? Le texte barré sera "
                                "réellement supprimé du PDF (Ctrl+Z possible).") != QMessageBox.Yes:
            return

        try:
            res = self.model.apply(lambda doc: run_op(doc, "apply_review", {}), None,
                                   f"{len(marks)} correction(s) appliquée(s)")
            self._report(res.get("results"))
        except core.PdfError as e:
            QMessageBox.warning(self, "PDUtil", str(e))
