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
def claude_desktop_configs(extra: str | None = None) -> list[Path]:
    """Tous les fichiers de config Claude Desktop connus (installations standard, Store et « Claude-Data »)."""
    appdata, local = os.environ.get("APPDATA", ""), os.environ.get("LOCALAPPDATA", "")
    pats = [
        os.path.join(appdata, "Claude", "claude_desktop_config.json"),
        os.path.join(local, "Claude-Data", "*", "claude_desktop_config.json"),
        os.path.join(local, "Claude-Data", "claude_desktop_config.json"),
        os.path.join(local, "Packages", "Claude_*", "LocalCache", "Roaming", "Claude", "claude_desktop_config.json"),
        os.path.join(local, "AnthropicClaude", "claude_desktop_config.json"),
    ]
    found: list[Path] = []
    if extra and os.path.exists(extra):
        found.append(Path(extra))
    for pat in pats:
        for f in glob.glob(pat):
            pth = Path(f)
            if pth not in found:
                found.append(pth)
    if not found:
        found.append(Path(pats[0]))
    return found


def claude_desktop_running() -> bool:
    try:
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq claude.exe", "/FO", "CSV", "/NH"],
                             capture_output=True, text=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return "claude.exe" in out.stdout.lower()
    except Exception:  # noqa: BLE001
        return False


def _read_json(path: Path) -> dict:
    raw = path.read_text(encoding="utf-8-sig").strip()
    return json.loads(raw) if raw else {}


def configure_claude_desktop(extra: str | None = None) -> list[str]:
    """Ajoute/actualise l'entrée « pdutil » dans chaque config trouvée.

    Écriture atomique, relecture et vérification ; en cas de problème la sauvegarde est restaurée.
    Renvoie un compte rendu par fichier.
    """
    cmd = paths.mcp_command()
    report = []
    for cfg in claude_desktop_configs(extra):
        try:
            cfg.parent.mkdir(parents=True, exist_ok=True)
            data = {}
            backup = None
            if cfg.exists():
                try:
                    data = _read_json(cfg)
                except json.JSONDecodeError as e:
                    report.append(f"✗ {cfg}\n   JSON invalide ({e}) : fichier laissé tel quel, corrige-le "
                                  f"(ou supprime-le) puis recommence.")
                    continue
                if not isinstance(data, dict):
                    report.append(f"✗ {cfg}\n   contenu inattendu, fichier laissé tel quel.")
                    continue
                backup = cfg.with_name(cfg.name + ".pdutil.bak")
                shutil.copy2(cfg, backup)
            servers = data.get("mcpServers")
            if not isinstance(servers, dict):
                servers = {}
                data["mcpServers"] = servers
            servers["pdutil"] = {"command": cmd[0], "args": cmd[1:]}
            tmp = cfg.with_name(cfg.name + ".pdutil.tmp")
            tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            json.loads(tmp.read_text(encoding="utf-8"))  # contrôle avant remplacement
            os.replace(tmp, cfg)
            check = _read_json(cfg)
            if check.get("mcpServers", {}).get("pdutil", {}).get("command") != cmd[0]:
                if backup:
                    shutil.copy2(backup, cfg)
                raise core.PdfError("la relecture n'a pas retrouvé l'entrée (sauvegarde restaurée)")
            report.append(f"✓ {cfg}")
        except Exception as e:  # noqa: BLE001
            report.append(f"✗ {cfg}\n   {e}")
    return report


def check_claude_desktop(extra: str | None = None) -> list[str]:
    out = []
    for cfg in claude_desktop_configs(extra):
        if not cfg.exists():
            out.append(f"– {cfg} (absent)")
            continue
        try:
            entry = _read_json(cfg).get("mcpServers", {}).get("pdutil")
            out.append(f"{'✓' if entry else '✗'} {cfg}" + ("" if entry else "  (pas d'entrée pdutil)"))
        except Exception as e:  # noqa: BLE001
            out.append(f"✗ {cfg}  (JSON invalide : {e})")
    return out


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
        row2 = QHBoxLayout()
        b4 = QPushButton("Vérifier la configuration")
        b4.clicked.connect(self._check)
        b5 = QPushButton("Choisir le fichier de config…")
        b5.clicked.connect(self._choose)
        row2.addWidget(b4)
        row2.addWidget(b5)
        row2.addStretch()
        lay.addLayout(row2)
        self.files_label = QLabel()
        self.files_label.setWordWrap(True)
        self.files_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.files_label)
        lay.addWidget(QLabel("<i>Quitte complètement Claude Desktop (icône de la zone de notification → Quitter) "
                             "avant de configurer : ouvert, il peut réécrire le fichier et effacer la modification. "
                             "Relance-le ensuite.</i>"))
        self._refresh_files()
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        bb.button(QDialogButtonBox.Close).setText("Fermer")
        lay.addWidget(bb)

    def _extra(self) -> str | None:
        return paths.Settings().get("claude_config_path")

    def _refresh_files(self):
        self.files_label.setText("Fichiers de config détectés :\n" + "\n".join(check_claude_desktop(self._extra())))

    def _choose(self):
        f, _ = QFileDialog.getOpenFileName(self, "Fichier claude_desktop_config.json", "", "JSON (*.json)")
        if f:
            paths.Settings().set("claude_config_path", f)
            self._refresh_files()

    def _check(self):
        self._refresh_files()
        QMessageBox.information(self, "PDUtil", "\n".join(check_claude_desktop(self._extra())))

    def _desktop(self):
        if claude_desktop_running():
            r = QMessageBox.question(
                self, "PDUtil", "Claude Desktop semble ouvert : il peut réécrire son fichier de configuration et "
                "effacer la modification.\n\nQuitte-le (zone de notification → Quitter) puis clique sur Oui.\n"
                "Continuer quand même ?")
            if r != QMessageBox.Yes:
                return
        report = configure_claude_desktop(self._extra())
        self._refresh_files()
        ok = all(line.startswith("✓") for line in report)
        (QMessageBox.information if ok else QMessageBox.warning)(
            self, "PDUtil", "\n".join(report) + ("\n\nRelance Claude Desktop pour charger PDUtil." if ok else ""))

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
