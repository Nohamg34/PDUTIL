"""Écran d'accueil (aucun document ouvert)."""
from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QToolButton, QVBoxLayout, QWidget

from .. import __version__
from .icons import app_pixmap, icon


class Welcome(QWidget):
    openRequested = Signal()
    mergeRequested = Signal()
    imagesRequested = Signal()
    mcpRequested = Signal()
    recentRequested = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("welcome")
        outer = QVBoxLayout(self)
        outer.addStretch(1)
        card = QFrame()
        card.setObjectName("welcomeCard")
        card.setMaximumWidth(680)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(40, 36, 40, 32)
        lay.setSpacing(14)

        logo = QLabel()
        logo.setPixmap(app_pixmap(72 * 2))
        logo.setScaledContents(True)
        logo.setFixedSize(72, 72)
        lay.addWidget(logo, 0, Qt.AlignHCenter)
        title = QLabel("PDUtil")
        title.setObjectName("welcomeTitle")
        lay.addWidget(title, 0, Qt.AlignHCenter)
        sub = QLabel("Glisse un PDF ou des images ici, ou choisis une action")
        sub.setObjectName("welcomeSub")
        lay.addWidget(sub, 0, Qt.AlignHCenter)

        row = QHBoxLayout()
        row.setSpacing(12)
        for ic, text, sig in (("open", "Ouvrir un PDF", self.openRequested),
                              ("merge", "Fusionner des PDF", self.mergeRequested),
                              ("images_pdf", "Images → PDF", self.imagesRequested)):
            b = QToolButton()
            b.setObjectName("bigAction")
            b.setIcon(icon(ic))
            b.setIconSize(QSize(34, 34))
            b.setText(text)
            b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            b.setCursor(Qt.PointingHandCursor)
            b.setMinimumSize(170, 104)
            b.clicked.connect(sig.emit)
            row.addWidget(b)
        lay.addLayout(row)

        self.recent_title = QLabel("Récents")
        self.recent_title.setObjectName("sectionTitle")
        lay.addWidget(self.recent_title)
        self.recent_box = QVBoxLayout()
        self.recent_box.setSpacing(2)
        lay.addLayout(self.recent_box)

        foot = QHBoxLayout()
        mcp = QPushButton("Connecter à Claude (MCP)")
        mcp.setIcon(icon("mcp"))
        mcp.setProperty("kind", "ghost")
        mcp.setCursor(Qt.PointingHandCursor)
        mcp.clicked.connect(self.mcpRequested.emit)
        foot.addWidget(mcp)
        foot.addStretch()
        ver = QLabel(f"version {__version__}")
        ver.setObjectName("muted")
        foot.addWidget(ver)
        lay.addLayout(foot)

        h = QHBoxLayout()
        h.addStretch(1)
        h.addWidget(card, 4)
        h.addStretch(1)
        outer.addLayout(h)
        outer.addStretch(2)

    def set_recent(self, files: list[str]):
        while self.recent_box.count():
            w = self.recent_box.takeAt(0).widget()
            if w:
                w.deleteLater()
        files = [f for f in files if os.path.exists(f)][:6]
        self.recent_title.setVisible(bool(files))
        for f in files:
            b = QPushButton(f"{Path(f).name}    —    {Path(f).parent}")
            b.setObjectName("recentItem")
            b.setIcon(icon("pages"))
            b.setCursor(Qt.PointingHandCursor)
            b.setToolTip(f)
            b.clicked.connect(lambda _=False, ff=f: self.recentRequested.emit(ff))
            self.recent_box.addWidget(b)
