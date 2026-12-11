"""Modèle du document ouvert : document PyMuPDF + annuler/rétablir + notifications."""
from __future__ import annotations

from pathlib import Path

import pymupdf as fitz
from PySide6.QtCore import QObject, Signal

from .. import core
from ..ops import OPS, run_op

STRUCTURAL = {"delete_pages", "reorder_pages", "move_page", "duplicate_page", "insert_pdf", "insert_blank_page",
              "insert_image_page", "rotate_pages"}
GLOBAL = {"flatten_annotations", "clear_annotations", "set_metadata"}
MAX_UNDO_BYTES = 600 * 1024 * 1024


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
    def open(self, path: str) -> None:
        doc = core.open_doc(path)
        is_pdf = not core.is_image(path)
        self.load(doc, str(Path(path).resolve()) if is_pdf else None, modified=not is_pdf)

    def load(self, doc: fitz.Document, path: str | None, modified: bool = False) -> None:
        if self.doc:
            self.doc.close()
        self.doc, self.path, self.modified = doc, path, modified
        self._undo.clear()
        self._redo.clear()
        self.changed.emit(None)
        self.stateChanged.emit()

    def close(self) -> None:
        if self.doc:
            self.doc.close()
        self.doc, self.path, self.modified = None, None, False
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
        core.save_doc(self.doc, target)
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

    def apply(self, fn, pages: list[int] | None = None):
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
        self.changed.emit(pages)
        self.stateChanged.emit()
        return result

    def op(self, name: str, **params):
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
        return self.apply(lambda d: run_op(d, name, params), pages)

    def undo(self, steps: int = 1) -> int:
        n = 0
        while self._undo and n < steps:
            self._redo.append(self.doc.tobytes())
            self._restore(self._undo.pop())
            n += 1
        if n:
            self.modified = True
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
            self.changed.emit(None)
            self.stateChanged.emit()
        return n
