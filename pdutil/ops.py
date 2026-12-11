"""Opérations publiques (pages 1-based) partagées par le serveur MCP et l'application.

Chaque opération reçoit un document PyMuPDF ouvert et des paramètres JSON simples.
Elle est exécutée soit sur un fichier (mode fichier du MCP), soit sur le document
affiché dans l'application (via le pont local).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from . import core
from .core import PdfError, parse_pages


@dataclass
class Op:
    fn: Callable[..., Any]
    modifies: bool


OPS: dict[str, Op] = {}


def op(modifies: bool = True):
    def deco(fn):
        OPS[fn.__name__] = Op(fn, modifies)
        return fn
    return deco


def run_op(doc, name: str, params: dict | None = None) -> Any:
    if name not in OPS:
        raise PdfError(f"Opération inconnue : {name}")
    params = {k: v for k, v in (params or {}).items() if v is not None}
    try:
        return OPS[name].fn(doc, **params)
    except TypeError as e:
        raise PdfError(f"Paramètres invalides pour {name} : {e}") from e


# --------------------------------------------------------------------------- utilitaires
def _page(doc, page) -> int:
    return parse_pages(page if page is not None else 1, doc.page_count)[0]


def _scale(doc, p: int, relative: bool, *xy: float) -> list[float]:
    """Convertit des coordonnées relatives (0..1) en points si relative=True."""
    if not relative:
        return [float(v) for v in xy]
    r = doc[p].rect
    return [float(v) * (r.width if i % 2 == 0 else r.height) for i, v in enumerate(xy)]


def _rect(doc, p: int, rect, relative: bool) -> list[float] | None:
    if rect is None:
        return None
    if len(rect) != 4:
        raise PdfError("Un rectangle s'écrit [x0, y0, x1, y1].")
    return _scale(doc, p, relative, *rect)


# --------------------------------------------------------------------------- lecture
@op(modifies=False)
def info(doc):
    return core.info(doc)


@op(modifies=False)
def get_text(doc, pages=None):
    return core.get_text(doc, parse_pages(pages, doc.page_count, allow_duplicates=False))


@op(modifies=False)
def search_text(doc, query: str, pages=None):
    sel = parse_pages(pages, doc.page_count, allow_duplicates=False)
    return core.search_text(doc, query, sel)


@op(modifies=False)
def list_annotations(doc, pages=None):
    return core.list_annotations(doc, parse_pages(pages, doc.page_count, allow_duplicates=False))


@op(modifies=False)
def extract_pages(doc, pages, output: str):
    sel = parse_pages(pages, doc.page_count)
    new = core.extract_pages(doc, sel)
    try:
        path = core.save_doc(new, output)
    finally:
        new.close()
    return {"output": str(path), "page_count": len(sel)}


@op(modifies=False)
def split(doc, output_dir: str, every: int = 1, basename: str = "page"):
    return {"files": core.split(doc, output_dir, every=int(every), basename=basename)}


# --------------------------------------------------------------------------- pages
@op()
def delete_pages(doc, pages):
    sel = parse_pages(pages, doc.page_count, allow_duplicates=False)
    core.delete_pages(doc, sel)
    return {"deleted": [p + 1 for p in sel], "page_count": doc.page_count}


@op()
def reorder_pages(doc, order):
    """order : nouvel ordre complet, ex. "3,1,2" ou [3,1,2]. Les pages absentes sont retirées."""
    sel = parse_pages(order, doc.page_count)
    core.select_pages(doc, sel)
    return {"page_count": doc.page_count}


@op()
def move_page(doc, page, to: int):
    src = _page(doc, page)
    dst = int(to) - 1
    if not 0 <= dst < doc.page_count:
        raise PdfError(f"Position {to} invalide.")
    core.move_page(doc, src, dst)
    return {"page_count": doc.page_count}


@op()
def rotate_pages(doc, pages=None, angle: int = 90):
    core.rotate_pages(doc, parse_pages(pages, doc.page_count, allow_duplicates=False), int(angle))
    return {"ok": True}


@op()
def duplicate_page(doc, page):
    core.duplicate_page(doc, _page(doc, page))
    return {"page_count": doc.page_count}


def _at(doc, at) -> int | None:
    if at is None:
        return None
    a = int(at) - 1
    if not 0 <= a <= doc.page_count:
        raise PdfError(f"Position {at} invalide (1 à {doc.page_count + 1}).")
    return None if a == doc.page_count else a


@op()
def insert_pdf(doc, source: str, pages=None, at=None):
    """Insère un PDF ou une image. at = position (1-based) de la 1re page insérée ; absent = à la fin."""
    sel = None
    if pages is not None:
        src = core.open_doc(source)
        sel = parse_pages(pages, src.page_count)
        src.close()
    n = core.insert_pdf(doc, source, sel, _at(doc, at))
    return {"inserted": n, "page_count": doc.page_count}


@op()
def insert_blank_page(doc, at=None, size="same"):
    core.blank_page(doc, _at(doc, at), size)
    return {"page_count": doc.page_count}


@op()
def insert_image_page(doc, image: str, at=None, page_size="a4", margin: float = 0):
    idx = core.insert_image_page(doc, image, _at(doc, at), page_size, margin)
    return {"page": idx + 1, "page_count": doc.page_count}


@op()
def insert_image(doc, page, image: str, rect=None, relative: bool = False, keep_proportion: bool = True,
                 behind: bool = False):
    p = _page(doc, page)
    r = core.insert_image(doc, p, image, _rect(doc, p, rect, relative), keep_proportion, behind)
    return {"page": p + 1, "rect": r}


@op()
def set_metadata(doc, title=None, author=None, subject=None, keywords=None):
    core.set_metadata(doc, title=title, author=author, subject=subject, keywords=keywords)
    return {"ok": True}


# --------------------------------------------------------------------------- annotations
@op()
def add_text(doc, page, x, y, text: str, fontsize: float = 12, color="black", fill=None, border=None,
             border_width: float = 0, width=None, height=None, align="left", font="helv", opacity=None,
             relative: bool = False):
    p = _page(doc, page)
    x, y = _scale(doc, p, relative, x, y)
    if relative and width is not None:
        width = float(width) * doc[p].rect.width
    if relative and height is not None:
        height = float(height) * doc[p].rect.height
    xref = core.add_text(doc, p, x, y, text, float(fontsize), color, fill, border, float(border_width),
                         width, height, align, font, opacity)
    return {"page": p + 1, "id": xref}


@op()
def add_arrow(doc, page, x1, y1, x2, y2, color="red", width: float = 2, head="end", opacity=None,
              relative: bool = False):
    p = _page(doc, page)
    c = _scale(doc, p, relative, x1, y1, x2, y2)
    return {"page": p + 1, "id": core.add_arrow(doc, p, *c, color, float(width), head, opacity)}


@op()
def add_line(doc, page, x1, y1, x2, y2, color="red", width: float = 2, start="none", end="none",
             opacity=None, relative: bool = False):
    p = _page(doc, page)
    c = _scale(doc, p, relative, x1, y1, x2, y2)
    return {"page": p + 1, "id": core.add_line(doc, p, *c, color, float(width), start, end, opacity)}


@op()
def add_rectangle(doc, page, rect, color="red", fill=None, width: float = 2, opacity=None,
                  relative: bool = False):
    p = _page(doc, page)
    return {"page": p + 1, "id": core.add_shape(doc, p, "rect", _rect(doc, p, rect, relative), color, fill,
                                                float(width), opacity)}


@op()
def add_ellipse(doc, page, rect, color="red", fill=None, width: float = 2, opacity=None,
                relative: bool = False):
    p = _page(doc, page)
    return {"page": p + 1, "id": core.add_shape(doc, p, "ellipse", _rect(doc, p, rect, relative), color,
                                                fill, float(width), opacity)}


@op()
def add_freehand(doc, page, strokes, color="red", width: float = 2, opacity=None, relative: bool = False):
    p = _page(doc, page)
    if strokes and strokes[0] and not isinstance(strokes[0][0], (list, tuple)):
        strokes = [strokes]  # un seul trait passé directement
    conv = [[_scale(doc, p, relative, pt[0], pt[1]) for pt in s] for s in strokes]
    return {"page": p + 1, "id": core.add_ink(doc, p, conv, color, float(width), opacity)}


@op()
def add_highlight(doc, page, rect=None, text=None, kind="highlight", color=None, opacity=None,
                  relative: bool = False):
    p = _page(doc, page)
    ids = core.add_markup(doc, p, kind, _rect(doc, p, rect, relative), text, color, opacity)
    return {"page": p + 1, "ids": ids}


@op()
def add_note(doc, page, x, y, text: str, icon="Comment", color="yellow", relative: bool = False):
    p = _page(doc, page)
    x, y = _scale(doc, p, relative, x, y)
    return {"page": p + 1, "id": core.add_note(doc, p, x, y, text, icon, color)}


@op()
def add_permanent_text(doc, page, x, y, text: str, fontsize: float = 12, color="black", font="helv",
                       relative: bool = False):
    p = _page(doc, page)
    x, y = _scale(doc, p, relative, x, y)
    core.add_stamp_text(doc, p, x, y, text, float(fontsize), color, font)
    return {"page": p + 1}


@op()
def delete_annotation(doc, page, id: int):  # noqa: A002
    p = _page(doc, page)
    core.delete_annotation(doc, p, int(id))
    return {"ok": True}


@op()
def move_annotation(doc, page, id: int, dx: float, dy: float):  # noqa: A002
    p = _page(doc, page)
    new_id = core.move_annotation(doc, p, int(id), float(dx), float(dy))
    return {"page": p + 1, "id": new_id}


@op()
def set_annotation_text(doc, page, id: int, text: str):  # noqa: A002
    p = _page(doc, page)
    core.set_annotation_text(doc, p, int(id), text)
    return {"ok": True}


@op()
def clear_annotations(doc, pages=None):
    n = core.clear_annotations(doc, parse_pages(pages, doc.page_count, allow_duplicates=False))
    return {"deleted": n}


@op()
def flatten_annotations(doc):
    core.flatten(doc)
    return {"ok": True}


# --------------------------------------------------------------------------- export image
@op(modifies=False)
def export_page_image(doc, output: str, pages=None, dpi: float = 150):
    sel = parse_pages(pages if pages is not None else 1, doc.page_count, allow_duplicates=False)
    from pathlib import Path
    out = Path(output)
    files = []
    for p in sel:
        target = out if len(sel) == 1 else out.with_name(f"{out.stem}_p{p + 1}{out.suffix}")
        files.append(core.export_page_image(doc, p, target, float(dpi)))
    return {"files": files}


# --------------------------------------------------------------------------- mode correction
@op(modifies=False)
def get_review(doc, pages=None, status="open"):
    sel = parse_pages(pages, doc.page_count, allow_duplicates=False)
    return core.review_marks(doc, sel, status)


@op()
def add_review(doc, page, kind: str, text=None, occurrence: int = 1, rect=None, x=None, y=None, after_text=None,
               replacement=None, comment=None, author: str = "Claude", relative: bool = False):
    p = _page(doc, page)
    point = _scale(doc, p, relative, x, y) if x is not None and y is not None else None
    xref = core.add_review_mark(doc, p, kind, rect=_rect(doc, p, rect, relative), text=text,
                                occurrence=int(occurrence), point=point, replacement=replacement,
                                comment=comment, after_text=after_text, author=author)
    return {"page": p + 1, "id": xref}


@op()
def set_review_status(doc, page, id: int, status: str = "done"):  # noqa: A002
    core.set_review_status(doc, _page(doc, page), int(id), status)
    return {"ok": True}


@op()
def apply_review(doc, page=None, id=None, pages=None):  # noqa: A002
    """Applique une marque (page + id) ou toutes les suppressions/remplacements à faire."""
    if id is not None:
        p = _page(doc, page)
        return {"results": [{"page": p + 1, "id": int(id), **core.apply_review_mark(doc, p, int(id))}]}
    sel = parse_pages(pages if pages is not None else page, doc.page_count, allow_duplicates=False)
    results = []
    for m in core.review_marks(doc, sel, "open"):
        if m["kind"] in ("delete", "replace"):
            results.append({"page": m["page"], "id": m["id"],
                            **core.apply_review_mark(doc, m["page"] - 1, m["id"])})
    return {"results": results}
