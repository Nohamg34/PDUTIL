"""Fenêtres de dialogue : fusion, connexion MCP, à propos."""
from __future__ import annotations

import glob
import json
import os
import shutil
import subprocess
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout,
                               QHeaderView, QLabel, QMessageBox, QPlainTextEdit, QPushButton, QTableWidget,
                               QTableWidgetItem, QVBoxLayout)

from .. import __version__, core, paths

PDF_FILTER = "PDF et images (*.pdf *.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff *.webp);;PDF (*.pdf)"


# =========================================================================== fusion
class MergeDialog(QDialog):
    """Choix et ordre des fichiers à fusionner, avec sélection de pages par fichier."""

    def __init__(self, parent=None, initial: list[str] | None = None):
        super().__init__(parent)
        self.setWindowTitle("Fusionner des PDF")
        self.resize(720, 440)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Ajoute les fichiers (PDF ou images), ordonne-les, et indique si besoin les pages "
                             "à garder (ex. 1-3,5 ; vide = toutes)."))
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Fichier", "Pages", "Nb pages"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setAcceptDrops(True)
        lay.addWidget(self.table)
        btns = QHBoxLayout()
        for label, fn in (("Ajouter…", self.add), ("Retirer", self.remove), ("Monter", lambda: self.move(-1)),
                          ("Descendre", lambda: self.move(1))):
            b = QPushButton(label)
            b.clicked.connect(fn)
            btns.addWidget(b)
        btns.addStretch()
        lay.addLayout(btns)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Fusionner…")
        bb.button(QDialogButtonBox.Cancel).setText("Annuler")
        bb.accepted.connect(self._accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.output: str | None = None
        self.setAcceptDrops(True)
        for p in initial or []:
            self._append(p)

    def dragEnterEvent(self, e):  # noqa: N802
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):  # noqa: N802
        for u in e.mimeData().urls():
            if u.isLocalFile():
                self._append(u.toLocalFile())

    def _append(self, path: str):
        try:
            doc = core.open_doc(path)
            n = doc.page_count
            doc.close()
        except core.PdfError as e:
            QMessageBox.warning(self, "PDUtil", str(e))
            return
        r = self.table.rowCount()
        self.table.insertRow(r)
        it = QTableWidgetItem(path)
        it.setFlags(it.flags() & ~Qt.ItemIsEditable)
        self.table.setItem(r, 0, it)
        self.table.setItem(r, 1, QTableWidgetItem(""))
        nit = QTableWidgetItem(str(n))
        nit.setFlags(nit.flags() & ~Qt.ItemIsEditable)
        self.table.setItem(r, 2, nit)

    def add(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Ajouter des fichiers", "", PDF_FILTER)
        for f in files:
            self._append(f)

    def remove(self):
        for r in sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True):
            self.table.removeRow(r)

    def move(self, d: int):
        r = self.table.currentRow()
        t = r + d
        if r < 0 or not 0 <= t < self.table.rowCount():
            return
        for c in range(3):
            a, b = self.table.takeItem(r, c), self.table.takeItem(t, c)
            self.table.setItem(r, c, b)
            self.table.setItem(t, c, a)
        self.table.selectRow(t)

    def inputs(self) -> list[dict]:
        out = []
        for r in range(self.table.rowCount()):
            pages = (self.table.item(r, 1).text() or "").strip()
            out.append({"path": self.table.item(r, 0).text(), "pages": pages or None})
        return out

    def _accept(self):
        if self.table.rowCount() < 1:
            QMessageBox.information(self, "PDUtil", "Ajoute au moins un fichier.")
            return
        first = Path(self.table.item(0, 0).text())
        out, _ = QFileDialog.getSaveFileName(self, "Enregistrer le PDF fusionné",
                                             str(first.with_name(first.stem + "_fusion.pdf")), "PDF (*.pdf)")
        if not out:
            return
        self.output = out
        self.accept()


# =========================================================================== MCP
def claude_desktop_configs() -> list[Path]:
    cands = [Path(os.environ.get("APPDATA", "")) / "Claude" / "claude_desktop_config.json"]
    local = os.environ.get("LOCALAPPDATA", "")
    for d in glob.glob(os.path.join(local, "Packages", "Claude_*", "LocalCache", "Roaming", "Claude")):
        cands.append(Path(d) / "claude_desktop_config.json")
    found = [c for c in cands if c.parent.exists()]
    return found or [cands[0]]


def configure_claude_desktop() -> list[str]:
    cmd = paths.mcp_command()
    done = []
    for cfg in claude_desktop_configs():
        cfg.parent.mkdir(parents=True, exist_ok=True)
        data = {}
        if cfg.exists():
            try:
                data = json.loads(cfg.read_text(encoding="utf-8") or "{}")
            except json.JSONDecodeError as e:
                raise core.PdfError(f"{cfg} n'est pas un JSON valide : {e}") from e
            shutil.copy2(cfg, cfg.with_suffix(".json.bak"))
        data.setdefault("mcpServers", {})["pdutil"] = {"command": cmd[0], "args": cmd[1:]}
        cfg.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        done.append(str(cfg))
    return done


def configure_claude_code() -> str:
    exe = shutil.which("claude")
    if not exe:
        raise core.PdfError("La commande « claude » (Claude Code) est introuvable dans le PATH.")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    subprocess.run([exe, "mcp", "remove", "--scope", "user", "pdutil"], capture_output=True, text=True,
                   creationflags=flags)
    r = subprocess.run([exe, "mcp", "add", "--scope", "user", "pdutil", "--", *paths.mcp_command()],
                       capture_output=True, text=True, creationflags=flags)
    if r.returncode != 0:
        raise core.PdfError((r.stderr or r.stdout or "échec").strip())
    return (r.stdout or "").strip()


class McpDialog(QDialog):
    def __init__(self, parent=None, bridge_port: int | None = None):
        super().__init__(parent)
        self.setWindowTitle("Connecter PDUtil à Claude (MCP)")
        self.resize(640, 420)
        lay = QVBoxLayout(self)
        cmd = paths.mcp_command()
        cmd_str = " ".join(f'"{c}"' if " " in c else c for c in cmd)
        lay.addWidget(QLabel(
            "<b>PDUtil intègre un serveur MCP</b> : Claude peut fusionner, découper, annoter… des fichiers PDF, "
            "et piloter en direct le document ouvert dans cette fenêtre.<br><br>"
            f"État du pont avec l'application : <b>{'actif' if bridge_port else 'inactif'}</b>"
            + (f" (port local {bridge_port})" if bridge_port else "")))
        lay.addWidget(QLabel("Commande du serveur MCP (transport stdio) :"))
        box = QPlainTextEdit(cmd_str)
        box.setReadOnly(True)
        box.setMaximumHeight(60)
        lay.addWidget(box)
        lay.addWidget(QLabel("Pour Claude Code, en ligne de commande :"))
        cc = QPlainTextEdit(f"claude mcp add --scope user pdutil -- {cmd_str}")
        cc.setReadOnly(True)
        cc.setMaximumHeight(60)
        lay.addWidget(cc)
        row = QHBoxLayout()
        b1 = QPushButton("Configurer Claude Desktop")
        b1.clicked.connect(self._desktop)
        b2 = QPushButton("Configurer Claude Code")
        b2.clicked.connect(self._code)
        b3 = QPushButton("Copier la commande")
        b3.clicked.connect(lambda: QGuiApplication.clipboard().setText(cmd_str))
        for b in (b1, b2, b3):
            row.addWidget(b)
        lay.addLayout(row)
        lay.addWidget(QLabel("<i>Après configuration, redémarre Claude Desktop pour charger le serveur.</i>"))
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        bb.button(QDialogButtonBox.Close).setText("Fermer")
        lay.addWidget(bb)

    def _desktop(self):
        try:
            files = configure_claude_desktop()
            QMessageBox.information(self, "PDUtil", "Claude Desktop configuré :\n" + "\n".join(files)
                                    + "\n\nRedémarre Claude Desktop (quitter depuis la zone de notification).")
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "PDUtil", str(e))

    def _code(self):
        try:
            out = configure_claude_code()
            QMessageBox.information(self, "PDUtil", "Claude Code configuré (portée utilisateur).\n" + out)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "PDUtil", str(e))


def about_text() -> str:
    return (f"<h3>PDUtil {__version__}</h3>"
            "<p>Boîte à outils PDF : fusion, réorganisation, suppression et extraction de pages, annotations "
            "(texte, flèches, formes, dessin, surlignage, notes), images, serveur MCP intégré pour Claude.</p>"
            "<p>Moteur PDF : PyMuPDF (AGPL). Interface : Qt / PySide6.</p>")
