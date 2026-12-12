"""Barre de propriétés des outils d'annotation (couleur, remplissage, épaisseur...)."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtGui import QAction, QColor
from PySide6.QtWidgets import (QColorDialog, QDoubleSpinBox, QLabel, QMenu, QSpinBox, QToolBar, QToolButton,
                               QWidget)

from .icons import color_swatch

PRESETS = [("Rouge", "#e53935"), ("Bleu", "#1e88e5"), ("Vert", "#43a047"), ("Noir", "#000000"),
           ("Jaune", "#ffeb3b"), ("Orange", "#fb8c00"), ("Violet", "#8e24aa"), ("Blanc", "#ffffff")]

TOOL_NAMES = {
    "select": "Sélection", "hand": "Main", "text": "Texte", "arrow": "Flèche", "line": "Trait",
    "rect": "Rectangle", "ellipse": "Ellipse", "freehand": "Dessin libre", "highlight": "Surligner",
    "note": "Note", "image": "Image", "eraser": "Gomme",
    "strike": "Barrer (supprimer)", "replace": "Remplacer le texte", "insert": "Insérer du texte",
    "comment": "Commenter",
    "signature": "Signature", "redact": "Caviarder", "link": "Lien",
}

TOOL_HINTS = {
    "select": "Clique une annotation pour la sélectionner · glisser pour déplacer · Suppr pour effacer",
    "hand": "Glisse pour te déplacer dans le document",
    "text": "Clique où placer le texte",
    "image": "Clique ou trace un cadre, puis choisis l'image",
    "eraser": "Clique une annotation pour l'effacer",
    "strike": "Sélectionne le texte à supprimer : il sera barré en rouge",
    "replace": "Sélectionne le texte à remplacer, puis tape le nouveau texte",
    "insert": "Clique à l'endroit où insérer du texte",
    "comment": "Sélectionne un passage pour le commenter",
    "highlight": "Sélectionne le texte à surligner",
    "signature": "Clique (ou trace un cadre) où signer · la signature se choisit dans Outils > Signer",
    "redact": "Trace un cadre sur ce qu'il faut masquer · Outils > Appliquer les caviardages pour effacer",
    "link": "Trace un cadre sur la zone à rendre cliquable",
}

DEFAULTS = {
    "text": {"color": "#000000", "fill": None, "fontsize": 14, "opacity": 1.0},
    "arrow": {"color": "#e53935", "width": 2.5, "opacity": 1.0},
    "line": {"color": "#e53935", "width": 2.5, "opacity": 1.0},
    "rect": {"color": "#e53935", "fill": None, "width": 2.5, "opacity": 1.0},
    "ellipse": {"color": "#e53935", "fill": None, "width": 2.5, "opacity": 1.0},
    "freehand": {"color": "#e53935", "width": 2.5, "opacity": 1.0},
    "highlight": {"color": "#ffeb3b", "opacity": 1.0},
    "note": {"color": "#ffeb3b"},
}


class ColorButton(QToolButton):
    colorChanged = Signal(object)  # str "#rrggbb" ou None

    def __init__(self, allow_none: bool, tooltip: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.allow_none = allow_none
        self._color: str | None = "#000000"
        self.setToolTip(tooltip)
        self.setPopupMode(QToolButton.MenuButtonPopup)
        self.clicked.connect(self._pick)
        menu = QMenu(self)
        if allow_none:
            a = menu.addAction(color_swatch(None), "Aucun")
            a.triggered.connect(lambda: self.set_color(None, emit=True))
        for name, hexv in PRESETS:
            a = menu.addAction(color_swatch(QColor(hexv)), name)
            a.triggered.connect(lambda _=False, h=hexv: self.set_color(h, emit=True))
        menu.addSeparator()
        menu.addAction("Autre couleur…").triggered.connect(self._pick)
        self.setMenu(menu)
        self.set_color(self._color)

    def color(self) -> str | None:
        return self._color

    def set_color(self, c: str | None, emit: bool = False):
        self._color = c
        self.setIcon(color_swatch(QColor(c) if c else None))
        if emit:
            self.colorChanged.emit(c)

    def _pick(self):
        c = QColorDialog.getColor(QColor(self._color or "#ffffff"), self, "Choisir une couleur")
        if c.isValid():
            self.set_color(c.name(), emit=True)


class PropsBar(QToolBar):
    """Réglages de l'outil courant ; mémorise des réglages distincts pour chaque outil."""

    def __init__(self, parent=None):
        super().__init__("Propriétés", parent)
        self.settings = {k: dict(v) for k, v in DEFAULTS.items()}
        self.tool = "select"
        self._loading = False

        self.title = QLabel("  ")
        self.title.setObjectName("toolTitle")
        self.addWidget(self.title)

        self.color_btn = ColorButton(False, "Couleur")
        self.fill_btn = ColorButton(True, "Remplissage")
        self.width_spin = QDoubleSpinBox(minimum=0.5, maximum=30, singleStep=0.5, decimals=1, suffix=" pt")
        self.width_spin.setToolTip("Épaisseur du trait")
        self.font_spin = QSpinBox(minimum=4, maximum=144, suffix=" pt")
        self.font_spin.setToolTip("Taille du texte")
        self.opacity_spin = QSpinBox(minimum=5, maximum=100, singleStep=5, suffix=" %")
        self.opacity_spin.setToolTip("Opacité")

        self._actions: dict[str, list[QAction]] = {}

        def add(key, label, w):
            acts = []
            if label:
                acts.append(self.addWidget(QLabel(label)))
            acts.append(self.addWidget(w))
            self._actions[key] = acts

        add("color", " Couleur ", self.color_btn)
        add("fill", "  Fond ", self.fill_btn)
        add("width", "  Épaisseur ", self.width_spin)
        add("fontsize", "  Taille ", self.font_spin)
        add("opacity", "  Opacité ", self.opacity_spin)
        self.hint = QLabel()
        self.hint.setObjectName("muted")
        self.addWidget(self.hint)

        self.color_btn.colorChanged.connect(lambda c: self._store("color", c))
        self.fill_btn.colorChanged.connect(lambda c: self._store("fill", c))
        self.width_spin.valueChanged.connect(lambda v: self._store("width", v))
        self.font_spin.valueChanged.connect(lambda v: self._store("fontsize", v))
        self.opacity_spin.valueChanged.connect(lambda v: self._store("opacity", v / 100))
        self.set_tool("select")

    def _store(self, key, value):
        if not self._loading and self.tool in self.settings:
            self.settings[self.tool][key] = value

    def set_tool(self, tool: str):
        self.tool = tool
        s = self.settings.get(tool, {})
        self._loading = True
        self.title.setText(TOOL_NAMES.get(tool, tool))
        self.hint.setText("    " + TOOL_HINTS.get(tool, "Clique-glisse sur la page pour dessiner"))
        for key, acts in self._actions.items():
            for a in acts:
                a.setVisible(key in s)
        if "color" in s:
            self.color_btn.set_color(s["color"])
        if "fill" in s:
            self.fill_btn.set_color(s["fill"])
        if "width" in s:
            self.width_spin.setValue(s["width"])
        if "fontsize" in s:
            self.font_spin.setValue(s["fontsize"])
        if "opacity" in s:
            self.opacity_spin.setValue(round(s["opacity"] * 100))
        self._loading = False

    def get(self, tool: str | None = None) -> dict:
        return dict(self.settings.get(tool or self.tool, {}))
