"""Dialogues des fonctions avancées (2.0) et panneau des signets."""
from __future__ import annotations

import os
import time
from pathlib import Path

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMessageBox, QPushButton, QRadioButton, QSlider, QSpinBox,
                               QTableWidget, QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from .. import paths
from .widgets import ColorButton

POS_ITEMS = [("En bas, au centre", "bottom-center"), ("En bas, à droite", "bottom-right"),
             ("En bas, à gauche", "bottom-left"), ("En haut, au centre", "top-center"),
             ("En haut, à droite", "top-right"), ("En haut, à gauche", "top-left")]
MM = 72 / 25.4


def _buttons(dlg: QDialog, ok_text: str = "OK") -> QDialogButtonBox:
    bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    bb.button(QDialogButtonBox.Ok).setText(ok_text)
    bb.button(QDialogButtonBox.Ok).setProperty("kind", "primary")
    bb.button(QDialogButtonBox.Cancel).setText("Annuler")
    bb.accepted.connect(dlg.accept)
    bb.rejected.connect(dlg.reject)
    return bb


def _pages_combo() -> QComboBox:
    c = QComboBox()
    c.addItem("Toutes les pages", "all")
    c.addItem("Page courante / pages sélectionnées", "sel")
    return c


# =========================================================================== sécurité
class ProtectDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Protéger par mot de passe")
        lay = QVBoxLayout(self)
        info = QLabel("Une copie chiffrée (AES-256) sera enregistrée. Il faudra le mot de passe pour l'ouvrir.")
        info.setWordWrap(True)
        info.setObjectName("muted")
        lay.addWidget(info)
        f = QFormLayout()
        self.pw = QLineEdit()
        self.pw.setEchoMode(QLineEdit.Password)
        self.pw2 = QLineEdit()
        self.pw2.setEchoMode(QLineEdit.Password)
        f.addRow("Mot de passe :", self.pw)
        f.addRow("Confirmation :", self.pw2)
        self.print_ = QCheckBox("Autoriser l'impression")
        self.print_.setChecked(True)
        self.copy = QCheckBox("Autoriser le copier-coller du texte")
        self.copy.setChecked(True)
        self.edit = QCheckBox("Autoriser les modifications")
        f.addRow("", self.print_)
        f.addRow("", self.copy)
        f.addRow("", self.edit)
        lay.addLayout(f)
        lay.addWidget(_buttons(self, "Enregistrer la copie protégée…"))

    def accept(self):
        if not self.pw.text():
            QMessageBox.warning(self, "PDUtil", "Saisis un mot de passe.")
            return
        if self.pw.text() != self.pw2.text():
            QMessageBox.warning(self, "PDUtil", "Les deux mots de passe sont différents.")
            return
        super().accept()

    def values(self) -> dict:
        return {"password": self.pw.text(), "allow_print": self.print_.isChecked(),
                "allow_copy": self.copy.isChecked(), "allow_edit": self.edit.isChecked()}


class CompressDialog(QDialog):
    PRESETS = [("Écran / e-mail (150 ppp, recommandé)", 150, 75), ("Très léger (100 ppp)", 100, 60),
               ("Impression (200 ppp)", 200, 85), ("Images intactes (nettoyage seul)", 0, 0)]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Compresser le PDF")
        lay = QVBoxLayout(self)
        f = QFormLayout()
        self.preset = QComboBox()
        for label, *_ in self.PRESETS:
            self.preset.addItem(label)
        f.addRow("Qualité :", self.preset)
        self.gray = QCheckBox("Images en niveaux de gris")
        self.meta = QCheckBox("Retirer les métadonnées (titre, auteur…)")
        f.addRow("", self.gray)
        f.addRow("", self.meta)
        lay.addLayout(f)
        lay.addWidget(_buttons(self, "Enregistrer la copie compressée…"))

    def values(self) -> dict:
        _, dpi, q = self.PRESETS[self.preset.currentIndex()]
        return {"image_dpi": dpi, "image_quality": q or 75, "grayscale": self.gray.isChecked(),
                "remove_metadata": self.meta.isChecked()}


# =========================================================================== numéros / en-têtes
class PageTextDialog(QDialog):
    def __init__(self, numbers: bool, parent=None):
        super().__init__(parent)
        self.numbers = numbers
        self.setWindowTitle("Numéroter les pages" if numbers else "En-tête / pied de page")
        lay = QVBoxLayout(self)
        f = QFormLayout()
        self.text = QComboBox() if numbers else QLineEdit()
        if numbers:
            self.text.setEditable(True)
            self.text.addItems(["{n} / {total}", "Page {n}", "Page {n} sur {total}", "{n}", "- {n} -"])
        else:
            self.text.setPlaceholderText("Ex. : Devis n° 2026-12 — {date}")
        f.addRow("Texte :", self.text)
        hint = QLabel("Variables : {n} numéro · {total} nombre de pages · {date} · {title} · {filename}")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        f.addRow("", hint)
        self.pos = QComboBox()
        for label, key in POS_ITEMS:
            self.pos.addItem(label, key)
        if not numbers:
            self.pos.setCurrentIndex(3)
        f.addRow("Position :", self.pos)
        self.size = QDoubleSpinBox()
        self.size.setRange(5, 40)
        self.size.setValue(9)
        f.addRow("Taille :", self.size)
        self.color = ColorButton(False, "Couleur")
        self.color.set_color("#444444")
        f.addRow("Couleur :", self.color)
        self.bold = QCheckBox("Gras")
        f.addRow("", self.bold)
        self.margin = QDoubleSpinBox()
        self.margin.setRange(0, 60)
        self.margin.setValue(8.5)
        self.margin.setSuffix(" mm")
        f.addRow("Marge :", self.margin)
        self.start = QSpinBox()
        self.start.setRange(0, 99999)
        self.start.setValue(1)
        if numbers:
            f.addRow("Commencer à :", self.start)
        self.skip = QCheckBox("Pas sur la première page (page de garde)")
        f.addRow("", self.skip)
        self.scope = _pages_combo()
        f.addRow("Pages :", self.scope)
        lay.addLayout(f)
        lay.addWidget(_buttons(self, "Ajouter"))

    def values(self) -> dict:
        t = self.text.currentText() if self.numbers else self.text.text()
        v = {"position": self.pos.currentData(), "fontsize": self.size.value(), "color": self.color.color(),
             "bold": self.bold.isChecked(), "margin": self.margin.value() * MM, "skip_first": self.skip.isChecked()}
        if self.numbers:
            v["format"] = t
            v["start_number"] = self.start.value()
        else:
            v["text"] = t
        return v


class WatermarkDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Filigrane")
        lay = QVBoxLayout(self)
        f = QFormLayout()
        self.text = QComboBox()
        self.text.setEditable(True)
        self.text.addItems(["BROUILLON", "DEVIS", "CONFIDENTIEL", "COPIE", "PAYÉ", "ANNULÉ"])
        f.addRow("Texte :", self.text)
        row = QHBoxLayout()
        self.image = QLineEdit()
        self.image.setPlaceholderText("(optionnel) image à la place du texte")
        b = QPushButton("Parcourir…")
        b.clicked.connect(self._pick)
        row.addWidget(self.image)
        row.addWidget(b)
        f.addRow("Image :", row)
        self.color = ColorButton(False, "Couleur")
        self.color.set_color("#e53935")
        f.addRow("Couleur :", self.color)
        self.opacity = QSlider(Qt.Horizontal)
        self.opacity.setRange(5, 80)
        self.opacity.setValue(20)
        f.addRow("Opacité :", self.opacity)
        self.angle = QSpinBox()
        self.angle.setRange(-90, 90)
        self.angle.setValue(45)
        self.angle.setSuffix(" °")
        f.addRow("Angle :", self.angle)
        self.behind = QCheckBox("Sous le contenu (ne masque pas le texte)")
        f.addRow("", self.behind)
        self.scope = _pages_combo()
        f.addRow("Pages :", self.scope)
        lay.addLayout(f)
        lay.addWidget(_buttons(self, "Ajouter"))

    def _pick(self):
        p, _ = QFileDialog.getOpenFileName(self, "Image", "", "Images (*.png *.jpg *.jpeg *.bmp *.gif *.webp)")
        if p:
            self.image.setText(p)

    def values(self) -> dict:
        img = self.image.text().strip()
        return {"text": None if img else self.text.currentText(), "image": img or None,
                "color": self.color.color(), "opacity": self.opacity.value() / 100, "angle": self.angle.value(),
                "behind": self.behind.isChecked()}


# =========================================================================== formulaire
class FormDialog(QDialog):
    def __init__(self, fields: list[dict], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Remplir le formulaire")
        self.resize(620, 480)
        self.fields = [f for f in fields if f["type"] in ("text", "checkbox", "radio", "combobox", "listbox")]
        lay = QVBoxLayout(self)
        if not self.fields:
            lay.addWidget(QLabel("Ce document ne contient pas de champ de formulaire."))
            bb = QDialogButtonBox(QDialogButtonBox.Close)
            bb.rejected.connect(self.reject)
            lay.addWidget(bb)
            return
        self.table = QTableWidget(len(self.fields), 3)
        self.table.setHorizontalHeaderLabels(["Page", "Champ", "Valeur"])
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.editors = []
        radios: dict[str, QButtonGroup] = {}
        for i, fd in enumerate(self.fields):
            self.table.setItem(i, 0, _ro(str(fd["page"])))
            self.table.setItem(i, 1, _ro(fd["label"] or fd["name"]))
            t = fd["type"]
            if t == "text":
                w = QLineEdit(str(fd["value"] or ""))
            elif t in ("checkbox", "radio"):
                w = QCheckBox(fd.get("on_value", "") if t == "radio" else "")
                w.setChecked(str(fd["value"]) not in ("Off", "", "False", "None"))
                if t == "radio":
                    g = radios.setdefault(fd["name"], QButtonGroup(self))
                    g.setExclusive(False)
                    g.addButton(w)
            else:
                w = QComboBox()
                w.addItems([o if isinstance(o, str) else str(o[0]) for o in fd.get("options") or []])
                w.setEditable(t == "combobox")
                w.setCurrentText(str(fd["value"] or ""))
            w.setEnabled(not fd["read_only"])
            self.table.setCellWidget(i, 2, w)
            self.editors.append(w)
        lay.addWidget(self.table)
        self.flatten = QCheckBox("Figer le formulaire après remplissage (non modifiable)")
        lay.addWidget(self.flatten)
        lay.addWidget(_buttons(self, "Remplir"))

    def values(self) -> dict:
        out: dict = {}
        for fd, w in zip(self.fields, self.editors):
            if fd["type"] == "text":
                out[fd["name"]] = w.text()
            elif fd["type"] == "checkbox":
                out[fd["name"]] = w.isChecked()
            elif fd["type"] == "radio":
                if w.isChecked():
                    out[fd["name"]] = fd.get("on_value")
            else:
                out[fd["name"]] = w.currentText()
        return out


def _ro(text: str):
    from PySide6.QtWidgets import QTableWidgetItem
    it = QTableWidgetItem(text)
    it.setFlags(it.flags() & ~Qt.ItemIsEditable)
    return it


# =========================================================================== signature
def signatures_dir() -> Path:
    d = paths.data_dir() / "signatures"
    d.mkdir(parents=True, exist_ok=True)
    return d


class SignaturePad(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(460, 170)
        self.strokes: list[list[QPointF]] = []
        self.setCursor(Qt.CrossCursor)

    def clear(self):
        self.strokes = []
        self.update()

    def mousePressEvent(self, e):  # noqa: N802
        self.strokes.append([e.position()])
        self.update()

    def mouseMoveEvent(self, e):  # noqa: N802
        if self.strokes and e.buttons() & Qt.LeftButton:
            self.strokes[-1].append(e.position())
            self.update()

    def _paint(self, p: QPainter, scale: float = 1.0):
        p.setRenderHint(QPainter.Antialiasing)
        pen = QPen(QColor("#1a237e"), 2.6 * scale)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)
        for s in self.strokes:
            if len(s) == 1:
                p.drawPoint(s[0] * scale)
                continue
            path = QPainterPath(s[0] * scale)
            for i in range(1, len(s)):
                mid = (s[i - 1] + s[i]) / 2
                path.quadTo(s[i - 1] * scale, mid * scale)
            path.lineTo(s[-1] * scale)
            p.drawPath(path)

    def paintEvent(self, e):  # noqa: N802
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("white"))
        p.setPen(QPen(QColor("#d1d5db"), 1, Qt.DashLine))
        p.drawLine(20, self.height() - 35, self.width() - 20, self.height() - 35)
        self._paint(p)
        if not self.strokes:
            p.setPen(QColor("#9ca3af"))
            p.drawText(self.rect(), Qt.AlignCenter, "Signe ici avec la souris")
        p.end()

    def save_png(self, path: Path) -> bool:
        if not self.strokes:
            return False
        pts = [pt for s in self.strokes for pt in s]
        x0 = min(p.x() for p in pts) - 6
        y0 = min(p.y() for p in pts) - 6
        x1 = max(p.x() for p in pts) + 6
        y1 = max(p.y() for p in pts) + 6
        sc = 3.0
        img = QImage(int((x1 - x0) * sc), int((y1 - y0) * sc), QImage.Format_ARGB32)
        img.fill(Qt.transparent)
        p = QPainter(img)
        p.translate(-x0 * sc, -y0 * sc)
        self._paint(p, sc)
        p.end()
        return img.save(str(path))


class SignatureDialog(QDialog):
    """Choix de la signature : dessinée, écrite (police manuscrite) ou image importée."""

    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.setWindowTitle("Signer le document")
        self.resize(560, 470)
        lay = QVBoxLayout(self)
        self.tabs = QTabWidget()
        # enregistrées
        saved = QWidget()
        sl = QVBoxLayout(saved)
        self.saved_list = QListWidget()
        from PySide6.QtCore import QSize
        self.saved_list.setIconSize(QSize(160, 56))
        sl.addWidget(self.saved_list)
        rm = QPushButton("Supprimer cette signature")
        rm.setProperty("kind", "danger")
        rm.clicked.connect(self._remove_saved)
        sl.addWidget(rm, 0, Qt.AlignRight)
        self.tabs.addTab(saved, "Mes signatures")
        # dessin
        draw = QWidget()
        dl = QVBoxLayout(draw)
        self.pad = SignaturePad()
        dl.addWidget(self.pad)
        clr = QPushButton("Effacer")
        clr.clicked.connect(self.pad.clear)
        dl.addWidget(clr, 0, Qt.AlignRight)
        self.tabs.addTab(draw, "Dessiner")
        # nom écrit
        typed = QWidget()
        tl = QFormLayout(typed)
        self.name = QLineEdit(self.settings.get("signature_name", ""))
        self.name.setPlaceholderText("Prénom Nom")
        tl.addRow("Nom :", self.name)
        self.preview = QLabel()
        self.preview.setMinimumHeight(80)
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setStyleSheet("background:white;border:1px solid #e5e7eb;border-radius:8px;color:#1a237e;")
        fam = self._script_family()
        if fam:
            f = QFont(fam)
            f.setPixelSize(40)
            self.preview.setFont(f)
        self.name.textChanged.connect(self.preview.setText)
        self.preview.setText(self.name.text())
        tl.addRow("", self.preview)
        self.tabs.addTab(typed, "Écrire")
        # image
        imgw = QWidget()
        il = QHBoxLayout(imgw)
        self.image = QLineEdit()
        self.image.setPlaceholderText("Photo ou scan de ta signature (le fond blanc est rendu transparent)")
        b = QPushButton("Parcourir…")
        b.clicked.connect(self._pick)
        il.addWidget(self.image)
        il.addWidget(b)
        self.tabs.addTab(imgw, "Image")
        lay.addWidget(self.tabs)
        f = QFormLayout()
        self.label = QLineEdit(self.settings.get("signature_label", ""))
        self.label.setPlaceholderText("(optionnel) ex. : Bon pour accord, Le client")
        f.addRow("Mention :", self.label)
        self.date = QCheckBox("Ajouter « Signé le " + time.strftime("%d/%m/%Y") + " »")
        self.date.setChecked(True)
        f.addRow("", self.date)
        lay.addLayout(f)
        note = QLabel("Signature visible (comme une signature manuscrite scannée), pas une signature électronique "
                      "certifiée.")
        note.setObjectName("muted")
        note.setWordWrap(True)
        lay.addWidget(note)
        lay.addWidget(_buttons(self, "Choisir puis cliquer sur la page"))
        self._fill_saved()
        self.tabs.setCurrentIndex(0 if self.saved_list.count() else 1)

    @staticmethod
    def _script_family() -> str | None:
        fams = set(QFontDatabase.families())
        for f in ("Segoe Script", "Ink Free", "Dancing Script", "Lucida Handwriting"):
            if f in fams:
                return f
        return None

    def _fill_saved(self):
        from PySide6.QtGui import QIcon, QPixmap
        self.saved_list.clear()
        for p in sorted(signatures_dir().glob("*.png"), key=os.path.getmtime, reverse=True):
            it = QListWidgetItem(QIcon(QPixmap(str(p))), "")
            it.setData(Qt.UserRole, str(p))
            self.saved_list.addItem(it)
        if self.saved_list.count():
            self.saved_list.setCurrentRow(0)

    def _remove_saved(self):
        it = self.saved_list.currentItem()
        if it:
            try:
                os.remove(it.data(Qt.UserRole))
            except OSError:
                pass
            self._fill_saved()

    def _pick(self):
        p, _ = QFileDialog.getOpenFileName(self, "Image de signature", "",
                                           "Images (*.png *.jpg *.jpeg *.bmp *.gif *.webp)")
        if p:
            self.image.setText(p)

    def accept(self):
        tab = self.tabs.currentIndex()
        spec: dict = {"label": self.label.text().strip() or None, "date": self.date.isChecked()}
        if tab == 0:
            it = self.saved_list.currentItem()
            if not it:
                QMessageBox.information(self, "PDUtil", "Aucune signature enregistrée : dessine-en une.")
                return
            spec["image"] = it.data(Qt.UserRole)
        elif tab == 1:
            path = signatures_dir() / f"signature_{int(time.time())}.png"
            if not self.pad.save_png(path):
                QMessageBox.information(self, "PDUtil", "Dessine ta signature dans le cadre.")
                return
            spec["image"] = str(path)
            spec["remove_background"] = False
        elif tab == 2:
            if not self.name.text().strip():
                QMessageBox.information(self, "PDUtil", "Écris ton nom.")
                return
            spec["name"] = self.name.text().strip()
            self.settings.set("signature_name", spec["name"])
        else:
            if not os.path.exists(self.image.text()):
                QMessageBox.information(self, "PDUtil", "Choisis une image.")
                return
            spec["image"] = self.image.text()
        self.settings.set("signature_label", self.label.text().strip())
        self.spec = spec
        super().accept()


# =========================================================================== lien, recadrage, format
class LinkDialog(QDialog):
    def __init__(self, page_count: int, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Ajouter un lien")
        lay = QVBoxLayout(self)
        self.r_url = QRadioButton("Vers une adresse web ou e-mail")
        self.r_url.setChecked(True)
        self.url = QLineEdit()
        self.url.setPlaceholderText("https://… ou nom@exemple.fr")
        self.r_page = QRadioButton("Vers une page du document")
        self.page = QSpinBox()
        self.page.setRange(1, page_count)
        for w in (self.r_url, self.url, self.r_page, self.page):
            lay.addWidget(w)
        self.border = QCheckBox("Encadrer le lien (pointillés bleus)")
        lay.addWidget(self.border)
        lay.addWidget(_buttons(self, "Ajouter"))

    def values(self) -> dict:
        if self.r_url.isChecked():
            return {"url": self.url.text().strip(), "border": self.border.isChecked()}
        return {"to_page": self.page.value(), "border": self.border.isChecked()}


class CropDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Recadrer les pages")
        lay = QVBoxLayout(self)
        f = QFormLayout()
        self.m = []
        for lab in ("Gauche", "Haut", "Droite", "Bas"):
            s = QDoubleSpinBox()
            s.setRange(0, 300)
            s.setSuffix(" mm")
            s.setValue(10)
            f.addRow(lab + " :", s)
            self.m.append(s)
        self.scope = _pages_combo()
        f.addRow("Pages :", self.scope)
        lay.addLayout(f)
        n = QLabel("Rien n'est effacé : le recadrage masque seulement les bords.")
        n.setObjectName("muted")
        lay.addWidget(n)
        lay.addWidget(_buttons(self, "Recadrer"))

    def values(self) -> dict:
        return {"margins": [s.value() * MM for s in self.m]}


class ResizeDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Format des pages")
        lay = QVBoxLayout(self)
        f = QFormLayout()
        self.size = QComboBox()
        for k in ("a4", "a3", "a5", "letter", "legal"):
            self.size.addItem(k.upper() if len(k) == 2 else k.capitalize(), k)
        f.addRow("Format :", self.size)
        self.orient = QComboBox()
        for lab, k in (("Automatique (garde l'orientation)", "auto"), ("Portrait", "portrait"),
                       ("Paysage", "landscape")):
            self.orient.addItem(lab, k)
        f.addRow("Orientation :", self.orient)
        self.scope = _pages_combo()
        f.addRow("Pages :", self.scope)
        lay.addLayout(f)
        n = QLabel("Le contenu est mis à l'échelle et centré ; les annotations sont intégrées à la page.")
        n.setObjectName("muted")
        n.setWordWrap(True)
        lay.addWidget(n)
        lay.addWidget(_buttons(self, "Appliquer"))

    def values(self) -> dict:
        return {"size": self.size.currentData(), "orientation": self.orient.currentData()}


# =========================================================================== comparaison
class CompareDialog(QDialog):
    def __init__(self, res: dict, name_a: str, name_b: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Comparaison")
        self.resize(640, 480)
        lay = QVBoxLayout(self)
        head = QLabel(f"<b>{name_a}</b> → <b>{name_b}</b> : "
                      + ("documents identiques." if res["identical"] else f"{res['count']} différence(s)."))
        head.setWordWrap(True)
        lay.addWidget(head)
        self.list = QListWidget()
        for c in res["changes"]:
            t = f"Page {c['page']} · {c['type']}"
            if c.get("old"):
                t += f"\n   avant : {c['old'][:160]}"
            if c.get("new"):
                t += f"\n   après : {c['new'][:160]}"
            it = QListWidgetItem(t)
            it.setForeground(QColor({"ajouté": "#166534", "supprimé": "#b91c1c"}.get(c["type"], "#1f2937")))
            self.list.addItem(it)
        lay.addWidget(self.list)
        bb = QDialogButtonBox()
        self.save_btn = bb.addButton("Enregistrer une copie annotée…", QDialogButtonBox.AcceptRole)
        self.save_btn.setProperty("kind", "primary")
        self.save_btn.setEnabled(not res["identical"])
        bb.addButton("Fermer", QDialogButtonBox.RejectRole)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)


# =========================================================================== signets
class BookmarksPanel(QWidget):
    activated = Signal(int)  # page 0-based

    def __init__(self, model, current_page, parent=None):
        super().__init__(parent)
        self.model = model
        self.current_page = current_page
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.itemClicked.connect(lambda it, _c: self.activated.emit(it.data(0, Qt.UserRole + 1) - 1))
        self.tree.itemChanged.connect(self._renamed)
        lay.addWidget(self.tree)
        row = QHBoxLayout()
        for text, fn, tip in (("+ Signet", self.add, "Signet vers la page affichée (Ctrl+Maj+B)"),
                              ("+ Sous-signet", lambda: self.add(sub=True), "Sous-signet du signet sélectionné"),
                              ("Suppr.", self.delete, "Supprimer le signet sélectionné")):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.setProperty("kind", "danger" if text == "Suppr." else "ghost")
            b.clicked.connect(fn)
            row.addWidget(b)
        lay.addLayout(row)
        self.empty = QLabel("Aucun signet. Ajoute-en pour naviguer rapidement (double-clic pour renommer).")
        self.empty.setObjectName("muted")
        self.empty.setWordWrap(True)
        lay.addWidget(self.empty)
        self._loading = False
        model.changed.connect(lambda _p: self.refresh())

    def refresh(self):
        self._loading = True
        self.tree.clear()
        toc = self.model.doc.get_toc(simple=True) if self.model.doc else []
        stack: list[QTreeWidgetItem] = []
        for i, (lvl, title, page) in enumerate(toc):
            it = QTreeWidgetItem([f"{title}"])
            it.setToolTip(0, f"Page {page}")
            it.setData(0, Qt.UserRole, i)
            it.setData(0, Qt.UserRole + 1, max(1, page))
            it.setFlags(it.flags() | Qt.ItemIsEditable)
            while len(stack) >= lvl:
                stack.pop()
            (stack[-1].addChild(it) if stack else self.tree.addTopLevelItem(it))
            stack.append(it)
        self.tree.expandAll()
        self.empty.setVisible(not toc)
        self._loading = False

    def _renamed(self, it, _col):
        if self._loading or not self.model.doc:
            return
        idx = it.data(0, Qt.UserRole)
        title = it.text(0).strip()

        def do(doc):
            toc = doc.get_toc(simple=True)
            if 0 <= idx < len(toc) and title:
                toc[idx][1] = title
                doc.set_toc(toc)
        self.model.apply(do, None, "signet renommé")

    def add(self, sub: bool = False):
        if not self.model.doc:
            return
        from PySide6.QtWidgets import QInputDialog
        page = self.current_page() + 1
        title, ok = QInputDialog.getText(self, "Signet", f"Titre du signet (page {page}) :")
        if not ok or not title.strip():
            return
        level = 1
        cur = self.tree.currentItem()
        if sub and cur is not None:
            depth, p = 1, cur
            while p.parent():
                depth += 1
                p = p.parent()
            level = depth + 1
        from .. import advanced
        self.model.apply(lambda d: advanced.add_bookmark(d, title.strip(), page, level), None, "signet ajouté")

    def delete(self):
        it = self.tree.currentItem()
        if it is None or not self.model.doc:
            return
        from .. import advanced
        idx = it.data(0, Qt.UserRole)
        self.model.apply(lambda d: advanced.delete_bookmark(d, idx), None, "signet supprimé")
