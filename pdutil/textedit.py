"""Édition du texte existant d'une page PDF : recherche exacte, suppression, remplacement, insertion.

Principes :
- on travaille au caractère près (rawdict) : « R34 » ne touche pas le « ×2 » qui suit ;
- la recherche ignore la casse, les accents et les retours à la ligne ;
- le nouveau texte reprend le style du texte d'origine (taille, couleur, gras, italique, famille),
  écrit avec une police Windows équivalente qui contient €, œ, —… (repli Segoe UI Symbol pour ✓…) ;
- si le nouveau texte tient à la place de l'ancien, seule cette zone change ; sinon (ou si un grand
  blanc resterait au milieu d'une ligne) la fin du paragraphe est recomposée : les lignes suivantes
  remontent ou descendent. Ce qui est en dessous du paragraphe ne bouge pas : on le signale.
"""
from __future__ import annotations

import os
import re
import statistics
import unicodedata
from dataclasses import dataclass, field

import pymupdf as fitz

FONT_DIR = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")

# famille -> (normal, gras, italique, gras italique)
FAMILIES = {
    "sans": ("arial", "arialbd", "ariali", "arialbi"),
    "serif": ("times", "timesbd", "timesi", "timesbi"),
    "mono": ("cour", "courbd", "couri", "courbi"),
    "calibri": ("calibri", "calibrib", "calibrii", "calibriz"),
    "verdana": ("verdana", "verdanab", "verdanai", "verdanaz"),
    "georgia": ("georgia", "georgiab", "georgiai", "georgiaz"),
    "tahoma": ("tahoma", "tahomabd", "tahoma", "tahomabd"),
    "segoe": ("segoeui", "segoeuib", "segoeuii", "segoeuiz"),
    "trebuchet": ("trebuc", "trebucbd", "trebucit", "trebucbi"),
}
FALLBACKS = ("seguisym", "segoeui", "arial", "seguiemj")
BASE14 = {"sans": "helv", "serif": "tiro", "mono": "cour"}

_font_cache: dict[str, fitz.Font] = {}


def _load_font(key: str) -> fitz.Font | None:
    if key in _font_cache:
        return _font_cache[key]
    f = None
    path = os.path.join(FONT_DIR, key + ".ttf")
    try:
        if os.path.exists(path):
            f = fitz.Font(fontfile=path)
        elif key in BASE14.values():
            f = fitz.Font(key)
    except Exception:  # noqa: BLE001
        f = None
    _font_cache[key] = f
    return f


def family_of(fontname: str, flags: int = 0) -> str:
    n = (fontname or "").lower()
    n = n.split("+", 1)[-1]
    for fam in ("calibri", "verdana", "georgia", "tahoma", "segoe", "trebuchet"):
        if fam in n:
            return fam
    if flags & 8 or any(k in n for k in ("courier", "mono", "consol", "cour")):
        return "mono"
    if flags & 4 or any(k in n for k in ("times", "serif", "roman", "garamond", "cambria", "georgia", "tiro",
                                         "minion", "palatino", "book")):
        if "sans" not in n:
            return "serif"
    return "sans"


@dataclass(frozen=True)
class Style:
    size: float = 11.0
    color: tuple = (0, 0, 0)
    bold: bool = False
    italic: bool = False
    family: str = "sans"

    def font(self) -> fitz.Font:
        files = FAMILIES.get(self.family, FAMILIES["sans"])
        key = files[(1 if self.bold else 0) + (2 if self.italic else 0)]
        f = _load_font(key) or _load_font(files[0]) or _load_font(FAMILIES["sans"][0])
        if f is None:  # hors Windows : polices de base
            f = _load_font(BASE14.get(self.family, "helv")) or fitz.Font("helv")
        return f

    def describe(self) -> str:
        parts = [f"{self.size:g} pt", self.family]
        if self.bold:
            parts.append("gras")
        if self.italic:
            parts.append("italique")
        return ", ".join(parts)


def style_from_span(span: dict) -> Style:
    c = span.get("color", 0) or 0
    rgb = (((c >> 16) & 255) / 255, ((c >> 8) & 255) / 255, (c & 255) / 255)
    name = (span.get("font") or "").lower()
    flags = span.get("flags", 0)
    bold = bool(flags & 16) or any(k in name for k in ("bold", "black", "heavy", "semibold", "demi"))
    italic = bool(flags & 2) or "italic" in name or "oblique" in name
    return Style(round(span.get("size", 11), 2), rgb, bold, italic, family_of(name, flags))


# --------------------------------------------------------------------------- mesure / écriture
def _segments(text: str, style: Style):
    """Découpe le texte en segments (police, texte) avec repli pour les glyphes absents."""
    main = style.font()
    segs: list[list] = []
    for ch in text:
        f = main
        if ch not in " \t" and not main.has_glyph(ord(ch)):
            for fb in FALLBACKS:
                ff = _load_font(fb)
                if ff is not None and ff.has_glyph(ord(ch)):
                    f = ff
                    break
        if segs and segs[-1][0] is f:
            segs[-1][1] += ch
        else:
            segs.append([f, ch])
    return segs


def text_width(text: str, style: Style) -> float:
    return sum(f.text_length(t, fontsize=style.size) for f, t in _segments(text, style))


def prepare(pg: fitz.Page) -> None:
    """Isole le contenu existant (q … Q) : sinon une transformation laissée active par la page
    retournerait / décalerait le texte ajouté."""
    try:
        if not pg.is_wrapped:
            pg.wrap_contents()
    except Exception:  # noqa: BLE001
        pass


def write_text(pg: fitz.Page, x: float, baseline: float, text: str, style: Style) -> float:
    """Écrit `text` (coordonnées non tournées de la page). Renvoie le x de fin."""
    if not text:
        return x
    prepare(pg)
    tw = fitz.TextWriter(pg.rect, color=style.color)
    pos = fitz.Point(x, baseline)
    for f, t in _segments(text, style):
        _, pos = tw.append(pos, t, font=f, fontsize=style.size)
    tw.write_text(pg)
    return pos.x


# --------------------------------------------------------------------------- caractères de la page
@dataclass
class Char:
    c: str
    bbox: fitz.Rect
    origin: fitz.Point
    style: Style
    line: int  # index de ligne (global à la page)


@dataclass
class Line:
    index: int
    block: int
    chars: list[int] = field(default_factory=list)
    bbox: fitz.Rect = field(default_factory=fitz.Rect)
    baseline: float = 0.0
    size: float = 11.0


class PageText:
    def __init__(self, pg: fitz.Page):
        self.pg = pg
        self.chars: list[Char] = []
        self.lines: list[Line] = []
        raw = pg.get_text("rawdict", sort=True, flags=fitz.TEXT_PRESERVE_WHITESPACE
                          | fitz.TEXT_PRESERVE_LIGATURES | fitz.TEXT_MEDIABOX_CLIP)
        # 1) lignes brutes
        rlines = []
        for bi, b in enumerate(raw.get("blocks", [])):
            for ln in b.get("lines", []):
                d = ln.get("dir", (1, 0))
                if abs(d[1]) > 0.01 or d[0] < 0:
                    continue  # texte non horizontal : ignoré
                chars = []
                for sp in ln.get("spans", []):
                    st = style_from_span(sp)
                    for ch in sp.get("chars", []):
                        chars.append((ch["c"], fitz.Rect(ch["bbox"]), fitz.Point(ch["origin"]), st))
                if not any(c[0].strip() for c in chars):
                    continue
                size = max(c[3].size for c in chars)
                rlines.append({"block": bi, "chars": chars, "bbox": fitz.Rect(ln["bbox"]),
                               "base": chars[0][2].y, "size": size})
        # 2) fusion des morceaux d'une même ligne visuelle (texte réécrit, styles éclatés en blocs…)
        used = [False] * len(rlines)
        visual = []
        for k, r in enumerate(rlines):
            if used[k]:
                continue
            group = [r]
            used[k] = True
            changed = True
            while changed:
                changed = False
                for m, o in enumerate(rlines):
                    if used[m]:
                        continue
                    for g in group:
                        tol = 0.35 * max(g["size"], o["size"])
                        hgap = max(o["bbox"].x0 - g["bbox"].x1, g["bbox"].x0 - o["bbox"].x1)
                        if abs(o["base"] - g["base"]) <= tol and hgap <= 2.2 * max(g["size"], o["size"]):
                            group.append(o)
                            used[m] = True
                            changed = True
                            break
            group.sort(key=lambda g: g["bbox"].x0)
            visual.append(group)
        # 3) ordre de lecture : rang du bloc (tri haut->bas, gauche->droite), puis ligne de base
        visual.sort(key=lambda g: (min(x["block"] for x in g), g[0]["base"]))
        # les morceaux fusionnés gardent l'ordre vertical : on re-trie par bloc puis y en tenant compte
        # des lignes réécrites (nouveaux blocs) placées entre des lignes existantes
        visual = self._reading_order(visual)
        for group in visual:
            L = Line(len(self.lines), min(x["block"] for x in group))
            bbox = fitz.Rect(group[0]["bbox"])
            prev_x1 = None
            for g in group:
                bbox |= g["bbox"]
                for c, r, o, st in g["chars"]:
                    if prev_x1 is not None and g is not group[0] and c.strip() and L.chars:
                        last = self.chars[L.chars[-1]]
                        if not last.c.isspace() and r.x0 - last.bbox.x1 > 0.2 * st.size:
                            L.chars.append(len(self.chars))
                            self.chars.append(Char(" ", fitz.Rect(last.bbox.x1, r.y0, r.x0, r.y1),
                                                   fitz.Point(last.bbox.x1, o.y), st, L.index))
                    L.chars.append(len(self.chars))
                    self.chars.append(Char(c, r, o, st, L.index))
                    prev_x1 = r.x1
            L.bbox = bbox
            L.baseline = group[0]["base"]
            L.size = max(g["size"] for g in group)
            self.lines.append(L)
        self._norm, self._map = self._build_norm()

    @staticmethod
    def _reading_order(visual):
        """Colonnes approximatives : une ligne suit la précédente si elle est en dessous et se chevauche
        horizontalement ; sinon ordre par bloc. Suffisant pour du texte courant et des devis."""
        def key(g):
            x0 = min(x["bbox"].x0 for x in g)
            return (g[0]["base"], x0)
        # regroupe par « bande verticale » de blocs : on garde l'ordre des blocs d'origine pour les
        # colonnes, mais les lignes d'un même ensemble aligné sont triées par y
        out, pending = [], list(visual)
        while pending:
            first = pending.pop(0)
            col = [first]
            x0 = min(x["bbox"].x0 for x in first)
            x1 = max(x["bbox"].x1 for x in first)
            rest = []
            for g in pending:
                gx0 = min(x["bbox"].x0 for x in g)
                gx1 = max(x["bbox"].x1 for x in g)
                if min(x1, gx1) - max(x0, gx0) > 0.3 * min(x1 - x0, gx1 - gx0):
                    col.append(g)
                    x0, x1 = min(x0, gx0), max(x1, gx1)
                else:
                    rest.append(g)
            col.sort(key=key)
            out += col
            pending = rest
        return out

    # ---- recherche
    @staticmethod
    def norm_char(c: str) -> str:
        d = unicodedata.normalize("NFKD", c)
        d = "".join(ch for ch in d if not unicodedata.combining(ch))
        d = d.lower().replace("’", "'").replace("‘", "'").replace("œ", "oe").replace("æ", "ae")
        d = d.replace("\u00a0", " ").replace("\u202f", " ")
        return d

    def _build_norm(self):
        out: list[str] = []
        mp: list[int] = []  # position normalisée -> index de caractère (-1 = espace virtuel)
        last_line = None
        for i, ch in enumerate(self.chars):
            if last_line is not None and ch.line != last_line:
                if out and out[-1] != " ":
                    out.append(" ")
                    mp.append(-1)
            last_line = ch.line
            n = self.norm_char(ch.c)
            if not n:
                continue
            if n.isspace():
                if out and out[-1] == " ":
                    continue
                n = " "
            for k in n:
                out.append(k)
                mp.append(i)
        return "".join(out), mp

    @classmethod
    def norm_query(cls, q: str) -> str:
        s = "".join(cls.norm_char(c) for c in q)
        return re.sub(r"\s+", " ", s).strip()

    def find(self, query: str) -> list[list[int]]:
        """Occurrences (listes d'index de caractères) — casse, accents et retours à la ligne ignorés."""
        q = self.norm_query(query)
        if not q:
            return []
        res, start = [], 0
        while True:
            k = self._norm.find(q, start)
            if k < 0:
                break
            idx = sorted({self._map[j] for j in range(k, k + len(q)) if self._map[j] >= 0})
            if idx:
                res.append(list(range(idx[0], idx[-1] + 1)))
            start = k + 1
        return res

    # ---- géométrie
    def line_rects(self, idx: list[int]) -> list[fitz.Rect]:
        rects: dict[int, fitz.Rect] = {}
        for i in idx:
            ch = self.chars[i]
            if not ch.c.strip() or ch.bbox.is_empty:
                continue
            rects[ch.line] = rects[ch.line] | ch.bbox if ch.line in rects else fitz.Rect(ch.bbox)
        return [rects[k] for k in sorted(rects)]

    def chars_in(self, rects: list[fitz.Rect], tol: float = 1.0) -> list[int]:
        out = []
        for i, ch in enumerate(self.chars):
            if ch.bbox.is_empty:
                continue
            c = fitz.Point((ch.bbox.x0 + ch.bbox.x1) / 2, (ch.bbox.y0 + ch.bbox.y1) / 2)
            for r in rects:
                if fitz.Rect(r.x0 - tol, r.y0 - tol * 2, r.x1 + tol, r.y1 + tol * 2).contains(c):
                    out.append(i)
                    break
        if not out:
            return out
        # plage continue (espaces compris) entre le premier et le dernier caractère touché
        return list(range(out[0], out[-1] + 1)) if self._contiguous_ok(out) else out

    def _contiguous_ok(self, idx):
        lines = {self.chars[i].line for i in idx}
        return len(lines) <= 50

    def text_of(self, idx: list[int]) -> str:
        out, last = [], None
        for i in idx:
            ch = self.chars[i]
            if last is not None and ch.line != last and out and not out[-1].isspace():
                out.append(" ")
            out.append(ch.c)
            last = ch.line
        return re.sub(r"[ \u00a0]{2,}", " ", "".join(out)).strip()

    def insertion_index(self, pt: fitz.Point) -> int:
        """Index de caractère où insérer, pour un point (signe ^) sur une ligne."""
        best, bd = None, 1e9
        for L in self.lines:
            r = L.bbox
            dy = 0 if r.y0 - 3 <= pt.y <= r.y1 + 3 else min(abs(pt.y - r.y0), abs(pt.y - r.y1))
            if dy < bd:
                best, bd = L, dy
        if best is None:
            return -1
        for i in best.chars:
            b = self.chars[i].bbox
            if (b.x0 + b.x1) / 2 >= pt.x:
                return i
        return best.chars[-1] + 1

    # ---- paragraphe
    def paragraph(self, line_idx: int) -> list[int]:
        """Lignes du paragraphe qui contient `line_idx` : lignes consécutives, alignées, rapprochées,
        de même taille de texte."""
        def linked(a: Line, b: Line) -> bool:
            gap = b.bbox.y0 - a.bbox.y1
            pitch_ok = 0 < b.baseline - a.baseline <= 1.9 * max(a.size, b.size)
            return (pitch_ok and gap <= 0.8 * a.size and abs(b.size - a.size) <= max(1.5, 0.2 * a.size)
                    and b.bbox.x0 < a.bbox.x1 and b.bbox.x1 > a.bbox.x0)
        para = [line_idx]
        i = line_idx
        while i > 0 and linked(self.lines[i - 1], self.lines[i]) and \
                abs(self.lines[i - 1].bbox.x0 - self.lines[i].bbox.x0) <= 3 * self.lines[i].size:
            i -= 1
            para.insert(0, i)
        i = line_idx
        while i + 1 < len(self.lines) and linked(self.lines[i], self.lines[i + 1]):
            left = min(self.lines[k].bbox.x0 for k in para)
            if abs(self.lines[i + 1].bbox.x0 - left) > 3 * self.lines[i].size:
                break
            i += 1
            para.append(i)
        return para


# --------------------------------------------------------------------------- suppression sûre
def _remove_chars(doc, page: int, pt: PageText, idx: list[int], allow_mask: bool = True) -> str | None:
    """Retire les caractères `idx` : vraie suppression si elle ne décale rien, sinon masquage
    (ou None si allow_mask=False)."""
    pg = doc[page]
    rects = []
    for r in pt.line_rects(idx):
        h = r.height
        rects.append(fitz.Rect(r.x0 + 0.4, r.y0 + h * 0.25, r.x1 - 0.4, r.y1 - h * 0.25))
    if not rects:
        return "rien"
    target = set(idx)
    keep = [(ch.c, round(ch.bbox.x0, 1), round(ch.bbox.y0, 1)) for i, ch in enumerate(pt.chars)
            if i not in target and ch.c.strip()]
    gone = [(ch.c, round(ch.bbox.x0, 1), round(ch.bbox.y0, 1)) for i, ch in enumerate(pt.chars)
            if i in target and ch.c.strip()]
    ok = False
    tmp = fitz.open()
    try:
        tmp.insert_pdf(doc, from_page=page, to_page=page, annots=False)
        tp = tmp[0]
        for r in rects:
            tp.add_redact_annot(r, fill=False, cross_out=False)
        tp.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=fitz.PDF_REDACT_LINE_ART_NONE)
        after = PageText(tp)
        have = {}
        for ch in after.chars:
            if ch.c.strip():
                k = (ch.c, round(ch.bbox.x0, 1), round(ch.bbox.y0, 1))
                have[k] = have.get(k, 0) + 1
        ok = all(have.get(k, 0) > 0 for k in keep) and not any(have.get(k, 0) for k in gone)
    except Exception:  # noqa: BLE001
        ok = False
    finally:
        tmp.close()
    if ok:
        for r in rects:
            pg.add_redact_annot(r, fill=False, cross_out=False)
        pg.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=fitz.PDF_REDACT_LINE_ART_NONE)
        return "suppression"
    if not allow_mask:
        return None
    for r in pt.line_rects(idx):
        bg = _background(pg, r)
        pg.draw_rect(fitz.Rect(r.x0 - 0.3, r.y0, r.x1 + 0.3, r.y1), color=None, fill=bg, overlay=True)
    return "masquage"


def _background(pg, rect: fitz.Rect) -> tuple:
    try:
        r = fitz.Rect(rect.x0 - 2, rect.y0 - 2, rect.x1 + 2, rect.y1 + 2) & pg.rect
        pix = pg.get_pixmap(clip=r, dpi=36, alpha=False, annots=False)
        counts: dict[tuple, int] = {}
        n, data = pix.n, pix.samples
        for i in range(0, len(data) - n + 1, n):
            k = tuple(data[i:i + 3])
            counts[k] = counts.get(k, 0) + 1
        return tuple(v / 255 for v in max(counts, key=counts.get))
    except Exception:  # noqa: BLE001
        return (1, 1, 1)


def _has_content(pg: fitz.Page, pt: PageText, region: fitz.Rect, exclude_lines: set[int]) -> bool:
    if region.is_empty:
        return False
    for L in pt.lines:
        if L.index not in exclude_lines and L.bbox.intersects(region):
            return True
    try:
        for im in pg.get_image_info():
            if fitz.Rect(im["bbox"]).intersects(region):
                return True
        for d in pg.get_drawings():
            r = fitz.Rect(d["rect"])
            if r.intersects(region) and r.width * r.height < pg.rect.width * pg.rect.height * 0.5:
                return True
    except Exception:  # noqa: BLE001
        pass
    return False


def _vis(pg, r: fitz.Rect) -> list[float]:
    v = r * pg.rotation_matrix
    v.normalize()
    return [round(v.x0, 1), round(v.y0, 1), round(v.x1, 1), round(v.y1, 1)]


# --------------------------------------------------------------------------- édition
def edit(doc, page: int, start: int, end: int, new_text: str = "", style: Style | None = None,
         reflow: str = "auto", pt: PageText | None = None) -> dict:
    """Remplace les caractères [start, end) par `new_text` (insertion si start == end).

    reflow : auto (recompose la fin du paragraphe si nécessaire), always, never.
    """
    pg = doc[page]
    pt = pt or PageText(pg)
    C = pt.chars
    if not C:
        raise ValueError("Aucun texte sur cette page.")
    start = max(0, min(start, len(C)))
    end = max(start, min(end, len(C)))
    eol_insert = start == end and start > 0 and (start >= len(C) or C[start].line != C[start - 1].line)
    if eol_insert:
        anchor = C[start - 1]
        x_start = anchor.bbox.x1
    else:
        anchor = C[start]
        x_start = anchor.bbox.x0
    baseline = anchor.origin.y
    if style is None:
        ref = C[start] if start < end else (C[start - 1] if start > 0 and C[start - 1].c.strip() else anchor)
        style = ref.style
    removed = pt.text_of(list(range(start, end))) if end > start else ""
    first_line = pt.lines[anchor.line]
    para = pt.paragraph(first_line.index)
    para_lines = [pt.lines[i] for i in para]
    para_right = max(l.bbox.x1 for l in para_lines)
    single = len(para_lines) == 1
    if single:
        margin = max(first_line.bbox.x0 - pg.rect.x0, 28)
        para_right = max(para_right, pg.rect.x1 - margin)

    # ---------- tentative « sur place »
    end_line = C[end - 1].line if end > start else anchor.line
    same_line = end_line == anchor.line
    nxt_same = end < len(C) and C[end].line == anchor.line
    right_limit = C[end].bbox.x0 if nxt_same else para_right
    new_w = text_width(new_text, style)
    removed_w = (C[end - 1].bbox.x1 - C[start].bbox.x0) if end > start else 0
    space_w = text_width(" ", style)
    following = nxt_same or (anchor.line != para[-1])
    gap = (right_limit - x_start) - new_w if nxt_same else 0
    fits = same_line and x_start + new_w <= right_limit + 0.5
    big_gap = nxt_same and (removed_w - new_w) > max(4 * space_w, 1.5 * style.size)
    in_place = reflow == "never" or (reflow == "auto" and fits and not (big_gap and following))
    method = "insertion"
    if in_place and end > start:
        # suppression exacte ; si elle décalerait le texte voisin, on recompose plutôt que masquer
        method = _remove_chars(doc, page, pt, list(range(start, end)), allow_mask=(reflow == "never"))
        if method is None:
            in_place = False
    if in_place:
        if reflow == "never" and not fits:
            warn = ["Le nouveau texte est plus long que la place disponible : il déborde sur la suite."]
        else:
            warn = []
        if method == "masquage":
            warn.append("Texte d'origine masqué (recouvert) : il reste présent sous le cache.")
        write_text(pg, x_start, baseline, new_text, style)
        res = {"method": "sur place (" + method + ")", "removed": removed, "inserted": new_text,
               "style": style.describe(), "warnings": warn}
        if nxt_same and gap > space_w * 1.5:
            res["gap_pt"] = round(gap, 1)
            res["warnings"].append(f"Un blanc de {gap:.0f} pt reste au milieu de la ligne (reflow='always' pour le refermer).")
        return res

    # ---------- recomposition de la fin du paragraphe
    last_para_char = para_lines[-1].chars[-1]
    tail = list(range(end, last_para_char + 1))
    runs: list[tuple[str, Style]] = []
    if new_text:
        runs.append((new_text, style))
    prev_line = None
    for i in tail:
        ch = C[i]
        if prev_line is not None and ch.line != prev_line:
            # coupure de ligne : espace, sauf mot coupé par un trait d'union
            last = runs[-1][0] if runs else ""
            if last.endswith("-") and len(last) > 1 and last[-2].isalpha() and ch.c.islower():
                runs[-1] = (last[:-1], runs[-1][1])
            elif last and not last[-1].isspace():
                runs.append((" ", ch.style))
        prev_line = ch.line
        if runs and runs[-1][1] == ch.style:
            runs[-1] = (runs[-1][0] + ch.c, ch.style)
        else:
            runs.append((ch.c, ch.style))
    # mots : (texte, style, est_espace)
    tokens: list[tuple[str, Style, bool]] = []
    for text, st in runs:
        for part in re.split(r"(\s+)", text):
            if part:
                tokens.append((" " if part.isspace() else part, st, part.isspace()))
    # espaces doublés (suppression entre deux espaces)
    clean = []
    for t in tokens:
        if t[2] and clean and clean[-1][2]:
            continue
        clean.append(t)
    tokens = clean
    if not new_text and start > 0 and C[start - 1].c.isspace() and tokens and tokens[0][2]:
        tokens = tokens[1:]

    # emplacements : reste de la 1re ligne, puis lignes suivantes du paragraphe, puis lignes en plus
    later = [l for l in para_lines if l.index > first_line.index]
    left_next = min((l.bbox.x0 for l in later), default=min(l.bbox.x0 for l in para_lines))
    bases = [l.baseline for l in para_lines]
    pitch = statistics.median([b - a for a, b in zip(bases, bases[1:])]) if len(bases) > 1 else style.size * 1.25
    slots = [(x_start, first_line.baseline)] + [(l.bbox.x0, l.baseline) for l in later]
    orig_count = len(slots)

    last_bottom = para_lines[-1].bbox.y1
    # taille dominante du paragraphe : un texte déjà resserré par une correction précédente
    # reprend sa taille normale (pas de rétrécissement cumulé)
    counts: dict[float, int] = {}
    before = [ci for l in para_lines for ci in l.chars if ci < start and C[ci].c.strip()]
    pool = before or [ci for l in para_lines for ci in l.chars if C[ci].c.strip()]
    for ci in pool:
        counts[C[ci].style.size] = counts.get(C[ci].style.size, 0) + 1
    dom = max(counts, key=counts.get) if counts else style.size
    tokens = [(t, Style(dom, st.color, st.bold, st.italic, st.family) if 0.8 * dom <= st.size < dom else st, sp)
              for t, st, sp in tokens]

    def layout(scale: float):
        placed: list[list] = []  # (x, baseline, text, style)
        si = 0
        x, base = slots[0]
        line_has = False
        for text, st0, is_sp in tokens:
            st = st0 if scale == 1 else Style(round(st0.size * scale, 2), st0.color, st0.bold, st0.italic, st0.family)
            w = text_width(text, st)
            if is_sp and not line_has:
                if si == 0 and not placed and start > 0 and not C[start - 1].c.isspace():
                    x += w  # espace en début d'insertion, au milieu de la 1re ligne
                continue
            if not is_sp and line_has and x + w > para_right + 0.5:
                si += 1
                if si < len(slots):
                    x, base = slots[si]
                else:
                    x, base = left_next, slots[-1][1] + pitch * (si - len(slots) + 1)
                line_has = False
            placed.append([x, base, text, st])
            x += w
            line_has = line_has or not is_sp
        return placed, si + 1

    placed, used = layout(1.0)
    shrunk = 1.0
    if used > orig_count:
        region = fitz.Rect(min(left_next, x_start), last_bottom, para_right,
                           last_bottom + pitch * (used - orig_count))
        if _has_content(pg, pt, region, set(para)) and reflow != "always":
            for sc in (0.96, 0.92, 0.88, 0.85):
                p2, u2 = layout(sc)
                if u2 <= orig_count:
                    placed, used, shrunk = p2, u2, sc
                    break

    # retrait de l'ancien texte (de start jusqu'à la fin du paragraphe)
    method = _remove_chars(doc, page, pt, list(range(start, last_para_char + 1)))
    # écriture groupée par ligne + style
    groups: list[list] = []
    for x, b, t, st in placed:
        if groups and groups[-1][1] == b and groups[-1][3] == st:
            groups[-1][2] += t
        else:
            groups.append([x, b, t, st])
    for x, b, t, st in groups:
        write_text(pg, x, b, t.rstrip() if t.endswith(" ") else t, st)

    if method == "masquage":
        warn0 = ["Texte d'origine masqué (recouvert) : il reste présent sous le cache."]
    else:
        warn0 = []
    res = {"method": f"paragraphe recomposé ({method})", "removed": removed, "inserted": new_text,
           "style": style.describe(), "lines_before": orig_count, "lines_after": used, "warnings": warn0}
    if shrunk < 1:
        res["warnings"].append(f"Texte recomposé légèrement resserré ({shrunk:.0%} de la taille) pour ne pas "
                               "déborder sur le contenu en dessous.")
    if used > orig_count:
        region = fitz.Rect(min(left_next, x_start), last_bottom, para_right, last_bottom + pitch * (used - orig_count))
        if _has_content(pg, pt, region, set(para)):
            res["warnings"].append(
                f"Le paragraphe prend {used - orig_count} ligne(s) de plus et chevauche le contenu en dessous "
                f"(zone {_vis(pg, region)}). Raccourcis le texte ou déplace ce qui suit.")
        else:
            res["warnings"].append(f"Le paragraphe prend {used - orig_count} ligne(s) de plus (place libre en dessous).")
    elif used < orig_count:
        top = slots[used][1] - style.size
        blank = fitz.Rect(min(l.bbox.x0 for l in para_lines), top, para_right, para_lines[-1].bbox.y1)
        res["blank"] = {"lines": orig_count - used, "height_pt": round(blank.height, 1), "rect": _vis(pg, blank)}
        res["warnings"].append(
            f"{orig_count - used} ligne(s) libérée(s) en fin de paragraphe : un blanc de {blank.height:.0f} pt reste "
            "avant la suite (le contenu en dessous ne remonte pas automatiquement).")
    return res


def insertion_text(pt: PageText, index: int, text: str) -> str:
    """Ajoute les espaces nécessaires autour d'un texte inséré."""
    C = pt.chars
    before = C[index - 1].c if 0 < index <= len(C) else " "
    after = C[index].c if index < len(C) and (index == 0 or C[index].line == C[index - 1].line) else " "
    t = text
    if t and not t[0].isspace() and not before.isspace() and t[0] not in ".,;:!?)]»" and before not in "([«'’":
        t = " " + t
    if t and not t[-1].isspace() and not after.isspace() and after not in ".,;:!?)]»":
        t = t + " "
    if t.startswith(" ") and before.isspace():
        t = t[1:]
    return t
