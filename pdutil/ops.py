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
                 behind: bool = False, movable: bool = False):
    p = _page(doc, page)
    r = core.insert_image(doc, p, image, _rect(doc, p, rect, relative), keep_proportion, behind, movable)
    if isinstance(r, tuple):
        return {"page": p + 1, "rect": r[0], "id": r[1]}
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
                       bold: bool = False, italic: bool = False, align="left", width=None, relative: bool = False):
    p = _page(doc, page)
    x, y = _scale(doc, p, relative, x, y)
    if relative and width is not None:
        width = float(width) * doc[p].rect.width
    res = core.add_stamp_text(doc, p, x, y, text, float(fontsize), color, font, bold=bool(bold),
                              italic=bool(italic), align=align, width=float(width) if width else None)
    return {"page": p + 1, **res}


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
def resize_annotation(doc, page, id: int, rect, relative: bool = False):  # noqa: A002
    p = _page(doc, page)
    return {"page": p + 1, "id": core.resize_annotation(doc, p, int(id), _rect(doc, p, rect, relative))}


@op()
def set_line_points(doc, page, id: int, x1, y1, x2, y2, relative: bool = False):  # noqa: A002
    p = _page(doc, page)
    c = _scale(doc, p, relative, x1, y1, x2, y2)
    return {"page": p + 1, "id": core.set_line_points(doc, p, int(id), *c)}


@op()
def set_annotation_style(doc, page, id: int, color=core._UNSET, fill=core._UNSET, width=None,  # noqa: A002
                         opacity=None):
    p = _page(doc, page)
    return {"page": p + 1, "id": core.set_annotation_style(doc, p, int(id), color, fill, width, opacity)}


@op()
def duplicate_annotation(doc, page, id: int, to_page=None, dx=None, dy=None):  # noqa: A002
    p = _page(doc, page)
    tp = _page(doc, to_page) if to_page is not None else None
    return {"page": (tp if tp is not None else p) + 1,
            "id": core.duplicate_annotation(doc, p, int(id), tp, None if dx is None else float(dx),
                                            None if dy is None else float(dy))}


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
def apply_review(doc, page=None, id=None, pages=None, reflow="auto"):  # noqa: A002
    """Applique une marque (page + id) ou toutes les suppressions / remplacements / insertions à faire."""
    if id is not None:
        p = _page(doc, page)
        return {"results": [{"page": p + 1, "id": int(id), **core.apply_review_mark(doc, p, int(id), reflow)}]}
    sel = parse_pages(pages if pages is not None else page, doc.page_count, allow_duplicates=False)
    results = []
    for p in sel:
        # du bas vers le haut : une recomposition ne déplace pas les marques encore à appliquer
        marks = [m for m in core.review_marks(doc, [p], "open") if m["kind"] in ("delete", "replace", "insert")]
        # de la fin vers le début du texte : une recomposition ne déplace que ce qui suit
        order = core.review_order(doc, p)
        marks.sort(key=lambda m: -order.get(m["id"], -1))
        for m in marks:
            try:
                results.append({"page": p + 1, "id": m["id"], **core.apply_review_mark(doc, p, m["id"], reflow)})
            except core.PdfError as e:
                results.append({"page": p + 1, "id": m["id"], "applied": False, "error": str(e)})
    return {"results": results}


@op()
def replace_text(doc, find: str, replace: str, pages=None, occurrence=None, reflow="auto"):
    sel = parse_pages(pages, doc.page_count, allow_duplicates=False)
    res = core.replace_text(doc, sel, find, replace, int(occurrence) if occurrence else None, reflow)
    if not res:
        raise core.PdfError(f"Texte « {find} » introuvable.")
    return {"replaced": len(res), "results": res}


@op()
def clear_review(doc, pages=None, status="done"):
    sel = parse_pages(pages, doc.page_count, allow_duplicates=False)
    return {"removed": core.clear_review(doc, sel, status)}


# =========================================================================== 2.0 : fonctions avancées
from . import advanced  # noqa: E402


def _pages(doc, pages):
    return parse_pages(pages, doc.page_count, allow_duplicates=False)


@op(modifies=False)
def protect(doc, output: str, password: str, owner_password=None, allow_print: bool = True,
            allow_copy: bool = True, allow_edit: bool = False):
    return advanced.protect(doc, output, password, owner_password, bool(allow_print), bool(allow_copy),
                            bool(allow_edit))


@op(modifies=False)
def compress(doc, output: str, image_dpi: int = 150, image_quality: int = 75, grayscale: bool = False,
             remove_metadata: bool = False):
    return advanced.compress(doc, output, int(image_dpi), int(image_quality), bool(grayscale),
                             bool(remove_metadata))


@op()
def add_header_footer(doc, text: str, position: str = "bottom-center", pages=None, fontsize: float = 9,
                      color="#444444", margin: float = 24, font: str = "helv", bold: bool = False,
                      italic: bool = False, start_number: int = 1, skip_first: bool = False, filename=None):
    n = advanced.add_page_text(doc, _pages(doc, pages), text, position, float(fontsize), color, float(margin),
                               font, bool(bold), bool(italic), int(start_number), filename, bool(skip_first))
    return {"pages": n}


@op()
def add_page_numbers(doc, pages=None, format: str = "{n} / {total}", position: str = "bottom-center",  # noqa: A002
                     fontsize: float = 9, color="#444444", margin: float = 24, start_number: int = 1,
                     skip_first: bool = False, font: str = "helv", bold: bool = False):
    n = advanced.add_page_text(doc, _pages(doc, pages), format, position, float(fontsize), color, float(margin),
                               font, bool(bold), False, int(start_number), None, bool(skip_first))
    return {"pages": n}


@op()
def add_watermark(doc, text=None, image=None, pages=None, fontsize=None, color="#9e9e9e", opacity: float = 0.25,
                  angle: float = 45, behind: bool = False, scale: float = 0.6):
    n = advanced.add_watermark(doc, _pages(doc, pages), text, image, float(fontsize) if fontsize else None, color,
                               float(opacity), float(angle), True, float(scale), bool(behind))
    return {"pages": n}


@op(modifies=False)
def get_form_fields(doc, pages=None):
    return advanced.form_fields(doc, _pages(doc, pages))


@op()
def fill_form(doc, values: dict, flatten: bool = False):
    return advanced.fill_form(doc, dict(values), bool(flatten))


@op()
def add_signature(doc, page, x=None, y=None, width: float = 180, height: float = 70, rect=None, image=None,
                  name=None, date: bool = True, date_text=None, label=None, color="#1a237e",
                  remove_background: bool = True, relative: bool = False):
    p = _page(doc, page)
    if rect is not None:
        r = _rect(doc, p, rect, relative)
    else:
        if x is None or y is None:
            raise PdfError("Indique x, y (coin haut-gauche) ou rect.")
        x, y = _scale(doc, p, relative, x, y)
        if relative:
            width = float(width) * doc[p].rect.width
            height = float(height) * doc[p].rect.height
        r = [x, y, x + float(width), y + float(height)]
    return advanced.add_signature(doc, p, r, image, name, bool(date), date_text, color, label,
                                  bool(remove_background))


@op()
def mark_redaction(doc, page, rect=None, text=None, relative: bool = False):
    p = _page(doc, page)
    return {"marked": advanced.mark_redaction(doc, p, _rect(doc, p, rect, relative), text)}


@op()
def apply_redactions(doc, pages=None, images: bool = True, graphics: bool = True, scrub_metadata: bool = False):
    return advanced.apply_redactions(doc, _pages(doc, pages), bool(images), bool(graphics), bool(scrub_metadata))


@op()
def redact(doc, text=None, pages=None, rects=None, images: bool = True, graphics: bool = True,
           scrub_metadata: bool = False):
    rr = []
    for r in rects or []:
        rr.append({"page": _page(doc, r.get("page", 1)), "rect": r["rect"]})
    return advanced.redact(doc, _pages(doc, pages), text, rr, images=bool(images), graphics=bool(graphics),
                           scrub_metadata=bool(scrub_metadata))


@op()
def crop_pages(doc, pages=None, rect=None, margins=None, relative: bool = False):
    sel = _pages(doc, pages)
    if rect is not None and relative:
        rect = _scale(doc, sel[0], True, *rect)
    return {"pages": advanced.crop_pages(doc, sel, rect, margins)}


@op()
def resize_pages(doc, pages=None, size="a4", orientation: str = "auto"):
    return {"pages": advanced.resize_pages(doc, _pages(doc, pages), size, orientation)}


@op(modifies=False)
def get_bookmarks(doc):
    return advanced.get_toc(doc)


@op()
def set_bookmarks(doc, entries: list):
    return {"count": advanced.set_toc(doc, entries)}


@op()
def add_bookmark(doc, title: str, page, level: int = 1):
    return {"count": advanced.add_bookmark(doc, title, _page(doc, page) + 1, int(level))}


@op()
def delete_bookmark(doc, index: int):
    return {"count": advanced.delete_bookmark(doc, int(index))}


@op(modifies=False)
def list_links(doc, pages=None):
    return advanced.list_links(doc, _pages(doc, pages))


@op()
def add_link(doc, page, rect, url=None, to_page=None, border: bool = False, relative: bool = False):
    p = _page(doc, page)
    tp = _page(doc, to_page) if to_page is not None else None
    return {"page": p + 1, "index": advanced.add_link(doc, p, _rect(doc, p, rect, relative), url, tp, bool(border))}


@op()
def delete_link(doc, page, index: int):
    advanced.delete_link(doc, _page(doc, page), int(index))
    return {"ok": True}


@op()
def ocr(doc, pages=None, language: str = "fr-FR", dpi: int = 300, force: bool = False):
    return advanced.ocr_pages(doc, _pages(doc, pages), language, int(dpi), bool(force))
