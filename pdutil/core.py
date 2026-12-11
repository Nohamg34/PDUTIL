"""Moteur PDF de PDUtil (bas niveau, basé sur PyMuPDF).

Conventions :
- Les numéros de page sont 0-based dans ce module.
- Les coordonnées sont en points PDF (1/72 de pouce), origine en haut à gauche,
  exprimées dans l'espace *visible* de la page (rotation de page déjà appliquée),
  c'est-à-dire exactement ce que montre un rendu de la page.
"""
from __future__ import annotations

import math
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Iterable, Sequence

import pymupdf as fitz

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".tif", ".tiff", ".webp", ".pnm", ".jxr"}

PAGE_SIZES = {
    "a4": (595.28, 841.89),
    "a3": (841.89, 1190.55),
    "a5": (419.53, 595.28),
    "letter": (612.0, 792.0),
    "legal": (612.0, 1008.0),
}


class PdfError(Exception):
    """Erreur lisible par l'utilisateur."""


# --------------------------------------------------------------------------- couleurs
NAMED_COLORS = {
    "red": "#e53935", "rouge": "#e53935",
    "blue": "#1e88e5", "bleu": "#1e88e5",
    "green": "#43a047", "vert": "#43a047",
    "black": "#000000", "noir": "#000000",
    "white": "#ffffff", "blanc": "#ffffff",
    "yellow": "#ffeb3b", "jaune": "#ffeb3b",
    "orange": "#fb8c00",
    "purple": "#8e24aa", "violet": "#8e24aa",
    "gray": "#757575", "grey": "#757575", "gris": "#757575",
    "pink": "#d81b60", "rose": "#d81b60",
    "cyan": "#00acc1",
}


def color(c) -> tuple[float, float, float] | None:
    """Convertit '#rrggbb', '#rgb', un nom ou un tuple en tuple RGB 0..1."""
    if c is None:
        return None
    if isinstance(c, (tuple, list)):
        vals = [float(v) for v in c][:3]
        if any(v > 1 for v in vals):
            vals = [v / 255 for v in vals]
        return tuple(vals)  # type: ignore[return-value]
    s = str(c).strip().lower()
    if s in ("", "none", "transparent", "aucun", "aucune"):
        return None
    s = NAMED_COLORS.get(s, s).lstrip("#")
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    if len(s) != 6:
        raise PdfError(f"Couleur invalide : {c!r}")
    try:
        return tuple(int(s[i:i + 2], 16) / 255 for i in (0, 2, 4))  # type: ignore[return-value]
    except ValueError as e:
        raise PdfError(f"Couleur invalide : {c!r}") from e


def color_hex(rgb) -> str | None:
    if not rgb:
        return None
    return "#" + "".join(f"{round(v * 255):02x}" for v in rgb[:3])


# --------------------------------------------------------------------------- pages
def parse_pages(spec, page_count: int, allow_duplicates: bool = True) -> list[int]:
    """Convertit une sélection de pages 1-based en liste d'index 0-based.

    Accepte : None/"all"/"tout", un entier, une liste d'entiers ou de chaînes,
    ou une chaîne du type "1-3,5,8-", "last", "2-last", "-1" (dernière page).
    """
    if spec is None or (isinstance(spec, str) and spec.strip().lower() in ("", "all", "tout", "toutes", "*")):
        return list(range(page_count))
    items: list = []
    if isinstance(spec, int):
        items = [spec]
    elif isinstance(spec, str):
        items = [p for p in spec.replace(";", ",").split(",") if p.strip()]
    else:
        items = list(spec)

    def num(tok: str | int) -> int:
        if isinstance(tok, int):
            n = tok
        else:
            t = tok.strip().lower()
            if t in ("last", "fin", "derniere", "dernière", "end"):
                return page_count - 1
            n = int(t)
        if n < 0:  # -1 = dernière page
            idx = page_count + n
        elif n == 0:
            raise PdfError("Les numéros de page commencent à 1.")
        else:
            idx = n - 1
        if not 0 <= idx < page_count:
            raise PdfError(f"Page {n} hors limites (le document a {page_count} page(s)).")
        return idx

    out: list[int] = []
    for it in items:
        if isinstance(it, str) and "-" in it.strip()[1:]:
            t = it.strip()
            a, b = t[0] + t[1:].split("-", 1)[0], t[1:].split("-", 1)[1]
            start = num(a) if a.strip() else 0
            end = num(b) if b.strip() else page_count - 1
            step = 1 if end >= start else -1
            out.extend(range(start, end + step, step))
        elif isinstance(it, str) and it.strip().endswith("-"):
            out.extend(range(num(it.strip()[:-1]), page_count))
        else:
            out.append(num(it))
    if not allow_duplicates:
        seen: set[int] = set()
        out = [p for p in out if not (p in seen or seen.add(p))]
    if not out:
        raise PdfError("Aucune page sélectionnée.")
    return out


# --------------------------------------------------------------------------- ouverture / sauvegarde
def is_image(path: str | os.PathLike) -> bool:
    return Path(path).suffix.lower() in IMAGE_EXTS


def open_doc(path: str | os.PathLike, password: str | None = None) -> fitz.Document:
    """Ouvre un PDF (ou une image, convertie en PDF d'une page) en mémoire.

    Le fichier n'est pas verrouillé : on peut ensuite l'écraser.
    """
    p = Path(path)
    if not p.exists():
        raise PdfError(f"Fichier introuvable : {p}")
    if is_image(p):
        doc = fitz.open()
        insert_image_page(doc, p, page_size="image")
        return doc
    data = p.read_bytes()
    try:
        doc = fitz.open(stream=data, filetype="pdf")
    except Exception as e:  # noqa: BLE001
        raise PdfError(f"Impossible d'ouvrir {p.name} : {e}") from e
    if doc.needs_pass:
        if not password or not doc.authenticate(password):
            raise PdfError(f"{p.name} est protégé par mot de passe.")
    return doc


def save_doc(doc: fitz.Document, path: str | os.PathLike) -> Path:
    """Enregistre de façon atomique (fichier temporaire puis remplacement)."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(suffix=".pdf", dir=str(p.parent))
    os.close(fd)
    try:
        doc.save(tmp, garbage=3, deflate=True)
        os.replace(tmp, p)
    except Exception:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise
    return p


@contextmanager
def editing(path: str | os.PathLike, output: str | os.PathLike | None = None):
    """with editing(src, dst) as doc: ... -> ouvre, modifie, enregistre."""
    doc = open_doc(path)
    try:
        yield doc
        save_doc(doc, output or path)
    finally:
        doc.close()


# --------------------------------------------------------------------------- informations
def info(doc: fitz.Document) -> dict:
    pages = []
    for i, page in enumerate(doc):
        r = page.rect
        pages.append({
            "page": i + 1,
            "width": round(r.width, 2),
            "height": round(r.height, 2),
            "rotation": page.rotation,
            "annotations": len(list(page.annots() or [])),
        })
    meta = {k: v for k, v in (doc.metadata or {}).items() if v}
    return {"page_count": doc.page_count, "metadata": meta, "pages": pages}


def get_text(doc: fitz.Document, pages: Iterable[int]) -> list[dict]:
    return [{"page": p + 1, "text": doc[p].get_text("text")} for p in pages]


def search_text(doc: fitz.Document, query: str, pages: Iterable[int] | None = None) -> list[dict]:
    res = []
    for p in pages if pages is not None else range(doc.page_count):
        page = doc[p]
        for r in page.search_for(query):
            r = r * page.rotation_matrix
            res.append({"page": p + 1, "rect": _rect_list(r)})
    return res


def render_page(doc: fitz.Document, page: int, zoom: float = 1.5, clip: Sequence[float] | None = None) -> bytes:
    pg = doc[page]
    kw = {}
    if clip:
        kw["clip"] = _to_page_rect(pg, clip)
    pix = pg.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False, annots=True, **kw)
    return pix.tobytes("png")


# --------------------------------------------------------------------------- opérations sur les pages
def delete_pages(doc: fitz.Document, pages: Iterable[int]) -> None:
    pages = sorted(set(pages))
    if len(pages) >= doc.page_count:
        raise PdfError("Impossible de supprimer toutes les pages du document.")
    doc.delete_pages(pages)


def select_pages(doc: fitz.Document, order: Sequence[int]) -> None:
    """Réorganise / garde uniquement ces pages, dans cet ordre (doublons permis)."""
    if not order:
        raise PdfError("Ordre de pages vide.")
    doc.select(list(order))


def move_page(doc: fitz.Document, src: int, dst: int) -> None:
    order = list(range(doc.page_count))
    p = order.pop(src)
    order.insert(dst, p)
    doc.select(order)


def rotate_pages(doc: fitz.Document, pages: Iterable[int], angle: int) -> None:
    if angle % 90:
        raise PdfError("L'angle doit être un multiple de 90.")
    for p in set(pages):
        page = doc[p]
        page.set_rotation((page.rotation + angle) % 360)


def duplicate_page(doc: fitz.Document, page: int) -> None:
    order = list(range(doc.page_count))
    order.insert(page + 1, page)
    doc.select(order)


def extract_pages(doc: fitz.Document, pages: Sequence[int]) -> fitz.Document:
    new = fitz.open()
    for p in pages:
        new.insert_pdf(doc, from_page=p, to_page=p)
    return new


def insert_pdf(doc: fitz.Document, src_path: str | os.PathLike, pages: Sequence[int] | None = None,
               at: int | None = None) -> int:
    """Insère un PDF (ou une image) à la position `at` (None = à la fin). Retourne le nb de pages insérées."""
    src = open_doc(src_path)
    try:
        if pages is not None:
            src.select(list(pages))
        n = src.page_count
        doc.insert_pdf(src, start_at=-1 if at is None else at)
        return n
    finally:
        src.close()


def blank_page(doc: fitz.Document, at: int | None = None, size: str | Sequence[float] = "same") -> None:
    w, h = _resolve_size(doc, size, at)
    doc.new_page(pno=-1 if at is None else at, width=w, height=h)


def merge(inputs: Sequence, output: str | os.PathLike | None = None) -> fitz.Document:
    """Fusionne des fichiers. inputs : chemins, ou dicts {"path":..., "pages": "1-3"}."""
    out = fitz.open()
    for item in inputs:
        if isinstance(item, dict):
            path, sel = item.get("path"), item.get("pages")
        else:
            path, sel = item, None
        src = open_doc(path)
        try:
            if sel is not None:
                src.select(parse_pages(sel, src.page_count))
            out.insert_pdf(src)
        finally:
            src.close()
    if output:
        save_doc(out, output)
    return out


def split(doc: fitz.Document, output_dir: str | os.PathLike, every: int = 1,
          ranges: Sequence[Sequence[int]] | None = None, basename: str = "page") -> list[str]:
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    groups = list(ranges) if ranges else [
        list(range(i, min(i + every, doc.page_count))) for i in range(0, doc.page_count, max(1, every))
    ]
    files = []
    for g in groups:
        part = extract_pages(doc, g)
        name = f"{basename}_{g[0] + 1}" + (f"-{g[-1] + 1}" if len(g) > 1 else "") + ".pdf"
        files.append(str(save_doc(part, out_dir / name)))
        part.close()
    return files


# --------------------------------------------------------------------------- images
def _image_size_pt(image_path) -> tuple[float, float]:
    img = fitz.open(str(image_path))
    try:
        r = img[0].rect
        return r.width, r.height
    finally:
        img.close()


def _resolve_size(doc: fitz.Document, size, near: int | None) -> tuple[float, float]:
    if isinstance(size, (list, tuple)):
        return float(size[0]), float(size[1])
    s = (size or "same").lower()
    if s == "same" and doc.page_count:
        idx = min(max(0, (near if near is not None else doc.page_count) - 1), doc.page_count - 1)
        r = doc[idx].rect
        return r.width, r.height
    return PAGE_SIZES.get(s, PAGE_SIZES["a4"])


def insert_image_page(doc: fitz.Document, image_path, at: int | None = None, page_size="a4",
                      margin: float = 0) -> int:
    """Ajoute une image comme nouvelle page. Retourne l'index de la page créée.

    page_size : "image" (page aux dimensions de l'image), "same" (comme la page voisine),
    "a4", "letter"... (orientation choisie selon l'image) ou (largeur, hauteur) en points.
    """
    image_path = str(image_path)
    if not os.path.exists(image_path):
        raise PdfError(f"Image introuvable : {image_path}")
    iw, ih = _image_size_pt(image_path)
    if isinstance(page_size, str) and page_size.lower() == "image":
        # limite raisonnable (une image 4000 px à 72 dpi ferait une page de 1,4 m)
        scale = min(1.0, 1190.55 / max(iw, ih))
        w, h = iw * scale, ih * scale
    else:
        w, h = _resolve_size(doc, page_size, at)
        if not isinstance(page_size, (list, tuple)) and (iw > ih) != (w > h) and str(page_size).lower() != "same":
            w, h = h, w
    pno = -1 if at is None else at
    page = doc.new_page(pno=pno, width=w, height=h)
    m = float(margin or 0)
    page.insert_image(fitz.Rect(m, m, w - m, h - m), filename=image_path, keep_proportion=True)
    return (doc.page_count - 1) if at is None else at


def insert_image(doc: fitz.Document, page: int, image_path, rect: Sequence[float] | None = None,
                 keep_proportion: bool = True, behind: bool = False) -> list[float]:
    """Pose une image sur une page existante. rect = [x0, y0, x1, y1] (points, espace visible).

    Sans rect : l'image est centrée, à sa taille naturelle (réduite pour tenir dans 60 % de la page).
    """
    image_path = str(image_path)
    if not os.path.exists(image_path):
        raise PdfError(f"Image introuvable : {image_path}")
    pg = doc[page]
    if rect is None:
        iw, ih = _image_size_pt(image_path)
        pw, ph = pg.rect.width, pg.rect.height
        s = min(1.0, 0.6 * pw / iw, 0.6 * ph / ih)
        w, h = iw * s, ih * s
        rect = [(pw - w) / 2, (ph - h) / 2, (pw + w) / 2, (ph + h) / 2]
    target = _to_page_rect(pg, rect)
    pg.insert_image(target, filename=image_path, keep_proportion=keep_proportion,
                    overlay=not behind, rotate=pg.rotation)
    return _rect_list(fitz.Rect(rect))


def images_to_pdf(images: Sequence, output, page_size="a4", margin: float = 0) -> fitz.Document:
    doc = fitz.open()
    for img in images:
        insert_image_page(doc, img, page_size=page_size, margin=margin)
    if output:
        save_doc(doc, output)
    return doc


# --------------------------------------------------------------------------- annotations
def _to_page_point(pg: fitz.Page, x: float, y: float) -> fitz.Point:
    return fitz.Point(x, y) * pg.derotation_matrix


def _to_page_rect(pg: fitz.Page, r: Sequence[float]) -> fitz.Rect:
    rr = fitz.Rect(r) * pg.derotation_matrix
    rr.normalize()
    return rr


def _rect_list(r) -> list[float]:
    return [round(v, 2) for v in (r.x0, r.y0, r.x1, r.y1)]


def _finish(annot, color_=None, fill=None, width=None, opacity=None, author=None) -> int:
    if color_ is not None or fill is not None:
        annot.set_colors(stroke=color(color_) if color_ is not None else None,
                         fill=color(fill) if fill is not None else None)
    if width is not None:
        annot.set_border(width=float(width))
    if opacity is not None:
        annot.set_opacity(float(opacity))
    annot.set_info(title=author or "PDUtil")
    annot.update()
    return annot.xref


def text_box_size(text: str, fontsize: float, fontname: str = "helv") -> tuple[float, float]:
    lines = text.split("\n") or [""]
    w = max(fitz.get_text_length(line, fontname=fontname, fontsize=fontsize) for line in lines)
    return w + fontsize * 0.9 + 4, len(lines) * fontsize * 1.25 + fontsize * 0.6 + 4


FONTS = {"helv": "Helv", "helvetica": "Helv", "sans": "Helv", "cour": "Cour", "courier": "Cour",
         "mono": "Cour", "tiro": "TiRo", "times": "TiRo", "serif": "TiRo"}
ALIGN = {"left": 0, "gauche": 0, "center": 1, "centre": 1, "right": 2, "droite": 2}


def add_text(doc, page: int, x: float, y: float, text: str, fontsize: float = 12, color_="black",
             fill=None, border=None, border_width: float = 0, width: float | None = None,
             height: float | None = None, align: str = "left", font: str = "helv",
             opacity: float | None = None) -> int:
    """Zone de texte (annotation FreeText) dont le coin haut-gauche est (x, y)."""
    pg = doc[page]
    fname = FONTS.get(str(font).lower(), "Helv")
    tw, th = text_box_size(text, fontsize, {"Helv": "helv", "Cour": "cour", "TiRo": "tiro"}[fname])
    w = width or tw
    h = height or th
    rect = _to_page_rect(pg, [x, y, x + w, y + h])
    annot = pg.add_freetext_annot(
        rect, text, fontsize=fontsize, fontname=fname, text_color=color(color_),
        fill_color=color(fill), align=ALIGN.get(str(align).lower(), 0), rotate=pg.rotation,
        border_width=border_width or 0,
    )
    if border and border_width:
        annot.set_colors(stroke=color(border))
    if opacity is not None:
        annot.set_opacity(float(opacity))
    annot.set_info(title="PDUtil")
    annot.update(text_color=color(color_), fill_color=color(fill))
    return annot.xref


LINE_ENDS = {
    "none": fitz.PDF_ANNOT_LE_NONE,
    "arrow": fitz.PDF_ANNOT_LE_CLOSED_ARROW,
    "open": fitz.PDF_ANNOT_LE_OPEN_ARROW,
    "circle": fitz.PDF_ANNOT_LE_CIRCLE,
    "square": fitz.PDF_ANNOT_LE_SQUARE,
    "bar": fitz.PDF_ANNOT_LE_BUTT,
}


def add_line(doc, page: int, x1, y1, x2, y2, color_="red", width: float = 2, start="none", end="none",
             opacity=None) -> int:
    pg = doc[page]
    a = pg.add_line_annot(_to_page_point(pg, x1, y1), _to_page_point(pg, x2, y2))
    a.set_line_ends(LINE_ENDS.get(start, LINE_ENDS["none"]), LINE_ENDS.get(end, LINE_ENDS["none"]))
    c = color(color_)
    a.set_colors(stroke=c, fill=c)
    return _finish(a, width=width, opacity=opacity)


def add_arrow(doc, page: int, x1, y1, x2, y2, color_="red", width: float = 2, head: str = "end",
              opacity=None) -> int:
    """Flèche de (x1,y1) vers (x2,y2). head : end | start | both."""
    start = "arrow" if head in ("start", "both") else "none"
    end = "arrow" if head in ("end", "both") else "none"
    return add_line(doc, page, x1, y1, x2, y2, color_, width, start, end, opacity)


def add_shape(doc, page: int, kind: str, rect: Sequence[float], color_="red", fill=None, width: float = 2,
              opacity=None) -> int:
    pg = doc[page]
    r = _to_page_rect(pg, rect)
    a = pg.add_rect_annot(r) if kind in ("rect", "rectangle") else pg.add_circle_annot(r)
    return _finish(a, color_, fill, width, opacity)


def add_ink(doc, page: int, strokes: Sequence[Sequence[Sequence[float]]], color_="red", width: float = 2,
            opacity=None) -> int:
    """Dessin à main levée. strokes = [[[x,y],[x,y],...], ...]."""
    pg = doc[page]
    pts = [[tuple(_to_page_point(pg, p[0], p[1])) for p in s] for s in strokes if len(s) >= 1]
    if not pts:
        raise PdfError("Aucun point à dessiner.")
    a = pg.add_ink_annot(pts)
    return _finish(a, color_, None, width, opacity)


def add_markup(doc, page: int, kind: str = "highlight", rect: Sequence[float] | None = None,
               text: str | None = None, color_=None, opacity=None) -> list[int]:
    """Surlignage / soulignement / barré / vaguelette sur une zone ou sur toutes les occurrences d'un texte."""
    pg = doc[page]
    if text:
        quads = pg.search_for(text, quads=True)
        if not quads:
            raise PdfError(f"Texte « {text} » introuvable page {page + 1}.")
        targets = quads
    elif rect:
        targets = [_to_page_rect(pg, rect)]
    else:
        raise PdfError("Indiquer un rectangle ou un texte à marquer.")
    fn = {"highlight": pg.add_highlight_annot, "underline": pg.add_underline_annot,
          "strikeout": pg.add_strikeout_annot, "squiggly": pg.add_squiggly_annot}.get(kind)
    if fn is None:
        raise PdfError(f"Type de marquage inconnu : {kind}")
    default = {"highlight": "yellow"}.get(kind, "red")
    xrefs = []
    for t in targets:
        a = fn(t)
        a.set_colors(stroke=color(color_ or default))
        xrefs.append(_finish(a, opacity=opacity))
    return xrefs


def add_note(doc, page: int, x, y, text: str, icon: str = "Comment", color_="yellow") -> int:
    pg = doc[page]
    a = pg.add_text_annot(_to_page_point(pg, x, y), text, icon=icon)
    return _finish(a, color_)


def add_stamp_text(doc, page: int, x, y, text: str, fontsize: float = 12, color_="black",
                   font: str = "helv", rotate: int = 0) -> None:
    """Texte écrit directement dans le contenu de la page (non modifiable, pas une annotation)."""
    pg = doc[page]
    pg.insert_text(_to_page_point(pg, x, y + fontsize), text, fontsize=fontsize,
                   fontname=FONTS.get(font.lower(), "Helv").lower(), color=color(color_),
                   rotate=(rotate + pg.rotation) % 360)


ANNOT_TYPES_FR = {
    "FreeText": "texte", "Line": "ligne/flèche", "Square": "rectangle", "Circle": "ellipse",
    "Ink": "dessin", "Highlight": "surlignage", "Underline": "soulignement", "StrikeOut": "barré",
    "Squiggly": "vaguelette", "Text": "note", "Stamp": "tampon", "Polygon": "polygone",
    "PolyLine": "polyligne", "Widget": "champ de formulaire", "Link": "lien",
}


def list_annotations(doc, pages: Iterable[int] | None = None) -> list[dict]:
    out = []
    for p in pages if pages is not None else range(doc.page_count):
        pg = doc[p]
        for a in pg.annots() or []:
            r = a.rect * pg.rotation_matrix
            r.normalize()
            out.append({
                "page": p + 1,
                "id": a.xref,
                "type": a.type[1],
                "type_fr": ANNOT_TYPES_FR.get(a.type[1], a.type[1]),
                "rect": _rect_list(r),
                "content": a.info.get("content", ""),
                "color": color_hex(a.colors.get("stroke")),
            })
    return out


def delete_annotation(doc, page: int, xref: int) -> None:
    pg = doc[page]
    for a in pg.annots() or []:
        if a.xref == xref:
            pg.delete_annot(a)
            return
    raise PdfError(f"Annotation {xref} introuvable page {page + 1}.")


def clear_annotations(doc, pages: Iterable[int]) -> int:
    n = 0
    for p in pages:
        pg = doc[p]
        for a in list(pg.annots() or []):
            pg.delete_annot(a)
            n += 1
    return n


def annotation_at(doc, page: int, x: float, y: float, tolerance: float = 4) -> int | None:
    """xref de l'annotation la plus petite sous le point (x, y) (espace visible), sinon None."""
    pg = doc[page]
    pt = _to_page_point(pg, x, y)
    best, best_area = None, math.inf
    for a in pg.annots() or []:
        r = fitz.Rect(a.rect)
        r.x0 -= tolerance; r.y0 -= tolerance; r.x1 += tolerance; r.y1 += tolerance
        if r.contains(pt):
            area = a.rect.width * a.rect.height
            if area < best_area:
                best, best_area = a.xref, area
    return best


def move_annotation(doc, page: int, xref: int, dx: float, dy: float) -> int:
    """Déplace une annotation de (dx, dy) points (espace visible). Renvoie son (nouvel) identifiant."""
    pg = doc[page]
    v = fitz.Point(dx, dy) * pg.derotation_matrix - fitz.Point(0, 0) * pg.derotation_matrix
    for a in pg.annots() or []:
        if a.xref != xref:
            continue
        t = a.type[0]
        if t in (fitz.PDF_ANNOT_LINE, fitz.PDF_ANNOT_INK, fitz.PDF_ANNOT_POLYGON, fitz.PDF_ANNOT_POLY_LINE):
            # Ces types sont définis par leurs sommets : on les recrée décalés.
            colors, border, opacity = a.colors, a.border, a.opacity
            info = a.info
            if t == fitz.PDF_ANNOT_LINE:
                v0, v1 = a.vertices[0], a.vertices[1]
                ends = a.line_ends
                pg.delete_annot(a)
                n = pg.add_line_annot(fitz.Point(v0) + v, fitz.Point(v1) + v)
                if ends:
                    n.set_line_ends(*ends)
            elif t == fitz.PDF_ANNOT_INK:
                strokes = [[(p[0] + v.x, p[1] + v.y) for p in s] for s in a.vertices]
                pg.delete_annot(a)
                n = pg.add_ink_annot(strokes)
            else:
                pts = [fitz.Point(p) + v for p in a.vertices]
                pg.delete_annot(a)
                n = pg.add_polygon_annot(pts) if t == fitz.PDF_ANNOT_POLYGON else pg.add_polyline_annot(pts)
            n.set_colors(stroke=colors.get("stroke"), fill=colors.get("fill"))
            if border and border.get("width"):
                n.set_border(width=border["width"])
            if opacity is not None and opacity >= 0:
                n.set_opacity(opacity)
            n.set_info(info)
            n.update()
            return n.xref
        r = a.rect
        a.set_rect(fitz.Rect(r.x0 + v.x, r.y0 + v.y, r.x1 + v.x, r.y1 + v.y))
        a.update()
        return a.xref
    raise PdfError(f"Annotation {xref} introuvable page {page + 1}.")


def annotation_info(doc, page: int, xref: int) -> dict | None:
    for a in list_annotations(doc, [page]):
        if a["id"] == xref:
            return a
    return None


def _freetext_fontsize(doc, xref: int, default: float = 12) -> float:
    import re
    try:
        da = doc.xref_get_key(xref, "DA")[1]
        m = re.search(r"([\d.]+)\s+Tf", da)
        return float(m.group(1)) if m else default
    except Exception:  # noqa: BLE001
        return default


def set_annotation_text(doc, page: int, xref: int, text: str) -> None:
    """Change le texte d'une zone de texte ou d'une note (la zone est agrandie si besoin)."""
    pg = doc[page]
    for a in pg.annots() or []:
        if a.xref != xref:
            continue
        if a.type[0] == fitz.PDF_ANNOT_FREE_TEXT:
            fs = _freetext_fontsize(doc, xref)
            w, h = text_box_size(text, fs)
            r = a.rect * pg.rotation_matrix
            r.normalize()
            new = fitz.Rect(r.x0, r.y0, r.x0 + max(w, r.width), r.y0 + max(h, r.height))
            a.set_rect(_to_page_rect(pg, new))
        a.set_info(content=text)
        a.update()
        return
    raise PdfError(f"Annotation {xref} introuvable page {page + 1}.")


def flatten(doc) -> None:
    """Intègre définitivement les annotations au contenu des pages."""
    doc.bake(annots=True, widgets=True)


def set_metadata(doc, **fields) -> None:
    meta = dict(doc.metadata or {})
    for k, v in fields.items():
        if v is not None:
            meta[k] = v
    doc.set_metadata(meta)


# =========================================================================== export image
def export_page_image(doc, page: int, output: str | os.PathLike, dpi: float = 150) -> str:
    """Enregistre une page (annotations comprises) en PNG / JPG selon l'extension de `output`."""
    out = Path(output)
    ext = out.suffix.lower()
    if ext not in (".png", ".jpg", ".jpeg"):
        raise PdfError("Formats d'image pris en charge : .png, .jpg")
    out.parent.mkdir(parents=True, exist_ok=True)
    pix = doc[page].get_pixmap(dpi=int(dpi), annots=True, alpha=False)
    if ext == ".png":
        pix.save(str(out))
    else:
        pix.save(str(out), jpg_quality=92)
    return str(out)


# =========================================================================== mode correction
# Les marques de correction sont des annotations PDF standard (visibles dans tout lecteur),
# reconnues par leur sujet « PDUtil:<type>:<statut> ».
REVIEW_KINDS = {
    "delete": ("strikeout", "#e53935", "Supprimer"),
    "replace": ("strikeout", "#f59e0b", "Remplacer"),
    "comment": ("highlight", "#c4b5fd", "Commentaire"),
    "insert": ("caret", "#2563eb", "Insérer"),
}
REVIEW_STATUSES = ("open", "done", "rejected")
STATUS_FR = {"open": "à faire", "done": "traité", "rejected": "refusé"}


def _words_in(pg, rect: fitz.Rect, words=None) -> list:
    """Mots (coordonnées non tournées) dont le centre est dans rect."""
    words = words if words is not None else pg.get_text("words", sort=True)
    out = []
    for w in words:
        wr = fitz.Rect(w[:4])
        c = fitz.Point((wr.x0 + wr.x1) / 2, (wr.y0 + wr.y1) / 2)
        if rect.contains(c):
            out.append(w)
    return out


def line_rects_visible(pg, words) -> list[list[float]]:
    out = []
    for r in _line_rects(words):
        v = r * pg.rotation_matrix
        v.normalize()
        out.append([v.x0, v.y0, v.x1, v.y1])
    return out


def _line_rects(words) -> list[fitz.Rect]:
    lines: dict[tuple, fitz.Rect] = {}
    for w in words:
        key = (w[5], w[6])
        r = fitz.Rect(w[:4])
        lines[key] = lines[key] | r if key in lines else r
    return list(lines.values())


def select_words(doc, page: int, rect: Sequence[float] | None = None, point: Sequence[float] | None = None,
                 words: list | None = None) -> list:
    """Mots touchés par une zone ou un point (espace visible). Sélection « texte » de l'appli."""
    pg = doc[page]
    words = words if words is not None else pg.get_text("words", sort=True)
    if point is not None:
        pt = _to_page_point(pg, *point)
        return [w for w in words if fitz.Rect(w[:4]).contains(pt)][:1]
    r = _to_page_rect(pg, rect)
    out = [w for w in words if fitz.Rect(w[:4]).intersects(r)]
    # on n'ajoute un mot que si la zone en couvre une part significative
    keep = []
    for w in out:
        wr = fitz.Rect(w[:4])
        inter = wr & r
        if inter.width * inter.height >= 0.3 * wr.width * wr.height or wr.contains(r):
            keep.append(w)
    return keep


def select_words_flow(doc, page: int, start: Sequence[float], end: Sequence[float], words: list | None = None) -> list:
    """Sélection de texte « comme un traitement de texte » : du mot le plus proche de `start`
    au mot le plus proche de `end`, dans l'ordre de lecture (espace visible)."""
    pg = doc[page]
    words = words if words is not None else pg.get_text("words", sort=True)
    if not words:
        return []

    def nearest(pt):
        p = _to_page_point(pg, *pt)
        best, bd = None, math.inf
        for i, w in enumerate(words):
            r = fitz.Rect(w[:4])
            dx = max(r.x0 - p.x, 0, p.x - r.x1)
            dy = max(r.y0 - p.y, 0, p.y - r.y1)
            d = dx * dx + 4 * dy * dy  # on privilégie la bonne ligne
            if d < bd:
                best, bd = i, d
        return best, bd

    i, di = nearest(start)
    j, dj = nearest(end)
    if di > 40 ** 2 and dj > 40 ** 2:
        return []
    if i > j:
        i, j = j, i
    return words[i:j + 1]


def words_text(words) -> str:
    out, last = [], None
    for w in words:
        key = (w[5], w[6])
        if last is not None and key != last:
            out.append("\n" if key[0] != last[0] else " ")
        elif out:
            out.append(" ")
        out.append(w[4])
        last = key
    return "".join(out).replace(" \n", "\n")


def _review_subject(kind: str, status: str = "open") -> str:
    return f"PDUtil:{kind}:{status}"


def _parse_subject(s: str):
    parts = (s or "").split(":")
    if len(parts) >= 3 and parts[0] == "PDUtil" and parts[1] in REVIEW_KINDS:
        return parts[1], parts[2] if parts[2] in REVIEW_STATUSES else "open"
    return None


def add_review_mark(doc, page: int, kind: str, rect: Sequence[float] | None = None, text: str | None = None,
                    occurrence: int = 1, words: list | None = None, point: Sequence[float] | None = None,
                    replacement: str | None = None, comment: str | None = None, after_text: str | None = None,
                    author: str = "Utilisateur") -> int:
    """Crée une marque de correction.

    delete / replace / comment : cible = `words` (liste de mots PyMuPDF), ou `text` (n-ième occurrence),
    ou les mots dans `rect`. insert : au point (x, y) ou juste après `after_text`.
    """
    if kind not in REVIEW_KINDS:
        raise PdfError(f"Type de correction inconnu : {kind} (delete, replace, insert, comment)")
    pg = doc[page]
    style, col, _ = REVIEW_KINDS[kind]
    if kind == "insert":
        if after_text:
            hits = pg.search_for(after_text)
            if len(hits) < occurrence:
                raise PdfError(f"Texte « {after_text} » introuvable page {page + 1}.")
            h = hits[occurrence - 1]
            pt = fitz.Point(h.x1, (h.y0 + h.y1) / 2)
        elif point is not None:
            pt = _to_page_point(pg, *point)
        else:
            raise PdfError("Pour une insertion, indique x/y ou after_text.")
        a = pg.add_caret_annot(pt)
        a.set_colors(stroke=color(col))
        a.set_info(content=replacement or comment or "", subject=_review_subject(kind), title=author)
        a.update()
        return a.xref
    if words is None:
        if text:
            hits = pg.search_for(text)
            if len(hits) < occurrence:
                raise PdfError(f"Texte « {text} » introuvable page {page + 1}.")
            # la recherche peut couvrir plusieurs lignes : on regroupe les rectangles consécutifs
            target = hits[occurrence - 1]
            words = _words_in(pg, fitz.Rect(target.x0 - 1, target.y0 - 1, target.x1 + 1, target.y1 + 1))
            if not words:
                quads = [target]
        elif rect is not None:
            words = select_words(doc, page, rect)
        else:
            raise PdfError("Indique le texte visé (text) ou une zone (rect).")
    rects = _line_rects(words) if words else (quads if text else [])
    if not rects:
        raise PdfError("Aucun texte sous la zone indiquée.")
    quads_ = [r.quad for r in rects]
    a = pg.add_strikeout_annot(quads_) if style == "strikeout" else pg.add_highlight_annot(quads_)
    a.set_colors(stroke=color(col))
    if kind == "comment":
        a.set_opacity(0.6)
    content = replacement if kind == "replace" else comment
    a.set_info(content=content or "", subject=_review_subject(kind), title=author)
    a.update()
    return a.xref


def _annot_quads(a) -> list[fitz.Rect]:
    v = a.vertices or []
    return [fitz.Quad(v[i:i + 4]).rect for i in range(0, len(v) - 3, 4)]


def _mark_words(pg, a, words=None) -> list:
    words = words if words is not None else pg.get_text("words", sort=True)
    out = []
    for r in _annot_quads(a):
        out += _words_in(pg, fitz.Rect(r.x0 - 1, r.y0 - 2, r.x1 + 1, r.y1 + 2), words)
    seen, uniq = set(), []
    for w in out:
        k = tuple(w[:4])
        if k not in seen:
            seen.add(k)
            uniq.append(w)
    return uniq


def review_marks(doc, pages: Iterable[int] | None = None, status: str | None = None) -> list[dict]:
    out = []
    for p in pages if pages is not None else range(doc.page_count):
        pg = doc[p]
        words = None
        for a in pg.annots() or []:
            parsed = _parse_subject(a.info.get("subject", ""))
            if not parsed:
                continue
            kind, st = parsed
            if status and status != "all" and st != status:
                continue
            if words is None:
                words = pg.get_text("words", sort=True)
            r = a.rect * pg.rotation_matrix
            r.normalize()
            item = {"page": p + 1, "id": a.xref, "kind": kind, "kind_fr": REVIEW_KINDS[kind][2], "status": st,
                    "status_fr": STATUS_FR[st], "author": a.info.get("title", ""), "rect": _rect_list(r)}
            if kind == "insert":
                near = _words_in(pg, fitz.Rect(a.rect.x0 - 60, a.rect.y0 - 4, a.rect.x1 + 60, a.rect.y1 + 4), words)
                item["context"] = words_text(near)
                item["insert_text"] = a.info.get("content", "")
            else:
                item["text"] = words_text(_mark_words(pg, a, words))
                if kind == "replace":
                    item["replacement"] = a.info.get("content", "")
                else:
                    item["comment"] = a.info.get("content", "")
            out.append(item)
    return out


def _find_annot(pg, xref):
    for a in pg.annots() or []:
        if a.xref == xref:
            return a
    return None


def set_review_status(doc, page: int, xref: int, status: str) -> None:
    if status not in REVIEW_STATUSES:
        raise PdfError(f"Statut inconnu : {status} ({', '.join(REVIEW_STATUSES)})")
    pg = doc[page]
    a = _find_annot(pg, xref)
    parsed = _parse_subject(a.info.get("subject", "")) if a else None
    if not parsed:
        raise PdfError(f"Marque de correction {xref} introuvable page {page + 1}.")
    kind = parsed[0]
    a.set_info(subject=_review_subject(kind, status))
    col = REVIEW_KINDS[kind][1] if status == "open" else ("#16a34a" if status == "done" else "#9ca3af")
    a.set_colors(stroke=color(col))
    a.set_opacity(0.6 if kind == "comment" and status == "open" else (1.0 if status == "open" else 0.45))
    a.update()


def _span_style(pg, word) -> tuple[float, tuple, fitz.Point | None]:
    """Taille, couleur et ligne de base du texte d'origine sous un mot."""
    wr = fitz.Rect(word[:4])
    try:
        for b in pg.get_text("dict", clip=wr)["blocks"]:
            for line in b.get("lines", []):
                for s in line["spans"]:
                    if fitz.Rect(s["bbox"]).intersects(wr) and s["text"].strip():
                        c = s["color"]
                        rgb = ((c >> 16) & 255) / 255, ((c >> 8) & 255) / 255, (c & 255) / 255
                        return s["size"], rgb, fitz.Point(wr.x0, s["origin"][1])
    except Exception:  # noqa: BLE001
        pass
    h = wr.height
    return h * 0.8, (0, 0, 0), fitz.Point(wr.x0, wr.y1 - h * 0.22)


def _redaction_shifts_text(doc, page: int, rects: list) -> bool:
    """Teste la suppression sur une copie de la page : True si du texte restant se déplace."""
    tmp = fitz.open()
    try:
        tmp.insert_pdf(doc, from_page=page, to_page=page, annots=False)
        pg = tmp[0]
        before = pg.get_text("words")
        targets = [fitz.Rect(r) for r in rects]

        def removed(w):
            c = fitz.Point((w[0] + w[2]) / 2, (w[1] + w[3]) / 2)
            return any(t.contains(c) for t in targets)

        for r in targets:
            pg.add_redact_annot(r, fill=False, cross_out=False)
        pg.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=fitz.PDF_REDACT_LINE_ART_NONE)
        after = {(w[4], round(w[1], 1)): w for w in pg.get_text("words")}
        for w in before:
            if removed(w):
                continue
            a = after.get((w[4], round(w[1], 1)))
            if a is None or abs(a[0] - w[0]) > 0.3:
                # le mot a disparu ou bougé : on vérifie qu'aucun mot identique n'est resté en place
                same = [x for x in pg.get_text("words") if x[4] == w[4] and abs(x[0] - w[0]) <= 0.3
                        and abs(x[1] - w[1]) <= 0.5]
                if not same:
                    return True
        return False
    finally:
        tmp.close()


def _background_color(pg, rect: fitz.Rect) -> tuple:
    """Couleur dominante autour d'une zone (pour masquer proprement sur fond coloré)."""
    try:
        r = fitz.Rect(rect.x0 - 2, rect.y0 - 2, rect.x1 + 2, rect.y1 + 2) & pg.rect
        pix = pg.get_pixmap(clip=r, dpi=36, alpha=False, annots=False)
        counts: dict[tuple, int] = {}
        n = pix.n
        data = pix.samples
        for i in range(0, len(data) - n + 1, n):
            key = tuple(data[i:i + 3])
            counts[key] = counts.get(key, 0) + 1
        best = max(counts, key=counts.get)
        return tuple(v / 255 for v in best)
    except Exception:  # noqa: BLE001
        return (1, 1, 1)


def apply_review_mark(doc, page: int, xref: int) -> dict:
    """Applique une marque : supprime le texte barré (et écrit le remplacement).

    Méthode « suppression » : le texte est réellement retiré du PDF.
    Si la suppression ferait bouger le texte voisin (cas de certains PDF), méthode « masquage » :
    le passage est recouvert de la couleur du fond et le remplacement écrit par-dessus.
    Le texte n'est jamais « reflué » : la place libérée reste vide (limite du format PDF).
    """
    pg = doc[page]
    a = _find_annot(pg, xref)
    parsed = _parse_subject(a.info.get("subject", "")) if a else None
    if not parsed:
        raise PdfError(f"Marque de correction {xref} introuvable page {page + 1}.")
    kind = parsed[0]
    if kind == "comment":
        set_review_status(doc, page, xref, "done")
        return {"applied": False, "note": "Commentaire marqué comme traité."}
    if kind == "insert":
        raise PdfError("Une insertion ne peut pas être appliquée automatiquement : ajoute le texte "
                       "(add_text / add_permanent_text) puis marque-la comme traitée.")
    words = _mark_words(pg, a)
    if not words:
        raise PdfError("Le texte visé par cette marque est introuvable.")
    replacement = a.info.get("content", "") if kind == "replace" else ""
    size, rgb, origin = _span_style(pg, words[0])
    rects = [fitz.Rect(w[:4]) for w in words]
    pg.delete_annot(a)
    if _redaction_shifts_text(doc, page, rects):
        method = "masquage"
        for r in _line_rects(words):
            bg = _background_color(pg, r)
            pg.draw_rect(fitz.Rect(r.x0 - 0.5, r.y0, r.x1 + 0.5, r.y1), color=None, fill=bg, overlay=True)
    else:
        method = "suppression"
        for r in rects:
            pg.add_redact_annot(r, fill=False, cross_out=False)
        pg.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=fitz.PDF_REDACT_LINE_ART_NONE)
    removed = words_text(words)
    if replacement:
        # la sélection se fait par mots entiers : on conserve la ponctuation finale d'origine
        if removed and removed[-1] in ".,;:!?" and replacement[-1:] not in ".,;:!?":
            replacement += removed[-1]
        pg.insert_text(origin, replacement, fontsize=size, fontname="helv", color=rgb)
    return {"applied": True, "method": method, "removed": removed, "inserted": replacement}
