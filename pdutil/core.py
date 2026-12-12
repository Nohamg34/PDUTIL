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

from . import textedit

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


class PasswordRequired(PdfError):
    """Le PDF est protégé : mot de passe absent ou incorrect."""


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
    if s in NAMED_COLORS:
        s = NAMED_COLORS[s]
    elif s.replace(" ", "").replace("_", "") in fitz.pdfcolor:
        return tuple(fitz.pdfcolor[s.replace(" ", "").replace("_", "")])  # type: ignore[return-value]
    s = s.lstrip("#")
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    if len(s) != 6:
        raise PdfError(f"Couleur invalide : {c!r} (code #rrggbb ou nom CSS : red, lightyellow, navy…)")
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
            raise PasswordRequired(f"{p.name} est protégé par mot de passe"
                                   + (" (mot de passe incorrect)." if password else "."))
    return doc


def _has_big_fonts(doc: fitz.Document, limit: int = 120_000) -> bool:
    """Vrai si une police intégrée pèse plus de `limit` octets (police complète, non réduite)."""
    for x in range(1, doc.xref_length()):
        try:
            if doc.xref_get_key(x, "Type")[1] != "/FontDescriptor":
                continue
            for key in ("FontFile2", "FontFile3", "FontFile"):
                t, v = doc.xref_get_key(x, key)
                if t == "xref" and len(doc.xref_stream_raw(int(v.split()[0]))) > limit:
                    return True
        except Exception:  # noqa: BLE001
            continue
    return False


def shrink_fonts(doc: fitz.Document) -> None:
    """Réduit les polices ajoutées (Arial, Segoe…) aux seuls caractères utilisés : ~500 Ko -> ~20 Ko chacune."""
    try:
        if _has_big_fonts(doc):
            doc.subset_fonts()
    except Exception:  # noqa: BLE001
        pass


def save_doc(doc: fitz.Document, path: str | os.PathLike, password: str | None = None) -> Path:
    """Enregistre de façon atomique (fichier temporaire puis remplacement).
    password : chiffre le fichier (AES-256) avec ce mot de passe (document ouvert protégé)."""
    shrink_fonts(doc)
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(suffix=".pdf", dir=str(p.parent))
    os.close(fd)
    try:
        # garbage=1 : supprime les objets inutiles SANS renuméroter (les id d'annotation restent valables)
        enc = {}
        if password:
            enc = {"encryption": fitz.PDF_ENCRYPT_AES_256, "user_pw": password, "owner_pw": password,
                   "permissions": -1}
        doc.save(tmp, garbage=1, deflate=True, **enc)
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
    """Recherche sans tenir compte de la casse, des accents ni des retours à la ligne."""
    res = []
    for p in pages if pages is not None else range(doc.page_count):
        page = doc[p]
        pt = textedit.PageText(page)
        for m in pt.find(query):
            rects = [r * page.rotation_matrix for r in pt.line_rects(m)]
            for r in rects:
                r.normalize()
            if not rects:
                continue
            item = {"page": p + 1, "rect": _rect_list(rects[0]), "text": pt.text_of(m)}
            if len(rects) > 1:
                item["rects"] = [_rect_list(r) for r in rects]
            res.append(item)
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


def _select(doc: fitz.Document, order: list[int]) -> None:
    """doc.select en conservant les métadonnées (titre, auteur, dates)."""
    meta = {k: v for k, v in (doc.metadata or {}).items() if k not in ("format", "encryption") and v}
    doc.select(order)
    if meta:
        cur = dict(doc.metadata or {})
        if any(not cur.get(k) for k in meta):
            cur.update(meta)
            cur.pop("format", None)
            cur.pop("encryption", None)
            doc.set_metadata(cur)


def select_pages(doc: fitz.Document, order: Sequence[int]) -> None:
    """Réorganise / garde uniquement ces pages, dans cet ordre (doublons permis)."""
    if not order:
        raise PdfError("Ordre de pages vide.")
    _select(doc, list(order))


def move_page(doc: fitz.Document, src: int, dst: int) -> None:
    order = list(range(doc.page_count))
    p = order.pop(src)
    order.insert(dst, p)
    _select(doc, order)


def rotate_pages(doc: fitz.Document, pages: Iterable[int], angle: int) -> None:
    if angle % 90:
        raise PdfError("L'angle doit être un multiple de 90.")
    meta = dict(doc.metadata or {})
    for p in set(pages):
        page = doc[p]
        page.set_rotation((page.rotation + angle) % 360)
    if meta.get("title") and not (doc.metadata or {}).get("title"):
        meta.pop("format", None)
        meta.pop("encryption", None)
        doc.set_metadata(meta)


def duplicate_page(doc: fitz.Document, page: int) -> None:
    order = list(range(doc.page_count))
    order.insert(page + 1, page)
    _select(doc, order)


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


def _row_layout(aspects, order, W, H, gap):
    """Rangées justifiées (ordre donné) dans une zone W x H. Renvoie (surface couverte, rects par index)."""
    n = len(order)
    best = (0.0, None)
    for rows in range(1, n + 1):
        # découpe en `rows` rangées consécutives équilibrées (somme des rapports largeur/hauteur)
        total = sum(aspects[i] for i in order)
        groups, cur, acc = [], [], 0.0
        for j, i in enumerate(order):
            cur.append(i)
            acc += aspects[i]
            left_items, left_rows = n - j - 1, rows - len(groups) - 1
            if left_rows > 0 and (acc >= total * (len(groups) + 1) / rows or left_items == left_rows):
                groups.append(cur)
                cur = []
        if cur:
            groups.append(cur)
        if len(groups) != rows:
            continue
        heights = [(W - gap * (len(g) - 1)) / sum(aspects[i] for i in g) for g in groups]
        if min(heights) <= 0:
            continue
        tot_h = sum(heights) + gap * (rows - 1)
        sc = min(1.0, (H - gap * (rows - 1)) / sum(heights)) if tot_h > H else 1.0
        heights = [h * sc for h in heights]
        tot_h = sum(heights) + gap * (rows - 1)
        rects = {}
        y = (H - tot_h) / 2
        for g, h in zip(groups, heights):
            row_w = sum(aspects[i] * h for i in g) + gap * (len(g) - 1)
            x = (W - row_w) / 2
            for i in g:
                w = aspects[i] * h
                rects[i] = (x, y, x + w, y + h)
                x += w + gap
            y += h + gap
        # moyenne géométrique des surfaces : grandes images ET de tailles comparables
        areas = [max(1e-6, (r[2] - r[0]) * (r[3] - r[1])) for r in rects.values()]
        score = math.exp(sum(math.log(a) for a in areas) / len(areas))
        if score > best[0]:
            best = (score, rects)
    return best


def layout_images(sizes: Sequence[Sequence[float]], width: float, height: float, margin: float = 24,
                  gap: float = 12, reorder: bool = True) -> list[list[float]]:
    """Place des images (tailles [l, h]) sur une page width x height en couvrant le plus de surface possible,
    sans déformation : rangées ou colonnes selon leurs proportions. Renvoie un rect par image (même ordre)."""
    import itertools
    n = len(sizes)
    if not n:
        return []
    W, H = width - 2 * margin, height - 2 * margin
    aspects = [max(0.01, float(w) / max(0.01, float(h))) for w, h in sizes]
    inv = [1 / a for a in aspects]
    orders = list(itertools.permutations(range(n))) if reorder and n <= 5 else [tuple(range(n))]
    best = (0.0, None)
    for k, order in enumerate(orders):
        # l'ordre choisi par l'utilisateur est gardé sauf si un autre ordre est nettement meilleur
        need = 1.0 if k == 0 else 1.08
        a1, r1 = _row_layout(aspects, order, W, H, gap)
        if a1 > best[0] * need:
            best = (a1, r1)
        a2, r2 = _row_layout(inv, order, H, W, gap)  # colonnes = rangées dans le repère transposé
        if a2 > best[0] * need:
            best = (a2, {i: (r[1], r[0], r[3], r[2]) for i, r in r2.items()})
    rects = best[1]
    return [[round(margin + rects[i][0], 2), round(margin + rects[i][1], 2), round(margin + rects[i][2], 2),
             round(margin + rects[i][3], 2)] for i in range(n)]


def compose_images_page(doc: fitz.Document, images: Sequence, at: int | None = None, page_size="a4",
                        margin: float = 24, gap: float = 12, movable: bool = True) -> int:
    """Nouvelle page avec plusieurs images disposées automatiquement (orientation de la page choisie pour
    perdre le moins de place). movable : images en annotations, déplaçables ensuite. Renvoie l'index."""
    images = [str(i) for i in images]
    for im in images:
        if not os.path.exists(im):
            raise PdfError(f"Image introuvable : {im}")
    sizes = [_image_size_pt(im) for im in images]
    w, h = _resolve_size(doc, page_size, at)
    candidates = [(w, h)] if isinstance(page_size, (list, tuple)) or str(page_size).lower() == "same" \
        else [(min(w, h), max(w, h)), (max(w, h), min(w, h))]

    def score(dim):
        rs = layout_images(sizes, dim[0], dim[1], margin, gap)
        areas = [max(1e-6, (r[2] - r[0]) * (r[3] - r[1])) for r in rs]
        return math.exp(sum(math.log(a) for a in areas) / len(areas)), rs

    (pw, ph), (_, rects) = max(((d, score(d)) for d in candidates), key=lambda t: t[1][0])
    pno = -1 if at is None else at
    page = doc.new_page(pno=pno, width=pw, height=ph)
    for im, r in zip(images, rects):
        rect = fitz.Rect(r)
        if movable:
            a = page.add_stamp_annot(rect, stamp=im)
            a.set_info(title="PDUtil", subject="Image", content=os.path.basename(im))
            a.set_flags(fitz.PDF_ANNOT_IS_PRINT)
            a.update()
        else:
            page.insert_image(rect, filename=im, keep_proportion=True)
    return (doc.page_count - 1) if at is None else at


def assemble(items: Sequence[dict], output: str | os.PathLike | None = None, page_size="a4",
             margin: float = 24, gap: float = 12) -> fitz.Document:
    """Construit un PDF page par page. items (dans l'ordre voulu) :
    {"path": "a.pdf", "page": 3}  (page 1-based d'un PDF) · {"path": "photo.jpg"} (image seule sur une page)
    · {"images": ["a.jpg", "b.png"]} (plusieurs images sur la même page). Option "rotate": 90/180/270."""
    out = fitz.open()
    cache: dict[str, fitz.Document] = {}
    try:
        for it in items:
            if it.get("images"):
                ims = list(it["images"])
                if len(ims) == 1:
                    insert_image_page(out, ims[0], page_size=page_size)
                else:
                    compose_images_page(out, ims, page_size=page_size, margin=margin, gap=gap)
            else:
                path = str(it["path"])
                if is_image(path):
                    insert_image_page(out, path, page_size=page_size)
                else:
                    if path not in cache:
                        cache[path] = open_doc(path, it.get("password"))
                    src = cache[path]
                    p = int(it.get("page", 1)) - 1
                    if not 0 <= p < src.page_count:
                        raise PdfError(f"{Path(path).name} n'a pas de page {p + 1}.")
                    out.insert_pdf(src, from_page=p, to_page=p)
            if it.get("rotate"):
                pg = out[-1]
                pg.set_rotation((pg.rotation + int(it["rotate"])) % 360)
    finally:
        for d in cache.values():
            d.close()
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
                 keep_proportion: bool = True, behind: bool = False, movable: bool = False):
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
    if movable and not behind and pg.rotation == 0:
        # image posée comme annotation : déplaçable / redimensionnable, intégrée avec « Aplatir »
        a = pg.add_stamp_annot(target, stamp=image_path)
        a.set_info(title="PDUtil", subject="Image", content=os.path.basename(image_path))
        a.set_flags(fitz.PDF_ANNOT_IS_PRINT)
        a.update()
        return _rect_list(a.rect), a.xref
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
    # marges internes d'une annotation FreeText + petite réserve (métriques arrondies par les lecteurs)
    return w * 1.04 + fontsize * 1.2 + 8, len(lines) * fontsize * 1.25 + fontsize * 0.7 + 6


def wrap_text(text: str, fontsize: float, width: float, fontname: str = "helv") -> list[str]:
    """Découpe le texte en lignes qui tiennent dans `width` (largeur utile)."""
    out = []
    for para in text.split("\n"):
        words = para.split(" ")
        line = ""
        for w in words:
            cand = (line + " " + w) if line else w
            if line and fitz.get_text_length(cand, fontname=fontname, fontsize=fontsize) > width:
                out.append(line)
                line = w
            else:
                line = cand
        out.append(line)
    return out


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
    fn = {"Helv": "helv", "Cour": "cour", "TiRo": "tiro"}[fname]
    vis = fitz.Rect(pg.rect)  # zone visible
    vis.normalize()
    max_w = max(vis.x1 - 28 - x, fontsize * 4)
    w = width or min(tw, max_w)
    if height:
        h = height
    else:
        inner = w - fontsize * 1.2 - 8
        h = len(wrap_text(text, fontsize, inner / 1.04, fn)) * fontsize * 1.25 + fontsize * 0.7 + 6
    if border and not border_width:
        border_width = 1
    rect = _to_page_rect(pg, [x, y, x + w, y + h])
    annot = pg.add_freetext_annot(
        rect, text, fontsize=fontsize, fontname=fname, text_color=color(color_),
        fill_color=color(fill), align=ALIGN.get(str(align).lower(), 0), rotate=pg.rotation,
        border_width=border_width or 0,
    )
    if border and border_width:
        bc = color(border)
        if bc is not None:
            doc.xref_set_key(annot.xref, "PDUtilBC", "[" + " ".join(f"{v:g}" for v in bc) + "]")
    if opacity is not None:
        annot.set_opacity(float(opacity))
    annot.set_info(title="PDUtil")
    annot.update(text_color=color(color_), fill_color=color(fill))
    _freetext_border(doc, annot)
    return annot.xref


def _freetext_border(doc, annot) -> None:
    """Couleur de bordure d'une zone de texte (MuPDF dessine sinon la bordure couleur du texte)."""
    try:
        kind, val = doc.xref_get_key(annot.xref, "PDUtilBC")
        if kind != "array":
            return
        rgb = val.strip("[] ").split()
        import re
        ap = annot._getAP()
        new = re.sub(rb"^([\d.\-]+ [\d.\-]+ [\d.\-]+) RG", (" ".join(rgb) + " RG").encode(), ap, count=1,
                     flags=re.M)
        if new != ap:
            annot._setAP(new)
    except Exception:  # noqa: BLE001
        pass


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
        pt = textedit.PageText(pg)
        matches = pt.find(text)
        if not matches:
            raise PdfError(f"Texte « {text} » introuvable page {page + 1}.")
        targets = [[r.quad for r in pt.line_rects(m)] for m in matches]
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


FAMILY_ALIASES = {"helv": "sans", "helvetica": "sans", "arial": "sans", "sans": "sans",
                  "times": "serif", "tiro": "serif", "serif": "serif", "cour": "mono", "courier": "mono",
                  "mono": "mono", "calibri": "calibri", "verdana": "verdana", "georgia": "georgia",
                  "tahoma": "tahoma", "segoe": "segoe", "trebuchet": "trebuchet"}


def add_stamp_text(doc, page: int, x, y, text: str, fontsize: float = 12, color_="black",
                   font: str = "helv", rotate: int = 0, bold: bool = False, italic: bool = False,
                   align: str = "left", width: float | None = None) -> dict:
    """Texte écrit directement dans le contenu de la page (pas une annotation).

    Polices Windows complètes (€, œ, —, ✓…). (x, y) = coin haut-gauche de la 1re ligne.
    """
    pg = doc[page]
    fam = FAMILY_ALIASES.get(str(font).lower(), "sans")
    st = textedit.Style(float(fontsize), color(color_) or (0, 0, 0), bool(bold), bool(italic), fam)
    if pg.rotation or rotate:
        # cas rare : texte tourné -> moteur simple
        pg.insert_text(_to_page_point(pg, x, y + fontsize), text, fontsize=fontsize,
                       fontname=textedit.BASE14.get(fam, "helv"), color=st.color,
                       rotate=(rotate + pg.rotation) % 360)
        return {"lines": text.count("\n") + 1}
    lines = text.split("\n")
    if width:
        wrapped = []
        for ln in lines:
            cur = ""
            for w in ln.split(" "):
                cand = (cur + " " + w) if cur else w
                if cur and textedit.text_width(cand, st) > width:
                    wrapped.append(cur)
                    cur = w
                else:
                    cur = cand
            wrapped.append(cur)
        lines = wrapped
    asc = st.font().ascender or 0.9
    base = y + fontsize * asc
    box_w = width or max(textedit.text_width(ln, st) for ln in lines)
    right = x
    for ln in lines:
        lw = textedit.text_width(ln, st)
        a = str(align).lower()
        lx = x + (box_w - lw if a in ("right", "droite") else (box_w - lw) / 2 if a in ("center", "centre") else 0)
        right = max(right, textedit.write_text(pg, lx, base, ln, st))
        base += fontsize * 1.25
    return {"lines": len(lines), "rect": [round(x, 2), round(y, 2), round(max(right, x + box_w), 2),
                                          round(base - fontsize * 1.25 + fontsize * 0.3, 2)]}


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
            is_img = a.type[0] == fitz.PDF_ANNOT_STAMP and a.info.get("subject") == "Image"
            out.append({
                "page": p + 1,
                "id": a.xref,
                "type": a.type[1],
                "type_fr": "image" if is_img else ANNOT_TYPES_FR.get(a.type[1], a.type[1]),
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


TEXT_BOUND = {fitz.PDF_ANNOT_HIGHLIGHT, fitz.PDF_ANNOT_UNDERLINE, fitz.PDF_ANNOT_STRIKE_OUT,
              fitz.PDF_ANNOT_SQUIGGLY, fitz.PDF_ANNOT_CARET}
VERTEX_TYPES = {fitz.PDF_ANNOT_LINE, fitz.PDF_ANNOT_INK, fitz.PDF_ANNOT_POLYGON, fitz.PDF_ANNOT_POLY_LINE}
FIXED_SIZE = {fitz.PDF_ANNOT_TEXT, fitz.PDF_ANNOT_FILE_ATTACHMENT, fitz.PDF_ANNOT_SOUND}


def _annot_or_fail(pg: fitz.Page, xref: int):
    for a in pg.annots() or []:
        if a.xref == xref:
            return a
    raise PdfError(f"Annotation {xref} introuvable page {pg.number + 1}.")


def _recreate(pg: fitz.Page, a, vertices) -> int:
    """Recrée une annotation définie par ses sommets (ligne, dessin, polygone) : vertices en espace page."""
    t = a.type[0]
    colors, border, opacity, info = a.colors, a.border, a.opacity, a.info
    ends = a.line_ends if t == fitz.PDF_ANNOT_LINE else None
    pg.delete_annot(a)
    if t == fitz.PDF_ANNOT_LINE:
        n = pg.add_line_annot(fitz.Point(vertices[0]), fitz.Point(vertices[1]))
        if ends:
            n.set_line_ends(*ends)
    elif t == fitz.PDF_ANNOT_INK:
        n = pg.add_ink_annot([[tuple(p) for p in st] for st in vertices])
    elif t == fitz.PDF_ANNOT_POLYGON:
        n = pg.add_polygon_annot([fitz.Point(p) for p in vertices])
    else:
        n = pg.add_polyline_annot([fitz.Point(p) for p in vertices])
    n.set_colors(stroke=colors.get("stroke"), fill=colors.get("fill"))
    if border and border.get("width"):
        n.set_border(width=border["width"])
    if opacity is not None and 0 <= opacity < 1:
        n.set_opacity(opacity)
    n.set_info(info)
    n.update()
    return n.xref


def transform_annotation(doc, page: int, xref: int, fn) -> int:
    """Applique fn(Point visible) -> Point visible à la géométrie d'une annotation. Renvoie son id."""
    pg = doc[page]
    a = _annot_or_fail(pg, xref)
    t = a.type[0]
    if t in TEXT_BOUND:
        raise PdfError("Cette annotation est liée au texte (surlignage, barré, correction) : elle ne se déplace "
                       "pas. Supprime-la puis refais-la au bon endroit.")
    rm, drm = pg.rotation_matrix, pg.derotation_matrix

    def tp(p):
        return tuple(fn(fitz.Point(p) * rm) * drm)

    if t in VERTEX_TYPES:
        if t == fitz.PDF_ANNOT_INK:
            verts = [[tp(p) for p in st] for st in a.vertices]
        else:
            verts = [tp(p) for p in a.vertices]
        return _recreate(pg, a, verts)
    r = a.rect * rm
    r.normalize()
    if t in FIXED_SIZE:  # icône de note : on ne déplace que le coin
        p0 = fn(r.tl)
        nr = fitz.Rect(p0.x, p0.y, p0.x + r.width, p0.y + r.height)
    else:
        nr = fitz.Rect(fn(r.tl), fn(r.br))
        nr.normalize()
    target = _to_page_rect(pg, nr)
    # MuPDF agrandit le cadre de la marge du trait (/RD) à chaque mise à jour : on la retire d'abord,
    # sinon l'annotation grossit à chaque déplacement.
    try:
        kind, val = doc.xref_get_key(a.xref, "RD")
        if kind == "array":
            l_, t_, r_, b_ = (float(v) for v in val.strip("[]").split())
            if target.width > l_ + r_ + 1 and target.height > t_ + b_ + 1:
                target = fitz.Rect(target.x0 + l_, target.y0 + t_, target.x1 - r_, target.y1 - b_)
    except Exception:  # noqa: BLE001
        pass
    a.set_rect(target)
    a.update()
    if t == fitz.PDF_ANNOT_FREE_TEXT:
        _freetext_border(doc, a)
    return a.xref


def move_annotation(doc, page: int, xref: int, dx: float, dy: float) -> int:
    """Déplace une annotation de (dx, dy) points (espace visible). Renvoie son (nouvel) identifiant."""
    return transform_annotation(doc, page, xref, lambda p: fitz.Point(p.x + dx, p.y + dy))


def resize_annotation(doc, page: int, xref: int, rect: Sequence[float]) -> int:
    """Redimensionne une annotation pour qu'elle occupe `rect` (espace visible). Un dessin, un polygone ou une
    ligne sont mis à l'échelle. Renvoie son (nouvel) identifiant."""
    pg = doc[page]
    a = _annot_or_fail(pg, xref)
    old = a.rect * pg.rotation_matrix
    old.normalize()
    new = fitz.Rect(rect)
    new.normalize()
    if new.width < 2 or new.height < 2:
        raise PdfError("Taille trop petite.")
    sx = new.width / old.width if old.width > 0.01 else 1
    sy = new.height / old.height if old.height > 0.01 else 1
    return transform_annotation(doc, page, xref,
                                lambda p: fitz.Point(new.x0 + (p.x - old.x0) * sx, new.y0 + (p.y - old.y0) * sy))


def set_line_points(doc, page: int, xref: int, x1: float, y1: float, x2: float, y2: float) -> int:
    """Change les extrémités d'une ligne ou d'une flèche (espace visible). Renvoie son nouvel identifiant."""
    pg = doc[page]
    a = _annot_or_fail(pg, xref)
    if a.type[0] != fitz.PDF_ANNOT_LINE:
        raise PdfError("Cette annotation n'est pas une ligne ni une flèche.")
    return _recreate(pg, a, [tuple(_to_page_point(pg, x1, y1)), tuple(_to_page_point(pg, x2, y2))])


def line_points(doc, page: int, xref: int) -> list[float] | None:
    """[x1, y1, x2, y2] (espace visible) d'une ligne / flèche, sinon None."""
    pg = doc[page]
    a = _annot_or_fail(pg, xref)
    if a.type[0] != fitz.PDF_ANNOT_LINE:
        return None
    p, q = (fitz.Point(v) * pg.rotation_matrix for v in a.vertices[:2])
    return [round(p.x, 2), round(p.y, 2), round(q.x, 2), round(q.y, 2)]


_UNSET = object()


def set_annotation_style(doc, page: int, xref: int, color_=_UNSET, fill=_UNSET, width=None, opacity=None) -> int:
    """Change la couleur (trait ou texte), le remplissage ("none" = transparent), l'épaisseur ou l'opacité."""
    pg = doc[page]
    a = _annot_or_fail(pg, xref)
    t = a.type[0]
    if t == fitz.PDF_ANNOT_FREE_TEXT:
        kw = {}
        if color_ is not _UNSET and color_ is not None:
            kw["text_color"] = color(color_)
        if fill is not _UNSET:
            kw["fill_color"] = color(fill)
        if width is not None:
            a.set_border(width=float(width))
        if opacity is not None:
            a.set_opacity(float(opacity))
        a.update(**kw)
        _freetext_border(doc, a)
        return a.xref
    stroke = a.colors.get("stroke")
    fl = a.colors.get("fill")
    if color_ is not _UNSET and color_ is not None:
        stroke = color(color_)
        if t == fitz.PDF_ANNOT_LINE and fl:  # pointes de flèche pleines
            fl = stroke
    if fill is not _UNSET and t in (fitz.PDF_ANNOT_SQUARE, fitz.PDF_ANNOT_CIRCLE, fitz.PDF_ANNOT_POLYGON):
        fl = color(fill)
    a.set_colors(stroke=stroke, fill=fl if fl else [])
    if width is not None and t not in TEXT_BOUND:
        a.set_border(width=float(width))
    if opacity is not None:
        a.set_opacity(float(opacity))
    a.update()
    return a.xref


def duplicate_annotation(doc, page: int, xref: int, to_page: int | None = None, dx: float | None = None,
                         dy: float | None = None) -> int:
    """Copie une annotation : sur la même page (décalée de 14 pt par défaut) ou sur to_page (même endroit par
    défaut), puis décalée de (dx, dy)."""
    src_pg = doc[page]
    a = _annot_or_fail(src_pg, xref)
    if a.type[0] in TEXT_BOUND:
        raise PdfError("Les annotations liées au texte (surlignage, barré, corrections) ne se dupliquent pas.")
    target = page if to_page is None else to_page
    if doc[target].rotation != src_pg.rotation:
        raise PdfError("Copie impossible entre deux pages d'orientation différente.")
    new = doc.get_new_xref()
    doc.update_object(new, doc.xref_object(xref, compressed=False))
    for key in ("Popup", "NM", "IRT", "Parent", "AP"):
        doc.xref_set_key(new, key, "null")
    # copie profonde des apparences (sinon les deux annotations partageraient le même dessin)
    for state in ("N", "D", "R"):
        t, v = doc.xref_get_key(xref, f"AP/{state}")
        if t != "xref":
            continue
        s = int(v.split()[0])
        ns = doc.get_new_xref()
        doc.update_object(ns, doc.xref_object(s, compressed=False))
        for k in ("Filter", "DecodeParms", "Length"):
            doc.xref_set_key(ns, k, "null")
        doc.update_stream(ns, doc.xref_stream(s), compress=True)
        doc.xref_set_key(new, f"AP/{state}", f"{ns} 0 R")
    tpg = doc[target]
    doc.xref_set_key(new, "P", f"{tpg.xref} 0 R")
    t, v = doc.xref_get_key(tpg.xref, "Annots")
    if t == "xref":
        arr_x = int(v.split()[0])
        arr = doc.xref_object(arr_x, compressed=True).strip()
        doc.update_object(arr_x, arr[:-1].rstrip() + f" {new} 0 R]")
    elif t == "array":
        doc.xref_set_key(tpg.xref, "Annots", v[:-1].rstrip() + f" {new} 0 R]")
    else:
        doc.xref_set_key(tpg.xref, "Annots", f"[{new} 0 R]")
    # MuPDF garde la page chargée tant qu'un objet Python la référence : on lâche nos références
    # pour que la liste d'annotations soit relue avec la copie.
    del a, src_pg, tpg
    import gc
    gc.collect()
    same = to_page is None or to_page == page
    dx = (14 if same else 0) if dx is None else dx
    dy = (14 if same else 0) if dy is None else dy
    if dx or dy:
        return move_annotation(doc, target, new, dx, dy)
    # force la (re)génération de l'apparence sur la page cible
    if new not in [x.xref for x in doc[target].annots() or []]:
        raise PdfError("Copie impossible : la page est en cours d'utilisation. Réessaie.")
    return new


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
            w, _ = text_box_size(text, fs)
            r = a.rect * pg.rotation_matrix
            r.normalize()
            vis = fitz.Rect(pg.rect)
            vis.normalize()
            max_w = max(vis.x1 - 28 - r.x0, fs * 4)
            new_w = min(max(w, r.width), max_w)
            inner = new_w - fs * 1.2 - 8
            h = len(wrap_text(text, fs, inner / 1.04)) * fs * 1.25 + fs * 0.7 + 6
            new = fitz.Rect(r.x0, r.y0, r.x0 + new_w, r.y0 + max(h, r.height if new_w == r.width else h))
            a.set_rect(_to_page_rect(pg, new))
        a.set_info(content=text)
        a.update()
        if a.type[0] == fitz.PDF_ANNOT_FREE_TEXT:
            _freetext_border(doc, a)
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

    delete / replace / comment : cible = `words` (mots PyMuPDF, sélection de l'appli), ou `text`
    (n-ième occurrence, au caractère près, accents/casse ignorés, peut couvrir plusieurs lignes),
    ou le texte dans `rect`. insert : au point (x, y) ou juste après `after_text`.
    """
    if kind not in REVIEW_KINDS:
        raise PdfError(f"Type de correction inconnu : {kind} (delete, replace, insert, comment)")
    pg = doc[page]
    style, col, _ = REVIEW_KINDS[kind]
    if kind == "insert":
        if after_text:
            pt_ = textedit.PageText(pg)
            hits = pt_.find(after_text)
            if len(hits) < occurrence:
                raise PdfError(f"Texte « {after_text} » introuvable page {page + 1}.")
            last = pt_.chars[hits[occurrence - 1][-1]].bbox
            pt = fitz.Point(last.x1, (last.y0 + last.y1) / 2)
        elif point is not None:
            pt = _to_page_point(pg, *point)
        else:
            raise PdfError("Pour une insertion, indique x/y ou after_text.")
        # le signe ^ (20 x 14 pt) est centré sur le point d'insertion
        a = pg.add_caret_annot(fitz.Point(pt.x - 9, pt.y - 6.5))
        a.set_colors(stroke=color(col))
        a.set_info(content=replacement or comment or "", subject=_review_subject(kind), title=author)
        a.update()
        return a.xref
    if words is not None:
        rects = _line_rects(words)
    elif text:
        pt_ = textedit.PageText(pg)
        hits = pt_.find(text)
        if len(hits) < occurrence:
            raise PdfError(f"Texte « {text} » introuvable page {page + 1}"
                           + (f" ({len(hits)} occurrence(s))." if hits else "."))
        rects = pt_.line_rects(hits[occurrence - 1])
    elif rect is not None:
        rects = _line_rects(select_words(doc, page, rect))
    else:
        raise PdfError("Indique le texte visé (text) ou une zone (rect).")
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


def _mark_chars(pt: "textedit.PageText", a) -> list[int]:
    """Caractères exacts couverts par une marque (barré / surlignage)."""
    return pt.chars_in(_annot_quads(a), tol=0.6)


def review_marks(doc, pages: Iterable[int] | None = None, status: str | None = None) -> list[dict]:
    out = []
    for p in pages if pages is not None else range(doc.page_count):
        pg = doc[p]
        pt = None
        for a in pg.annots() or []:
            parsed = _parse_subject(a.info.get("subject", ""))
            if not parsed:
                continue
            kind, st = parsed
            if status and status != "all" and st != status:
                continue
            if pt is None:
                pt = textedit.PageText(pg)
            r = a.rect * pg.rotation_matrix
            r.normalize()
            item = {"page": p + 1, "id": a.xref, "kind": kind, "kind_fr": REVIEW_KINDS[kind][2], "status": st,
                    "status_fr": STATUS_FR[st], "author": a.info.get("title", ""), "rect": _rect_list(r)}
            if kind == "insert":
                c = fitz.Point((a.rect.x0 + a.rect.x1) / 2, (a.rect.y0 + a.rect.y1) / 2)
                idx = pt.insertion_index(c)
                line = pt.chars[min(max(idx, 1), len(pt.chars)) - 1].line if pt.chars else None
                before = [i for i in range(max(0, idx - 60), idx) if pt.chars[i].line == line]
                after = [i for i in range(idx, min(len(pt.chars), idx + 60)) if pt.chars[i].line == line]
                b_words = pt.text_of(before).split(" ")[-6:]
                a_words = pt.text_of(after).split(" ")[:6]
                item["context"] = (" ".join(b_words) + " ^ " + " ".join(a_words)).strip()
                item["insert_text"] = a.info.get("content", "")
            else:
                item["text"] = pt.text_of(_mark_chars(pt, a))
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


def apply_review_mark(doc, page: int, xref: int, reflow: str = "auto") -> dict:
    """Applique une marque : suppression, remplacement ou insertion réelle dans le texte du PDF.

    Le nouveau texte reprend le style d'origine (taille, couleur, gras/italique, famille). S'il ne tient pas
    à sa place, la fin du paragraphe est recomposée (les lignes suivantes se décalent) ; le résultat
    signale un éventuel débordement ou le blanc laissé en fin de paragraphe.
    reflow : auto | always | never. La marque est retirée du PDF une fois appliquée.
    """
    if reflow not in ("auto", "always", "never"):
        raise PdfError("reflow : auto, always ou never.")
    pg = doc[page]
    a = _find_annot(pg, xref)
    parsed = _parse_subject(a.info.get("subject", "")) if a else None
    if not parsed:
        raise PdfError(f"Marque de correction {xref} introuvable page {page + 1}.")
    kind = parsed[0]
    if kind == "comment":
        set_review_status(doc, page, xref, "done")
        return {"applied": False, "note": "Commentaire : rien à modifier dans le texte, marqué comme traité."}
    pt = textedit.PageText(pg)
    content = a.info.get("content", "")
    if kind == "insert":
        if not content.strip():
            raise PdfError("Cette insertion n'a pas de texte.")
        c = fitz.Point((a.rect.x0 + a.rect.x1) / 2, (a.rect.y0 + a.rect.y1) / 2)
        idx = pt.insertion_index(c)
        if idx < 0:
            raise PdfError("Aucun texte autour de la marque d'insertion.")
        new = textedit.insertion_text(pt, idx, content)
        pg.delete_annot(a)
        pt = textedit.PageText(pg)
        res = textedit.edit(doc, page, idx, idx, new, reflow=reflow, pt=pt)
        return {"applied": True, **res}
    idx = _mark_chars(pt, a)
    if not idx:
        raise PdfError("Le texte visé par cette marque est introuvable.")
    replacement = content if kind == "replace" else ""
    start, end = idx[0], idx[-1] + 1
    if kind == "delete":
        # on emporte un espace pour ne pas laisser « mot  mot »
        C = pt.chars
        if end < len(C) and C[end].c == " " and C[end].line == C[end - 1].line and start > 0 \
                and C[start - 1].c == " ":
            end += 1
        # « euros, charges comprises. » -> « euros. » (pas de virgule orpheline avant la ponctuation)
        j = end
        while j < len(C) and C[j].c == " ":
            j += 1
        k = start - 1
        while k >= 0 and C[k].c == " ":
            k -= 1
        if j < len(C) and C[j].c in ".,;:!?)" and k >= 0 and C[k].c in ",;:":
            start, end = k, j
    pg.delete_annot(a)
    pt = textedit.PageText(pg)
    res = textedit.edit(doc, page, start, end, replacement, reflow=reflow, pt=pt)
    return {"applied": True, **res}


def review_order(doc, page: int) -> dict[int, int]:
    """id de marque -> index du premier caractère visé (ordre de lecture)."""
    pg = doc[page]
    pt = textedit.PageText(pg)
    out = {}
    for a in pg.annots() or []:
        parsed = _parse_subject(a.info.get("subject", ""))
        if not parsed:
            continue
        if parsed[0] == "insert":
            c = fitz.Point((a.rect.x0 + a.rect.x1) / 2, (a.rect.y0 + a.rect.y1) / 2)
            out[a.xref] = pt.insertion_index(c)
        else:
            idx = _mark_chars(pt, a)
            out[a.xref] = idx[0] if idx else -1
    return out


def replace_text(doc, pages: Iterable[int], find: str, replace: str, occurrence: int | None = None,
                 reflow: str = "auto") -> list[dict]:
    """Rechercher / remplacer dans le texte du document (style d'origine conservé).
    occurrence : None = toutes, sinon la n-ième occurrence dans les pages indiquées."""
    out: list[dict] = []
    count = 0
    contains = textedit.PageText.norm_query(find) in textedit.PageText.norm_query(replace)
    for p in pages:
        pg = doc[p]
        if occurrence is not None:
            hits = textedit.PageText(pg).find(find)
            if count + len(hits) >= occurrence:
                m = hits[occurrence - count - 1]
                pt = textedit.PageText(pg)
                return [{"page": p + 1, **textedit.edit(doc, p, m[0], m[-1] + 1, replace, reflow=reflow, pt=pt)}]
            count += len(hits)
            continue
        skip = 0
        for _ in range(1000):
            pt = textedit.PageText(pg)
            hits = pt.find(find)
            if len(hits) <= skip:
                break
            m = hits[skip]
            out.append({"page": p + 1, **textedit.edit(doc, p, m[0], m[-1] + 1, replace, reflow=reflow, pt=pt)})
            if contains:
                skip += 1
    return out


def clear_review(doc, pages: Iterable[int], status: str = "done") -> int:
    """Retire les marques de correction (status : done, rejected, open ou all)."""
    n = 0
    for p in pages:
        pg = doc[p]
        for a in list(pg.annots() or []):
            parsed = _parse_subject(a.info.get("subject", ""))
            if parsed and (status == "all" or parsed[1] == status or
                           (status == "closed" and parsed[1] in ("done", "rejected"))):
                pg.delete_annot(a)
                n += 1
    return n
