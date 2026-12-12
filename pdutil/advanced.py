"""Fonctions avancées de PDUtil 2.0 : sécurité, compression, en-têtes / pieds de page, filigrane,
formulaires, signature, caviardage, recadrage, signets, liens, comparaison et OCR.

Conventions identiques à core : pages 0-based ici, coordonnées en points dans l'espace visible.
"""
from __future__ import annotations

import datetime as _dt
import difflib
import os
import re
from pathlib import Path
from typing import Iterable, Sequence

import pymupdf as fitz

from . import textedit
from .core import (PdfError, _rect_list, _to_page_point, _to_page_rect, add_stamp_text, color, open_doc,
                   save_doc)

FONT_DIR = textedit.FONT_DIR


def _vis_rect(pg) -> fitz.Rect:
    r = fitz.Rect(pg.rect)  # page.rect = zone visible (rotation déjà appliquée)
    r.normalize()
    return fitz.Rect(0, 0, r.width, r.height)


# =========================================================================== sécurité
PERMS = {"print": fitz.PDF_PERM_PRINT | fitz.PDF_PERM_PRINT_HQ, "copy": fitz.PDF_PERM_COPY,
         "edit": fitz.PDF_PERM_MODIFY | fitz.PDF_PERM_ASSEMBLE, "annotate": fitz.PDF_PERM_ANNOTATE,
         "forms": fitz.PDF_PERM_FORM}


def protect(doc, output, password: str, owner_password: str | None = None, allow_print: bool = True,
            allow_copy: bool = True, allow_edit: bool = False, allow_annotate: bool = True,
            allow_forms: bool = True) -> dict:
    """Enregistre une copie chiffrée (AES-256) protégée par mot de passe."""
    if not password:
        raise PdfError("Mot de passe vide.")
    perms = fitz.PDF_PERM_ACCESSIBILITY
    for key, ok in (("print", allow_print), ("copy", allow_copy), ("edit", allow_edit),
                    ("annotate", allow_annotate), ("forms", allow_forms)):
        if ok:
            perms |= PERMS[key]
    out = Path(output)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(out.suffix + ".tmp")
    doc.save(str(tmp), garbage=1, deflate=True, encryption=fitz.PDF_ENCRYPT_AES_256,
             user_pw=password, owner_pw=owner_password or password + "#owner", permissions=perms)
    os.replace(tmp, out)
    return {"output": str(out), "encryption": "AES-256"}


def unlock(path, password: str, output) -> dict:
    """Retire le mot de passe d'un PDF (il faut le connaître)."""
    doc = open_doc(path, password=password)
    try:
        save_doc(doc, output)
    finally:
        doc.close()
    return {"output": str(output)}


# =========================================================================== compression
def compress(doc, output, image_dpi: int = 150, image_quality: int = 75, grayscale: bool = False,
             remove_metadata: bool = False) -> dict:
    """Enregistre une copie allégée : images ré-échantillonnées/recompressées, objets nettoyés."""
    src = doc.tobytes()
    before = len(src)
    d = fitz.open("pdf", src)
    try:
        if image_dpi:
            d.rewrite_images(dpi_threshold=int(image_dpi) + 10, dpi_target=int(image_dpi),
                             quality=int(image_quality), set_to_gray=bool(grayscale))
        if remove_metadata:
            d.scrub(metadata=True, xml_metadata=True, attached_files=False, embedded_files=False,
                    hidden_text=False, javascript=False, links=False, redactions=False, remove_links=False,
                    reset_fields=False, reset_responses=False, thumbnails=True)
        try:
            d.subset_fonts()
        except Exception:  # noqa: BLE001
            pass
        out = Path(output)
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(out.suffix + ".tmp")
        d.save(str(tmp), garbage=4, deflate=True, deflate_images=True, deflate_fonts=True, clean=True,
               use_objstms=1)
        os.replace(tmp, out)
    finally:
        d.close()
    after = out.stat().st_size
    return {"output": str(out), "size_before": before, "size_after": after,
            "reduction": f"{max(0, 100 - after * 100 / max(before, 1)):.0f} %"}


# =========================================================================== en-têtes / pieds / numéros
POSITIONS = {"top-left", "top-center", "top-right", "bottom-left", "bottom-center", "bottom-right"}
POS_FR = {"haut-gauche": "top-left", "haut-centre": "top-center", "haut-droite": "top-right",
          "bas-gauche": "bottom-left", "bas-centre": "bottom-center", "bas-droite": "bottom-right"}


def _fill(template: str, n: int, total: int, doc, filename: str | None) -> str:
    today = _dt.date.today()
    meta = doc.metadata or {}
    return (template.replace("{n}", str(n)).replace("{page}", str(n)).replace("{total}", str(total))
            .replace("{date}", today.strftime("%d/%m/%Y")).replace("{title}", meta.get("title") or "")
            .replace("{author}", meta.get("author") or "").replace("{filename}", filename or ""))


def add_page_text(doc, pages: Sequence[int], text: str, position: str = "bottom-center", fontsize: float = 9,
                  color_="#444444", margin: float = 24, font: str = "helv", bold: bool = False,
                  italic: bool = False, start_number: int = 1, filename: str | None = None,
                  skip_first: bool = False) -> int:
    """Texte répété sur chaque page (en-tête, pied de page, numérotation).

    Variables : {n} numéro, {total} nombre de pages numérotées, {date}, {title}, {author}, {filename}.
    """
    position = POS_FR.get(position, position)
    if position not in POSITIONS:
        raise PdfError(f"Position inconnue : {position} ({', '.join(sorted(POSITIONS))})")
    pages = [p for i, p in enumerate(pages) if not (skip_first and i == 0)]
    total = len(pages) + start_number - 1
    fam = {"times": "serif", "serif": "serif", "courier": "mono", "mono": "mono"}.get(font, font)
    st = textedit.Style(float(fontsize), color(color_) or (0, 0, 0), bold, italic,
                        textedit.FAMILIES.get(fam) and fam or "sans")
    for i, p in enumerate(pages):
        pg = doc[p]
        vr = _vis_rect(pg)
        t = _fill(text, start_number + i, total, doc, filename)
        lines = t.split("\n")
        w = max(textedit.text_width(ln, st) for ln in lines)
        h = len(lines) * fontsize * 1.25
        vpos, hpos = position.split("-")
        x = margin if hpos == "left" else (vr.width - margin - w if hpos == "right" else (vr.width - w) / 2)
        y = margin if vpos == "top" else vr.height - margin - h
        add_stamp_text(doc, p, x, y, t, fontsize, color_, font, bold=bold, italic=italic,
                       align={"left": "left", "right": "right"}.get(hpos, "center"), width=w + 0.5)
    return len(pages)


# =========================================================================== filigrane
def add_watermark(doc, pages: Sequence[int], text: str | None = None, image: str | None = None,
                  fontsize: float | None = None, color_="#9e9e9e", opacity: float = 0.25, angle: float = 45,
                  bold: bool = True, scale: float = 0.6, behind: bool = False) -> int:
    """Filigrane texte (diagonal, semi-transparent) ou image, centré sur chaque page."""
    if not text and not image:
        raise PdfError("Indique un texte ou une image de filigrane.")
    opacity = max(0.02, min(float(opacity), 1.0))
    pix = None
    if image:
        pix = fitz.Pixmap(str(image))
        if pix.alpha == 0:
            pix = fitz.Pixmap(pix, 1)
        a = int(255 * opacity)
        samples = bytearray(pix.samples)
        n = pix.n
        for k in range(n - 1, len(samples), n):
            samples[k] = samples[k] * a // 255
        pix = fitz.Pixmap(pix.colorspace, pix.width, pix.height, bytes(samples), True)
    for p in pages:
        pg = doc[p]
        textedit.prepare(pg)
        if text:
            st = textedit.Style(10, color(color_) or (0.6, 0.6, 0.6), bold, False, "sans")
            diag = (pg.rect.width ** 2 + pg.rect.height ** 2) ** 0.5
            fs = fontsize or max(12.0, min(160.0, 0.75 * diag / max(textedit.text_width(text, st) / 10, 1)))
            st = textedit.Style(fs, st.color, bold, False, "sans")
            tw = fitz.TextWriter(pg.rect, color=st.color)
            w = textedit.text_width(text, st)
            c = fitz.Point(pg.rect.width / 2, pg.rect.height / 2)
            pos = fitz.Point(c.x - w / 2, c.y + fs * 0.35)
            for f, t in textedit._segments(text, st):
                _, pos = tw.append(pos, t, font=f, fontsize=fs)
            # angle dans l'espace visible : on compense la rotation de la page
            mat = fitz.Matrix(float(angle) + pg.rotation)
            tw.write_text(pg, opacity=opacity, morph=(c, mat), overlay=not behind)
        if pix is not None:
            vr = _vis_rect(pg)
            w = vr.width * scale
            h = w * pix.height / max(pix.width, 1)
            if h > vr.height * scale:
                h = vr.height * scale
                w = h * pix.width / max(pix.height, 1)
            r = [(vr.width - w) / 2, (vr.height - h) / 2, (vr.width + w) / 2, (vr.height + h) / 2]
            pg.insert_image(_to_page_rect(pg, r), pixmap=pix, overlay=not behind, rotate=0)
    return len(pages)


# =========================================================================== formulaires
WIDGET_TYPES = {fitz.PDF_WIDGET_TYPE_TEXT: "text", fitz.PDF_WIDGET_TYPE_CHECKBOX: "checkbox",
                fitz.PDF_WIDGET_TYPE_RADIOBUTTON: "radio", fitz.PDF_WIDGET_TYPE_COMBOBOX: "combobox",
                fitz.PDF_WIDGET_TYPE_LISTBOX: "listbox", fitz.PDF_WIDGET_TYPE_BUTTON: "button",
                fitz.PDF_WIDGET_TYPE_SIGNATURE: "signature"}


def form_fields(doc, pages: Iterable[int] | None = None) -> list[dict]:
    out = []
    for p in pages if pages is not None else range(doc.page_count):
        pg = doc[p]
        for w in pg.widgets() or []:
            r = w.rect * pg.rotation_matrix
            r.normalize()
            item = {"page": p + 1, "name": w.field_name, "type": WIDGET_TYPES.get(w.field_type, "?"),
                    "value": w.field_value, "label": w.field_label or "", "rect": _rect_list(r),
                    "read_only": bool(w.field_flags & 1)}
            if w.field_type in (fitz.PDF_WIDGET_TYPE_COMBOBOX, fitz.PDF_WIDGET_TYPE_LISTBOX):
                item["options"] = w.choice_values
            if w.field_type in (fitz.PDF_WIDGET_TYPE_CHECKBOX, fitz.PDF_WIDGET_TYPE_RADIOBUTTON):
                try:
                    item["on_value"] = w.on_state()
                except Exception:  # noqa: BLE001
                    item["on_value"] = "Yes"
            out.append(item)
    return out


def _truthy(v) -> bool:
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in ("1", "true", "yes", "oui", "on", "x", "vrai", "coché", "coche")


def fill_form(doc, values: dict, flatten: bool = False) -> dict:
    """Remplit les champs : {nom_du_champ: valeur}. Cases à cocher : true/false (ou oui/non).
    Bouton radio : la valeur « on » du bouton à choisir (ou son nom d'export)."""
    if not values:
        raise PdfError("Aucune valeur à remplir.")
    done, missing = [], set(values)
    for pg in doc:
        for w in pg.widgets() or []:
            if w.field_name not in values:
                continue
            v = values[w.field_name]
            t = w.field_type
            if t == fitz.PDF_WIDGET_TYPE_CHECKBOX:
                w.field_value = w.on_state() if _truthy(v) else "Off"
            elif t == fitz.PDF_WIDGET_TYPE_RADIOBUTTON:
                on = w.on_state()
                w.field_value = on if (str(v) == str(on) or (v is True)) else "Off"
                if w.field_value == "Off":
                    w.update()
                    continue
            elif t in (fitz.PDF_WIDGET_TYPE_COMBOBOX, fitz.PDF_WIDGET_TYPE_LISTBOX):
                w.field_value = v if isinstance(v, str) else (v[0] if v else "")
            elif t == fitz.PDF_WIDGET_TYPE_TEXT:
                w.field_value = "" if v is None else str(v)
            else:
                continue
            w.update()
            done.append(w.field_name)
            missing.discard(w.field_name)
    if flatten:
        doc.bake(annots=False, widgets=True)
    return {"filled": sorted(set(done)), "not_found": sorted(missing), "flattened": bool(flatten)}


# =========================================================================== signature
SIG_FONTS = ("segoesc", "Inkfree", "DancingScript_Regular", "KaushanScript_Regular", "LHANDW")


def _script_font() -> fitz.Font | None:
    for name in SIG_FONTS:
        p = os.path.join(FONT_DIR, name + ".ttf")
        if os.path.exists(p):
            try:
                return fitz.Font(fontfile=p)
            except Exception:  # noqa: BLE001
                continue
    return None


def _transparent_white(path: str) -> fitz.Pixmap:
    """Image de signature avec fond blanc rendu transparent."""
    pix = fitz.Pixmap(str(path))
    if pix.colorspace and pix.colorspace.n != 3:
        pix = fitz.Pixmap(fitz.csRGB, pix)
    if not pix.alpha:
        pix = fitz.Pixmap(pix, 1)
    s = bytearray(pix.samples)
    n = pix.n
    for k in range(0, len(s), n):
        r, g, b = s[k], s[k + 1], s[k + 2]
        m = min(r, g, b)
        if m > 235:
            s[k + 3] = 0
        elif m > 180:
            s[k + 3] = min(s[k + 3], int((235 - m) * 255 / 55))
    return fitz.Pixmap(pix.colorspace, pix.width, pix.height, bytes(s), True)


def add_signature(doc, page: int, rect: Sequence[float], image: str | None = None, name: str | None = None,
                  date: bool = True, date_text: str | None = None, color_="#1a237e", label: str | None = None,
                  remove_background: bool = True) -> dict:
    """Signature visuelle (image ou nom écrit en écriture manuscrite) + date, dans `rect` (espace visible).

    Ce n'est pas une signature électronique certifiée (pas de certificat) : c'est une signature visible,
    intégrée au contenu de la page.
    """
    pg = doc[page]
    if pg.rotation:
        raise PdfError("Signature sur page tournée : redresse d'abord la page (rotation 0).")
    r = fitz.Rect(rect)
    if r.is_empty or r.width < 20 or r.height < 12:
        raise PdfError("Zone de signature trop petite.")
    rgb = color(color_) or (0.1, 0.14, 0.5)
    textedit.prepare(pg)
    lines = []
    if label:
        lines.append(label)
    if date:
        lines.append(date_text or f"Signé le {_dt.date.today().strftime('%d/%m/%Y')}")
    small = max(6.5, min(10.0, r.height * 0.14))
    text_h = len(lines) * small * 1.3
    sig_r = fitz.Rect(r.x0, r.y0, r.x1, r.y1 - text_h - (2 if lines else 0))
    if image:
        pix = _transparent_white(image) if remove_background else fitz.Pixmap(str(image))
        pg.insert_image(sig_r, pixmap=pix, keep_proportion=True)
    elif name:
        f = _script_font() or textedit.Style(12).font()
        fs = sig_r.height * 0.62
        w = f.text_length(name, fontsize=fs)
        if w > sig_r.width:
            fs *= sig_r.width / w
            w = f.text_length(name, fontsize=fs)
        tw = fitz.TextWriter(pg.rect, color=rgb)
        tw.append(fitz.Point(sig_r.x0 + (sig_r.width - w) / 2, sig_r.y0 + (sig_r.height + fs * 0.55) / 2),
                  name, font=f, fontsize=fs)
        tw.write_text(pg)
    else:
        raise PdfError("Indique une image de signature ou un nom.")
    st = textedit.Style(small, (0.25, 0.25, 0.3), False, False, "sans")
    y = r.y1 - text_h + small
    for ln in lines:
        textedit.write_text(pg, r.x0 + (r.width - textedit.text_width(ln, st)) / 2, y, ln, st)
        y += small * 1.3
    return {"page": page + 1, "rect": _rect_list(r)}


# =========================================================================== caviardage
def mark_redaction(doc, page: int, rect: Sequence[float] | None = None, text: str | None = None) -> int:
    """Marque une zone (ou toutes les occurrences d'un texte sur la page) à caviarder.
    Rien n'est effacé avant apply_redactions."""
    pg = doc[page]
    rects = []
    if text:
        pt = textedit.PageText(pg)
        for m in pt.find(text):
            rects += pt.line_rects(m)
    if rect is not None:
        rects.append(_to_page_rect(pg, rect))
    for r in rects:
        a = pg.add_redact_annot(r, fill=(0, 0, 0))
        a.set_info(title="PDUtil", subject="PDUtil:redact")
        a.update()
    return len(rects)


def apply_redactions(doc, pages: Iterable[int], images: bool = True, graphics: bool = True,
                     scrub_metadata: bool = False) -> dict:
    """Efface définitivement le contenu sous les marques de caviardage (texte, images, dessins)."""
    n = 0
    for p in pages:
        pg = doc[p]
        cnt = sum(1 for a in pg.annots(types=[fitz.PDF_ANNOT_REDACT]) or [])
        if cnt:
            pg.apply_redactions(images=fitz.PDF_REDACT_IMAGE_PIXELS if images else fitz.PDF_REDACT_IMAGE_NONE,
                                graphics=fitz.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED if graphics
                                else fitz.PDF_REDACT_LINE_ART_NONE,
                                text=fitz.PDF_REDACT_TEXT_REMOVE)
            n += cnt
    if scrub_metadata:
        doc.set_metadata({})
        try:
            doc.del_xml_metadata()
        except Exception:  # noqa: BLE001
            pass
    return {"applied": n}


def redact(doc, pages: Sequence[int], text: str | None = None, rects: list | None = None, **kw) -> dict:
    """Caviardage immédiat : texte (toutes occurrences) et/ou zones, puis effacement définitif."""
    marked = 0
    for p in pages:
        if text:
            marked += mark_redaction(doc, p, text=text)
    for r in rects or []:
        page, rr = r["page"], r["rect"]
        marked += mark_redaction(doc, page, rect=rr)
    if not marked:
        raise PdfError("Rien à caviarder (texte introuvable ?).")
    res = apply_redactions(doc, range(doc.page_count), **kw)
    return {"marked": marked, **res}


# =========================================================================== recadrage / taille
def crop_pages(doc, pages: Sequence[int], rect: Sequence[float] | None = None,
               margins: Sequence[float] | None = None) -> int:
    """Recadre (zone visible conservée). rect = [x0,y0,x1,y1] visible, ou margins = [gauche, haut, droite, bas]."""
    for p in pages:
        pg = doc[p]
        vr = _vis_rect(pg)
        if rect is not None:
            r = fitz.Rect(rect)
        elif margins is not None:
            l, t, rr, b = (list(margins) + [0, 0, 0, 0])[:4]
            r = fitz.Rect(l, t, vr.width - rr, vr.height - b)
        else:
            raise PdfError("Indique rect ou margins.")
        r = r & vr
        if r.is_empty or r.width < 10 or r.height < 10:
            raise PdfError("Zone de recadrage invalide.")
        pg.set_cropbox(_cropbox_from_page_rect(pg, _to_page_rect(pg, r)))
    return len(pages)


def _cropbox_from_page_rect(pg, pr: fitz.Rect) -> fitz.Rect:
    """pr est dans le système de page.rect (non tourné, origine cropbox en haut à gauche)."""
    cb = pg.cropbox  # même système que mediabox (origine en haut à gauche dans PyMuPDF)
    return fitz.Rect(cb.x0 + pr.x0, cb.y0 + pr.y0, cb.x0 + pr.x1, cb.y0 + pr.y1)


def resize_pages(doc, pages: Sequence[int], size="a4", orientation: str = "auto") -> int:
    """Met les pages au format indiqué (contenu mis à l'échelle et centré). Les annotations sont
    intégrées au contenu."""
    from .core import PAGE_SIZES
    if isinstance(size, str):
        if size.lower() not in PAGE_SIZES:
            raise PdfError(f"Format inconnu : {size} ({', '.join(PAGE_SIZES)})")
        w, h = PAGE_SIZES[size.lower()]
    else:
        w, h = float(size[0]), float(size[1])
    for p in sorted(set(pages), reverse=True):
        src = doc[p]
        vr = _vis_rect(src)
        tw, th = (w, h)
        if orientation == "auto":
            if (vr.width > vr.height) != (w > h):
                tw, th = h, w
        elif orientation in ("landscape", "paysage"):
            tw, th = max(w, h), min(w, h)
        elif orientation in ("portrait",):
            tw, th = min(w, h), max(w, h)
        tmp = fitz.open()
        tmp.insert_pdf(doc, from_page=p, to_page=p)
        tmp.bake(annots=True, widgets=False)
        out = fitz.open()
        np_ = out.new_page(width=tw, height=th)
        np_.show_pdf_page(np_.rect, tmp, 0, keep_proportion=True)
        doc.insert_pdf(out, start_at=p)
        doc.delete_page(p + 1)
        tmp.close()
        out.close()
    return len(pages)


# =========================================================================== signets
def get_toc(doc) -> list[dict]:
    return [{"index": i, "level": t[0], "title": t[1], "page": t[2]} for i, t in enumerate(doc.get_toc(simple=True))]


def set_toc(doc, entries: list) -> int:
    toc = []
    for e in entries:
        if isinstance(e, dict):
            toc.append([int(e.get("level", 1)), str(e["title"]), int(e["page"])])
        else:
            toc.append([int(e[0]), str(e[1]), int(e[2])])
    # niveaux cohérents (le 1er à 1, pas de saut de plus d'un niveau)
    last = 0
    for t in toc:
        t[0] = max(1, min(t[0], last + 1))
        t[2] = max(1, min(t[2], doc.page_count))
        last = t[0]
    doc.set_toc(toc)
    return len(toc)


def add_bookmark(doc, title: str, page: int, level: int = 1, index: int | None = None) -> int:
    toc = doc.get_toc(simple=True)
    entry = [int(level), title, int(page)]
    if index is None:
        # rangé selon la page
        index = len(toc)
        for i, t in enumerate(toc):
            if t[2] > page:
                index = i
                break
    toc.insert(index, entry)
    return set_toc(doc, toc)


def delete_bookmark(doc, index: int) -> int:
    toc = doc.get_toc(simple=True)
    if not 0 <= index < len(toc):
        raise PdfError(f"Signet {index} introuvable.")
    lvl = toc[index][0]
    del toc[index]
    # les sous-signets remontent d'un niveau
    i = index
    while i < len(toc) and toc[i][0] > lvl:
        toc[i][0] -= 1
        i += 1
    return set_toc(doc, toc)


# =========================================================================== liens
def list_links(doc, pages: Iterable[int] | None = None) -> list[dict]:
    out = []
    for p in pages if pages is not None else range(doc.page_count):
        pg = doc[p]
        for i, ln in enumerate(pg.get_links()):
            r = fitz.Rect(ln["from"]) * pg.rotation_matrix
            r.normalize()
            item = {"page": p + 1, "index": i, "rect": _rect_list(r)}
            if ln.get("uri"):
                item["url"] = ln["uri"]
            if ln.get("kind") == fitz.LINK_GOTO:
                item["to_page"] = ln.get("page", 0) + 1
            out.append(item)
    return out


def add_link(doc, page: int, rect: Sequence[float], url: str | None = None, to_page: int | None = None,
             border: bool = False) -> int:
    pg = doc[page]
    r = _to_page_rect(pg, rect)
    if url:
        if not re.match(r"^[a-z][a-z0-9+.-]*:", url, re.I):
            url = ("mailto:" + url) if "@" in url and " " not in url else "https://" + url
        link = {"kind": fitz.LINK_URI, "from": r, "uri": url}
    elif to_page is not None:
        if not 0 <= to_page < doc.page_count:
            raise PdfError("Page de destination invalide.")
        link = {"kind": fitz.LINK_GOTO, "from": r, "page": int(to_page), "to": fitz.Point(0, 0), "zoom": 0}
    else:
        raise PdfError("Indique url ou to_page.")
    index = len(pg.get_links())
    pg.insert_link(link)
    if border:
        a = pg.add_rect_annot(r)
        a.set_colors(stroke=(0.12, 0.53, 0.9))
        a.set_border(width=0.8, dashes=[2, 2])
        a.update()
    return index


def delete_link(doc, page: int, index: int) -> None:
    pg = doc[page]
    links = pg.get_links()
    if not 0 <= index < len(links):
        raise PdfError(f"Lien {index} introuvable page {page + 1}.")
    pg.delete_link(links[index])


# =========================================================================== comparaison
def _page_words(pg) -> list[tuple[str, fitz.Rect]]:
    return [(w[4], fitz.Rect(w[:4])) for w in pg.get_text("words", sort=True)]


def compare(path_a, path_b, output=None, password_a=None, password_b=None) -> dict:
    """Compare deux PDF (texte mot à mot + aspect visuel de chaque page).

    Si `output` : copie de B avec en vert ce qui est ajouté/modifié et des notes rouges pour ce qui a été
    supprimé (texte de A)."""
    a = open_doc(path_a, password_a)
    b = open_doc(path_b, password_b)
    try:
        changes = []
        ann = fitz.open("pdf", b.tobytes()) if output else None
        n = max(a.page_count, b.page_count)
        for p in range(n):
            if p >= a.page_count:
                changes.append({"page": p + 1, "type": "page ajoutée"})
                continue
            if p >= b.page_count:
                changes.append({"page": p + 1, "type": "page supprimée"})
                continue
            wa, wb = _page_words(a[p]), _page_words(b[p])
            sm = difflib.SequenceMatcher(a=[w[0] for w in wa], b=[w[0] for w in wb], autojunk=False)
            text_changed = False
            for op, i1, i2, j1, j2 in sm.get_opcodes():
                if op == "equal":
                    continue
                text_changed = True
                old = " ".join(w[0] for w in wa[i1:i2])
                new = " ".join(w[0] for w in wb[j1:j2])
                kind = {"replace": "modifié", "delete": "supprimé", "insert": "ajouté"}[op]
                item = {"page": p + 1, "type": kind}
                if old:
                    item["old"] = old[:500]
                if new:
                    item["new"] = new[:500]
                if wb[j1:j2]:
                    r = fitz.Rect(wb[j1][1])
                    for w in wb[j1:j2]:
                        r |= w[1]
                    item["rect"] = _rect_list(r)
                changes.append(item)
                if ann is not None:
                    pg = ann[p]
                    if j2 > j1:
                        lines: dict[float, fitz.Rect] = {}
                        for w in wb[j1:j2]:
                            k = round(w[1].y0)
                            lines[k] = lines[k] | w[1] if k in lines else fitz.Rect(w[1])
                        h = pg.add_highlight_annot([r.quad for r in lines.values()])
                        h.set_colors(stroke=(0.55, 0.9, 0.55))
                        h.set_info(title="Comparaison", content=("Avant : " + old) if old else "Ajouté")
                        h.update()
                    else:
                        anchor = wb[j1 - 1][1] if j1 > 0 and wb else fitz.Rect(36, 36, 40, 40)
                        note = pg.add_text_annot(fitz.Point(anchor.x1 + 2, anchor.y0), "Supprimé : " + old[:1000],
                                                 icon="Comment")
                        note.set_colors(stroke=(0.9, 0.2, 0.2))
                        note.update()
            # aspect visuel (images, dessins…) à basse résolution
            pa = a[p].get_pixmap(dpi=40, alpha=False, annots=False)
            pb = b[p].get_pixmap(dpi=40, alpha=False, annots=False)
            if (pa.width, pa.height) != (pb.width, pb.height):
                changes.append({"page": p + 1, "type": "taille de page modifiée"})
            elif not text_changed and pa.samples != pb.samples:
                diff = sum(1 for x, y in zip(pa.samples, pb.samples) if abs(x - y) > 40)
                if diff > 30:
                    changes.append({"page": p + 1, "type": "aspect modifié (images / dessins)",
                                    "pixels": diff})
        res = {"identical": not changes, "changes": changes[:500], "count": len(changes),
               "pages_a": a.page_count, "pages_b": b.page_count}
        if ann is not None:
            save_doc(ann, output)
            res["output"] = str(output)
            ann.close()
        return res
    finally:
        a.close()
        b.close()


# =========================================================================== OCR (Windows)
def ocr_available() -> tuple[bool, str]:
    try:
        from winrt.windows.media.ocr import OcrEngine  # noqa: F401
    except Exception as e:  # noqa: BLE001
        return False, f"OCR Windows indisponible : {e}"
    langs = [l.language_tag for l in OcrEngine.available_recognizer_languages]
    if not langs:
        return False, "Aucune langue OCR installée dans Windows (Paramètres > Heure et langue)."
    return True, ", ".join(langs)


def _ocr_png(png: bytes, language: str | None):
    import asyncio

    from winrt.windows.globalization import Language
    from winrt.windows.graphics.imaging import BitmapDecoder
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.storage.streams import DataWriter, InMemoryRandomAccessStream

    async def run():
        s = InMemoryRandomAccessStream()
        w = DataWriter(s)
        w.write_bytes(png)
        await w.store_async()
        await w.flush_async()
        w.detach_stream()
        s.seek(0)
        dec = await BitmapDecoder.create_async(s)
        bmp = await dec.get_software_bitmap_async()
        eng = None
        if language:
            try:
                eng = OcrEngine.try_create_from_language(Language(language))
            except Exception:  # noqa: BLE001
                eng = None
        eng = eng or OcrEngine.try_create_from_user_profile_languages()
        if eng is None:
            raise PdfError("Aucun moteur OCR disponible pour cette langue.")
        res = await eng.recognize_async(bmp)
        out = []
        for ln in res.lines:
            out.append([(w.text, w.bounding_rect.x, w.bounding_rect.y, w.bounding_rect.width,
                         w.bounding_rect.height) for w in ln.words])
        return out

    import threading
    box: dict = {}

    def target():
        try:
            box["r"] = asyncio.run(run())
        except Exception as e:  # noqa: BLE001
            box["e"] = e

    t = threading.Thread(target=target)
    t.start()
    t.join()
    if "e" in box:
        raise box["e"] if isinstance(box["e"], PdfError) else PdfError(f"OCR : {box['e']}")
    return box["r"]


def ocr_pages(doc, pages: Sequence[int], language: str = "fr-FR", dpi: int = 300, force: bool = False,
              progress=None) -> dict:
    """Reconnaissance de texte (OCR Windows) : ajoute une couche de texte invisible, sélectionnable et
    cherchable, sur les pages scannées. Les pages qui ont déjà du texte sont ignorées (sauf force)."""
    ok, msg = ocr_available()
    if not ok:
        raise PdfError(msg)
    font = fitz.Font("helv")
    done, skipped, words_total = [], [], 0
    for k, p in enumerate(pages):
        pg = doc[p]
        if not force and len(pg.get_text("text").strip()) > 20:
            skipped.append(p + 1)
            continue
        # rendu de la page telle qu'affichée (rotation incluse), sans les annotations
        dpi_eff = dpi
        vr = _vis_rect(pg)
        while (vr.width * dpi_eff / 72) > 9000 or (vr.height * dpi_eff / 72) > 9000:
            dpi_eff -= 25
        pix = pg.get_pixmap(dpi=dpi_eff, alpha=False, annots=False)
        textedit.prepare(pg)
        lines = _ocr_png(pix.tobytes("png"), language)
        sc = 72 / dpi_eff
        n = 0
        # écriture mot par mot avec mise à l'échelle horizontale (sélection précise)
        for ln in lines:
            for text, x, y, w, h in ln:
                if not text.strip():
                    continue
                r = fitz.Rect(x * sc, y * sc, (x + w) * sc, (y + h) * sc)
                fs = max(r.height * 0.95, 2)
                tl = font.text_length(text, fontsize=fs)
                base_v = fitz.Point(r.x0, r.y1 - r.height * 0.2)
                origin = _to_page_point(pg, base_v.x, base_v.y)
                wr = fitz.TextWriter(pg.rect)
                wr.append(origin, text, font=font, fontsize=fs)
                mat = fitz.Matrix(r.width / tl if tl else 1, 0, 0, 1, 0, 0) * fitz.Matrix(-pg.rotation)
                wr.write_text(pg, render_mode=3, morph=(origin, mat))
                n += 1
        words_total += n
        done.append(p + 1)
        if progress:
            progress(k + 1, len(pages))
    return {"pages_ocr": done, "skipped_with_text": skipped, "words": words_total}
