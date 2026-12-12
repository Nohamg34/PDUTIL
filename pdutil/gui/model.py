"""Modèle du document ouvert : document PyMuPDF + annuler/rétablir + notifications."""
from __future__ import annotations

import time
from pathlib import Path

import pymupdf as fitz
from PySide6.QtCore import QObject, Signal

from .. import core
from ..ops import OPS, run_op

STRUCTURAL = {"resize_pages", "delete_pages", "reorder_pages", "move_page", "duplicate_page", "insert_pdf", "insert_blank_page",
              "insert_image_page", "rotate_pages"}
GLOBAL = {"duplicate_annotation", "add_header_footer", "add_page_numbers", "add_watermark", "fill_form", "apply_redactions", "redact", "crop_pages", "set_bookmarks", "add_bookmark", "delete_bookmark", "ocr", "flatten_annotations", "clear_annotations", "set_metadata", "replace_text", "clear_review"}
MAX_UNDO_BYTES = 600 * 1024 * 1024

DESCR = {
    "delete_pages": "pages supprimées", "reorder_pages": "pages réorganisées", "move_page": "page déplacée",
    "replace_text": "texte remplacé", "clear_review": "marques de correction retirées",
    "resize_annotation": "annotation redimensionnée", "set_line_points": "ligne modifiée",
    "set_annotation_style": "style d'annotation modifié", "duplicate_annotation": "annotation dupliquée",
    "duplicate_page": "page dupliquée", "insert_pdf": "PDF inséré", "insert_blank_page": "page blanche insérée",
    "insert_image_page": "image ajoutée comme page", "rotate_pages": "pages pivotées",
    "insert_image": "image posée", "add_text": "texte ajouté", "add_arrow": "flèche ajoutée",
    "add_line": "trait ajouté", "add_rectangle": "rectangle ajouté", "add_ellipse": "ellipse ajoutée",
    "add_freehand": "dessin ajouté", "add_highlight": "surlignage ajouté", "add_note": "note ajoutée",
    "add_permanent_text": "texte écrit dans la page", "delete_annotation": "annotation supprimée",
    "move_annotation": "annotation déplacée", "set_annotation_text": "texte d'annotation modifié",
    "clear_annotations": "annotations effacées", "flatten_annotations": "annotations aplaties",
    "set_metadata": "métadonnées modifiées", "add_review": "correction ajoutée",
    "set_review_status": "statut de correction modifié", "apply_review": "corrections appliquées",
}


class DocModel(QObject):
    changed = Signal(object)  # None = structure modifiée (tout recharger), sinon liste d'index de pages
    stateChanged = Signal()   # chemin / modifié / annuler disponibles

    def __init__(self):
        super().__init__()
        self.doc: fitz.Document | None = None
        self.path: str | None = None
        self.modified = False
        self._undo: list[bytes] = []
        self._redo: list[bytes] = []
        self.revision = 0
        self.history: list[dict] = []
        self.source = "user"  # "claude" pendant une action reçue par le pont MCP

    def _log(self, change: str, pages: list[int] | None = None) -> None:
        self.revision += 1
        self.history.append({"revision": self.revision, "source": self.source, "change": change,
                             "pages": [p + 1 for p in pages] if pages else None,
                             "time": time.strftime("%H:%M:%S")})
        del self.history[:-300]

    def changes_since(self, rev: int) -> list[dict]:
        return [h for h in self.history if h["revision"] > rev]

    # ------------------------------------------------------------------ état
    @property
    def is_open(self) -> bool:
        return self.doc is not None

    @property
    def page_count(self) -> int:
        return self.doc.page_count if self.doc else 0

    @property
    def title(self) -> str:
        return Path(self.path).name if self.path else "Sans titre.pdf"

    def can_undo(self) -> bool:
        return bool(self._undo)

    def can_redo(self) -> bool:
        return bool(self._redo)

    # ------------------------------------------------------------------ fichiers
    def open(self, path: str, password: str | None = None) -> None:
        doc = core.open_doc(path, password)
        is_pdf = not core.is_image(path)
        self.load(doc, str(Path(path).resolve()) if is_pdf else None, modified=not is_pdf,
                  password=password if doc.is_encrypted or doc.needs_pass or password else None)

    def load(self, doc: fitz.Document, path: str | None, modified: bool = False, password: str | None = None) -> None:
        self.password = password
        if self.doc:
            self.doc.close()
        self.doc, self.path, self.modified = doc, path, modified
        self._undo.clear()
        self._redo.clear()
        self._log(f"document ouvert : {self.title}")
        self.changed.emit(None)
        self.stateChanged.emit()

    def close(self) -> None:
        if self.doc:
            self.doc.close()
        self.doc, self.path, self.modified = None, None, False
        self.password = None
        self._undo.clear()
        self._redo.clear()
        self.changed.emit(None)
        self.stateChanged.emit()

    def save(self, path: str | None = None) -> str:
        if not self.doc:
            raise core.PdfError("Aucun document ouvert.")
        target = path or self.path
        if not target:
            raise core.PdfError("Indique un chemin d'enregistrement.")
        # un PDF ouvert avec mot de passe reste protégé par ce mot de passe
        core.save_doc(self.doc, target, password=getattr(self, "password", None))
        self.path = str(Path(target).resolve())
        self.modified = False
        self.stateChanged.emit()
        return self.path

    # ------------------------------------------------------------------ modifications
    def _snapshot(self) -> None:
        self._undo.append(self.doc.tobytes())
        while len(self._undo) > 1 and sum(len(b) for b in self._undo) > MAX_UNDO_BYTES:
            self._undo.pop(0)
        if len(self._undo) > 50:
            self._undo.pop(0)
        self._redo.clear()

    def _restore(self, data: bytes) -> None:
        self.doc.close()
        self.doc = fitz.open(stream=data, filetype="pdf")
        if self.doc.needs_pass and getattr(self, "password", None):
            self.doc.authenticate(self.password)

    def apply(self, fn, pages: list[int] | None = None, desc: str = "modification"):
        """Exécute fn(doc) avec possibilité d'annuler. pages=None -> structure modifiée."""
        if not self.doc:
            raise core.PdfError("Aucun document ouvert.")
        self._snapshot()
        try:
            result = fn(self.doc)
        except Exception:
            self._restore(self._undo.pop())
            self.changed.emit(None)
            raise
        self.modified = True
        self._log(desc, pages)
        self.changed.emit(pages)
        self.stateChanged.emit()
        return result

    def op(self, name: str, /, **params):
        """Lance une opération de pdutil.ops (pages 1-based) sur le document."""
        if not self.doc:
            raise core.PdfError("Aucun document ouvert dans PDUtil.")
        if name not in OPS:
            raise core.PdfError(f"Opération inconnue : {name}")
        if not OPS[name].modifies:
            return run_op(self.doc, name, params)
        pages = None
        if name not in STRUCTURAL and name not in GLOBAL and params.get("page") is not None:
            try:
                pages = [core.parse_pages(params["page"], self.doc.page_count)[0]]
            except core.PdfError:
                pages = None
        desc = DESCR.get(name, name)
        if params.get("page") is not None and pages:
            desc += f" (page {pages[0] + 1})"
        if name == "add_review" and params.get("kind"):
            desc = f"correction « {params['kind']} » ajoutée" + (f" (page {pages[0] + 1})" if pages else "")
        return self.apply(lambda d: run_op(d, name, params), pages, desc)

    def undo(self, steps: int = 1) -> int:
        n = 0
        while self._undo and n < steps:
            self._redo.append(self.doc.tobytes())
            self._restore(self._undo.pop())
            n += 1
        if n:
            self.modified = True
            self._log(f"annulation ({n})")
            self.changed.emit(None)
            self.stateChanged.emit()
        return n

    def redo(self, steps: int = 1) -> int:
        n = 0
        while self._redo and n < steps:
            self._undo.append(self.doc.tobytes())
            self._restore(self._redo.pop())
            n += 1
        if n:
            self.modified = True
            self._log(f"rétablissement ({n})")
            self.changed.emit(None)
            self.stateChanged.emit()
        return n
