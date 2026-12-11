"""Serveur MCP de PDUtil (transport stdio).

Chaque outil d'édition accepte `path` :
- `path` renseigné  -> travaille sur ce fichier PDF (enregistré dans `output`, ou écrase `path`) ;
- `path` absent     -> agit en direct sur le document ouvert dans l'application PDUtil.
"""
from __future__ import annotations

import base64
import os
import subprocess
import time
from typing import Any

from mcp.server.mcpserver import Image, MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from . import __version__, bridge, core, paths
from .core import PdfError
from .ops import OPS, run_op

INSTRUCTIONS = """PDUtil : outils PDF (fusion, réorganisation, suppression/extraction de pages, annotations,
images) qui fonctionnent sur des fichiers OU en direct dans l'application PDUtil ouverte.

- Pages numérotées à partir de 1. Sélections : 3, "1-3,5", "4-" (jusqu'à la fin), "last", -1, [1,3].
- Coordonnées en points PDF (1/72 pouce), origine en HAUT à gauche de la page telle qu'elle s'affiche.
  Avec relative=true, les coordonnées sont des fractions 0..1 de la largeur/hauteur de la page.
  Utilise pdf_info pour connaître la taille des pages et render_page pour voir le résultat.
- Sans `path`, l'outil agit sur le document ouvert dans l'appli (l'utilisateur voit les changements ;
  rien n'est écrit sur disque avant app_save). Avec `path`, le fichier est modifié (ou copié vers `output`).
- Couleurs : "#ff0000", "red"/"rouge", "blue"/"bleu", "yellow"/"jaune", "none" pour transparent.
- Après une annotation, vérifie avec render_page ; corrige avec move_annotation / delete_annotation / app_undo.
- MODE CORRECTION : l'utilisateur marque dans l'appli ce qu'il veut supprimer (barré rouge), remplacer
  (barré orange + nouveau texte), insérer (signe ^ bleu) ou commenter (surlignage violet). Lis ces demandes
  avec get_review (texte visé + remplacement/commentaire), applique-les (apply_review, ou tes propres
  modifications) puis marque-les traitées avec set_review_status. Tu peux aussi proposer tes corrections
  avec add_review. app_wait_for_changes attend que l'utilisateur modifie quelque chose dans l'appli.
"""

mcp = MCPServer("pdutil", instructions=INSTRUCTIONS, version=__version__)

Pages = str | int | list[int] | None


def _norm(p: str | None) -> str | None:
    if not p:
        return None
    return os.path.abspath(os.path.expanduser(os.path.expandvars(p)))


def _exec(name: str, path: str | None = None, output: str | None = None, /, **params) -> Any:
    params = {k: v for k, v in params.items() if v is not None}
    path, output = _norm(path), _norm(output)
    for key in ("image", "source", "output_dir"):
        if key in params and isinstance(params[key], str):
            params[key] = _norm(params[key])
    if "output" in params:
        params["output"] = _norm(params["output"])
    try:
        if path:
            if OPS[name].modifies:
                with core.editing(path, output) as doc:
                    res = run_op(doc, name, params)
                res = dict(res or {}) if isinstance(res, dict) else {"result": res}
                res["saved_to"] = output or path
                return res
            doc = core.open_doc(path)
            try:
                return run_op(doc, name, params)
            finally:
                doc.close()
        return bridge.call("op", {"name": name, "params": params})
    except (PdfError, bridge.BridgeError) as e:
        msg = str(e)
        if isinstance(e, bridge.BridgeError) and not path:
            msg += " Passe `path` pour travailler sur un fichier, ou ouvre un document avec app_open."
        raise ToolError(msg) from e


def _launch_app(path: str | None = None, wait: float = 25) -> None:
    cmd = paths.gui_command(*([path] if path else []))
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen(cmd, close_fds=True, creationflags=flags,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.time() + wait
    while time.time() < deadline:
        if bridge.is_running():
            return
        time.sleep(0.4)
    raise ToolError("L'application PDUtil ne s'est pas lancée à temps.")


# =========================================================================== application
@mcp.tool()
def app_status() -> dict:
    """État de l'application PDUtil : ouverte ou non, fichier affiché, nombre de pages, page courante,
    modifications non enregistrées."""
    try:
        return bridge.call("status", timeout=5)
    except bridge.BridgeError:
        return {"running": False}


@mcp.tool()
def app_open(path: str | None = None, discard_changes: bool = False) -> dict:
    """Ouvre un PDF (ou une image) dans l'application PDUtil, en la lançant si besoin.
    Sans path, lance simplement l'application. Si le document affiché a des modifications non
    enregistrées, l'ouverture est refusée sauf discard_changes=true (ou appelle app_save avant)."""
    path = _norm(path)
    if path and not os.path.exists(path):
        raise ToolError(f"Fichier introuvable : {path}")
    if not bridge.is_running():
        _launch_app(path)
        if path:
            # l'appli ouvre le fichier passé en argument au démarrage
            for _ in range(30):
                st = bridge.call("status", timeout=5)
                if st.get("path") and os.path.normcase(st["path"]) == os.path.normcase(path):
                    return st
                time.sleep(0.3)
        return bridge.call("status", timeout=5)
    try:
        if path:
            return bridge.call("open", {"path": path, "discard": discard_changes})
        return bridge.call("show")
    except bridge.BridgeError as e:
        raise ToolError(str(e)) from e


@mcp.tool()
def app_screenshot() -> Image:
    """Capture de la fenêtre PDUtil telle que l'utilisateur la voit."""
    try:
        return Image(data=base64.b64decode(bridge.call("screenshot", timeout=15)), format="png")
    except bridge.BridgeError as e:
        raise ToolError(str(e)) from e


@mcp.tool()
def app_save(output: str | None = None) -> dict:
    """Enregistre le document ouvert dans l'appli (sur son fichier, ou sous `output`)."""
    try:
        return bridge.call("save", {"path": _norm(output)})
    except bridge.BridgeError as e:
        raise ToolError(str(e)) from e


@mcp.tool()
def app_goto(page: int) -> dict:
    """Fait défiler l'appli jusqu'à la page indiquée (1-based)."""
    try:
        return bridge.call("goto", {"page": page})
    except bridge.BridgeError as e:
        raise ToolError(str(e)) from e


@mcp.tool()
def app_undo(steps: int = 1) -> dict:
    """Annule les dernières modifications faites dans l'appli (comme Ctrl+Z)."""
    try:
        return bridge.call("undo", {"steps": steps})
    except bridge.BridgeError as e:
        raise ToolError(str(e)) from e


@mcp.tool()
def app_redo(steps: int = 1) -> dict:
    """Rétablit des modifications annulées dans l'appli (comme Ctrl+Y)."""
    try:
        return bridge.call("redo", {"steps": steps})
    except bridge.BridgeError as e:
        raise ToolError(str(e)) from e


# =========================================================================== lecture
@mcp.tool()
def pdf_info(path: str | None = None) -> dict:
    """Nombre de pages, taille (points) et rotation de chaque page, métadonnées."""
    return _exec("info", path)


@mcp.tool()
def read_text(pages: Pages = None, path: str | None = None) -> list:
    """Texte des pages demandées (toutes par défaut)."""
    return _exec("get_text", path, pages=pages)


@mcp.tool()
def search_text(query: str, pages: Pages = None, path: str | None = None) -> list:
    """Cherche un texte ; renvoie la page et le rectangle [x0,y0,x1,y1] de chaque occurrence
    (pratique pour placer une flèche ou un encadré à côté)."""
    return _exec("search_text", path, query=query, pages=pages)


@mcp.tool()
def render_page(page: int = 1, zoom: float = 1.0, clip: list[float] | None = None,
                path: str | None = None) -> Image:
    """Image PNG d'une page (annotations comprises) pour voir le résultat.
    zoom 1.0 = 72 dpi (1 pixel = 1 point). clip = [x0,y0,x1,y1] pour ne rendre qu'une zone."""
    path = _norm(path)
    try:
        if path:
            doc = core.open_doc(path)
            try:
                p = core.parse_pages(page, doc.page_count)[0]
                data = core.render_page(doc, p, zoom, clip)
            finally:
                doc.close()
        else:
            data = base64.b64decode(bridge.call("render", {"page": page, "zoom": zoom, "clip": clip}))
    except (PdfError, bridge.BridgeError) as e:
        raise ToolError(str(e)) from e
    return Image(data=data, format="png")


@mcp.tool()
def export_page_image(output: str, pages: Pages = 1, dpi: float = 150, path: str | None = None) -> dict:
    """Enregistre une ou plusieurs pages en image (.png ou .jpg selon l'extension de output).
    Plusieurs pages -> fichiers <nom>_p<N>.<ext>. dpi : 72 (écran), 150 (défaut), 300 (impression)."""
    return _exec("export_page_image", path, output=output, pages=pages, dpi=dpi)


# =========================================================================== mode correction
@mcp.tool()
def get_review(pages: Pages = None, status: str = "open", path: str | None = None) -> list:
    """Liste les demandes de correction (mode correction) : kind = delete (texte à supprimer),
    replace (texte -> replacement), insert (insert_text à insérer, context = texte autour), comment.
    status : open (défaut), done, rejected ou all."""
    return _exec("get_review", path, pages=pages, status=status)


@mcp.tool()
def add_review(page: int, kind: str, text: str | None = None, occurrence: int = 1, rect: list[float] | None = None,
               x: float | None = None, y: float | None = None, after_text: str | None = None,
               replacement: str | None = None, comment: str | None = None, relative: bool = False,
               path: str | None = None, output: str | None = None) -> dict:
    """Ajoute une marque de correction (proposition visible par l'utilisateur).
    kind : delete | replace (avec replacement) | comment (avec comment) sur `text` (n-ième occurrence)
    ou sur les mots de `rect` ; insert (texte dans replacement) au point x,y ou après `after_text`."""
    return _exec("add_review", path, output, page=page, kind=kind, text=text, occurrence=occurrence, rect=rect,
                 x=x, y=y, after_text=after_text, replacement=replacement, comment=comment, relative=relative)


@mcp.tool()
def set_review_status(page: int, id: int, status: str = "done", path: str | None = None,  # noqa: A002
                      output: str | None = None) -> dict:
    """Change le statut d'une marque de correction : open, done (traitée, verte) ou rejected (grise)."""
    return _exec("set_review_status", path, output, page=page, id=id, status=status)


@mcp.tool()
def apply_review(page: int | None = None, id: int | None = None, pages: Pages = None,  # noqa: A002
                 path: str | None = None, output: str | None = None) -> dict:
    """Applique réellement les corrections : le texte barré est supprimé du PDF et, pour un
    remplacement, le nouveau texte est écrit à sa place (même taille et couleur, police Helvetica).
    Une marque précise (page + id) ou toutes les suppressions/remplacements ouverts des pages.
    Le texte autour n'est pas décalé (limite du PDF) : vérifie avec render_page."""
    return _exec("apply_review", path, output, page=page, id=id, pages=pages)


@mcp.tool()
def app_wait_for_changes(since_revision: int | None = None, timeout: float = 120,
                         only_user: bool = True) -> dict:
    """Attend que le document ouvert dans l'appli change (par défaut : modification faite par
    l'utilisateur), jusqu'à `timeout` secondes (max 600). Renvoie la nouvelle révision, la liste des
    changements et le nombre de corrections ouvertes. Passe since_revision (champ revision de
    app_status) pour ne rien rater entre deux appels."""
    timeout = max(1.0, min(float(timeout), 600.0))
    try:
        if since_revision is None:
            since_revision = bridge.call("changes", {"since": 10**12})["revision"]
        deadline = time.time() + timeout
        while True:
            res = bridge.call("changes", {"since": since_revision})
            ch = [c for c in res["changes"] if not only_user or c["source"] == "user"]
            if ch or time.time() >= deadline:
                res["changes"] = ch
                res["timed_out"] = not ch
                return res
            time.sleep(0.5)
    except bridge.BridgeError as e:
        raise ToolError(str(e)) from e


# =========================================================================== fichiers
@mcp.tool()
def merge_pdfs(inputs: list[str | dict], output: str, open_in_app: bool = False) -> dict:
    """Fusionne des PDF (et images) dans l'ordre donné vers `output`.
    Chaque entrée : un chemin, ou {"path": "...", "pages": "1-3"} pour n'en prendre qu'une partie."""
    items = [_norm(i) if isinstance(i, str) else {**i, "path": _norm(i.get("path"))} for i in inputs]
    output = _norm(output)
    try:
        doc = core.merge(items, output)
        n = doc.page_count
        doc.close()
    except PdfError as e:
        raise ToolError(str(e)) from e
    res: dict = {"output": output, "page_count": n}
    if open_in_app:
        res["app"] = app_open(output)
    return res


@mcp.tool()
def images_to_pdf(images: list[str], output: str, page_size: str = "a4", margin: float = 0) -> dict:
    """Crée un PDF avec une image par page. page_size : a4, letter, a3, a5, image (taille de l'image)."""
    try:
        doc = core.images_to_pdf([_norm(i) for i in images], _norm(output), page_size, margin)
        n = doc.page_count
        doc.close()
    except PdfError as e:
        raise ToolError(str(e)) from e
    return {"output": _norm(output), "page_count": n}


@mcp.tool()
def split_pdf(output_dir: str, every: int = 1, path: str | None = None, basename: str = "page") -> dict:
    """Découpe le PDF en fichiers de `every` page(s) dans output_dir."""
    return _exec("split", path, output_dir=output_dir, every=every, basename=basename)


@mcp.tool()
def extract_pages(pages: Pages, output: str, path: str | None = None) -> dict:
    """Copie les pages choisies (dans l'ordre donné) dans un nouveau PDF `output`. Le document source
    n'est pas modifié."""
    return _exec("extract_pages", path, pages=pages, output=output)


# =========================================================================== pages
@mcp.tool()
def delete_pages(pages: Pages, path: str | None = None, output: str | None = None) -> dict:
    """Supprime des pages."""
    return _exec("delete_pages", path, output, pages=pages)


@mcp.tool()
def reorder_pages(order: Pages, path: str | None = None, output: str | None = None) -> dict:
    """Réorganise les pages selon `order` (nouvel ordre complet, ex. "3,1,2,4-"). Les pages absentes
    de la liste sont retirées ; une page listée deux fois est dupliquée."""
    return _exec("reorder_pages", path, output, order=order)


@mcp.tool()
def move_page(page: int, to: int, path: str | None = None, output: str | None = None) -> dict:
    """Déplace une page pour qu'elle se retrouve en position `to`."""
    return _exec("move_page", path, output, page=page, to=to)


@mcp.tool()
def rotate_pages(pages: Pages = None, angle: int = 90, path: str | None = None,
                 output: str | None = None) -> dict:
    """Fait pivoter des pages (angle multiple de 90, sens horaire ; -90 = anti-horaire)."""
    return _exec("rotate_pages", path, output, pages=pages, angle=angle)


@mcp.tool()
def duplicate_page(page: int, path: str | None = None, output: str | None = None) -> dict:
    """Duplique une page (la copie est placée juste après)."""
    return _exec("duplicate_page", path, output, page=page)


@mcp.tool()
def insert_pdf(source: str, pages: Pages = None, at: int | None = None, path: str | None = None,
               output: str | None = None) -> dict:
    """Insère les pages d'un autre PDF (ou une image) ; `at` = position de la 1re page insérée
    (absent = à la fin)."""
    return _exec("insert_pdf", path, output, source=source, pages=pages, at=at)


@mcp.tool()
def insert_blank_page(at: int | None = None, size: str = "same", path: str | None = None,
                      output: str | None = None) -> dict:
    """Insère une page blanche (size : same, a4, letter...)."""
    return _exec("insert_blank_page", path, output, at=at, size=size)


@mcp.tool()
def insert_image_page(image: str, at: int | None = None, page_size: str = "a4", margin: float = 0,
                      path: str | None = None, output: str | None = None) -> dict:
    """Ajoute une image comme NOUVELLE page. page_size : a4 (orientation auto), letter, same, image."""
    return _exec("insert_image_page", path, output, image=image, at=at, page_size=page_size, margin=margin)


@mcp.tool()
def insert_image(page: int, image: str, rect: list[float] | None = None, relative: bool = False,
                 keep_proportion: bool = True, behind: bool = False, path: str | None = None,
                 output: str | None = None) -> dict:
    """Pose une image (logo, signature, photo...) SUR une page existante, dans rect=[x0,y0,x1,y1].
    Sans rect : centrée. behind=true la place derrière le contenu. Attention : l'image fait ensuite
    partie de la page (ce n'est pas une annotation, app_undo pour l'annuler)."""
    return _exec("insert_image", path, output, page=page, image=image, rect=rect, relative=relative,
                 keep_proportion=keep_proportion, behind=behind)


@mcp.tool()
def set_metadata(title: str | None = None, author: str | None = None, subject: str | None = None,
                 keywords: str | None = None, path: str | None = None, output: str | None = None) -> dict:
    """Modifie les métadonnées (titre, auteur, sujet, mots-clés)."""
    return _exec("set_metadata", path, output, title=title, author=author, subject=subject, keywords=keywords)


# =========================================================================== annotations
@mcp.tool()
def add_text(page: int, x: float, y: float, text: str, fontsize: float = 12, color: str = "black",
             fill: str | None = None, border: str | None = None, border_width: float = 0,
             width: float | None = None, height: float | None = None, align: str = "left",
             font: str = "helv", opacity: float | None = None, relative: bool = False,
             path: str | None = None, output: str | None = None) -> dict:
    """Ajoute une zone de texte (annotation modifiable) dont le coin HAUT-GAUCHE est (x, y).
    \\n pour aller à la ligne. Taille calculée automatiquement si width/height absents.
    font : helv, times, courier. align : left, center, right. fill = couleur de fond."""
    return _exec("add_text", path, output, page=page, x=x, y=y, text=text, fontsize=fontsize, color=color,
                 fill=fill, border=border, border_width=border_width, width=width, height=height,
                 align=align, font=font, opacity=opacity, relative=relative)


@mcp.tool()
def add_arrow(page: int, x1: float, y1: float, x2: float, y2: float, color: str = "red", width: float = 2,
              head: str = "end", opacity: float | None = None, relative: bool = False,
              path: str | None = None, output: str | None = None) -> dict:
    """Flèche de (x1,y1) vers (x2,y2) (la pointe est en x2,y2). head : end, start, both."""
    return _exec("add_arrow", path, output, page=page, x1=x1, y1=y1, x2=x2, y2=y2, color=color, width=width,
                 head=head, opacity=opacity, relative=relative)


@mcp.tool()
def add_line(page: int, x1: float, y1: float, x2: float, y2: float, color: str = "red", width: float = 2,
             start: str = "none", end: str = "none", opacity: float | None = None, relative: bool = False,
             path: str | None = None, output: str | None = None) -> dict:
    """Trait. Extrémités start/end : none, arrow, open, circle, square, bar."""
    return _exec("add_line", path, output, page=page, x1=x1, y1=y1, x2=x2, y2=y2, color=color, width=width,
                 start=start, end=end, opacity=opacity, relative=relative)


@mcp.tool()
def add_rectangle(page: int, rect: list[float], color: str = "red", fill: str | None = None,
                  width: float = 2, opacity: float | None = None, relative: bool = False,
                  path: str | None = None, output: str | None = None) -> dict:
    """Rectangle (encadré) rect=[x0,y0,x1,y1]. fill = couleur de remplissage (none par défaut)."""
    return _exec("add_rectangle", path, output, page=page, rect=rect, color=color, fill=fill, width=width,
                 opacity=opacity, relative=relative)


@mcp.tool()
def add_ellipse(page: int, rect: list[float], color: str = "red", fill: str | None = None,
                width: float = 2, opacity: float | None = None, relative: bool = False,
                path: str | None = None, output: str | None = None) -> dict:
    """Ellipse / cercle inscrit dans rect=[x0,y0,x1,y1] (pour entourer quelque chose)."""
    return _exec("add_ellipse", path, output, page=page, rect=rect, color=color, fill=fill, width=width,
                 opacity=opacity, relative=relative)


@mcp.tool()
def add_freehand(page: int, strokes: list, color: str = "red", width: float = 2,
                 opacity: float | None = None, relative: bool = False, path: str | None = None,
                 output: str | None = None) -> dict:
    """Dessin à main levée : strokes = [[[x,y],[x,y],...], ...] (une liste de points par trait)."""
    return _exec("add_freehand", path, output, page=page, strokes=strokes, color=color, width=width,
                 opacity=opacity, relative=relative)


@mcp.tool()
def add_highlight(page: int, text: str | None = None, rect: list[float] | None = None,
                  kind: str = "highlight", color: str | None = None, opacity: float | None = None,
                  relative: bool = False, path: str | None = None, output: str | None = None) -> dict:
    """Surligne (kind=highlight), souligne (underline), barre (strikeout) ou ondule (squiggly)
    toutes les occurrences de `text` sur la page, ou la zone `rect`."""
    return _exec("add_highlight", path, output, page=page, text=text, rect=rect, kind=kind, color=color,
                 opacity=opacity, relative=relative)


@mcp.tool()
def add_note(page: int, x: float, y: float, text: str, icon: str = "Comment", color: str = "yellow",
             relative: bool = False, path: str | None = None, output: str | None = None) -> dict:
    """Note repliable (post-it). icon : Comment, Note, Help, Insert, Key, NewParagraph, Paragraph."""
    return _exec("add_note", path, output, page=page, x=x, y=y, text=text, icon=icon, color=color,
                 relative=relative)


@mcp.tool()
def add_permanent_text(page: int, x: float, y: float, text: str, fontsize: float = 12,
                       color: str = "black", font: str = "helv", relative: bool = False,
                       path: str | None = None, output: str | None = None) -> dict:
    """Écrit du texte directement dans la page (non modifiable ensuite, contrairement à add_text).
    (x, y) = coin haut-gauche de la 1re ligne."""
    return _exec("add_permanent_text", path, output, page=page, x=x, y=y, text=text, fontsize=fontsize,
                 color=color, font=font, relative=relative)


@mcp.tool()
def list_annotations(pages: Pages = None, path: str | None = None) -> list:
    """Liste les annotations (id, type, rectangle, contenu, couleur)."""
    return _exec("list_annotations", path, pages=pages)


@mcp.tool()
def delete_annotation(page: int, id: int, path: str | None = None, output: str | None = None) -> dict:  # noqa: A002
    """Supprime une annotation (id fourni par list_annotations ou par l'outil qui l'a créée)."""
    return _exec("delete_annotation", path, output, page=page, id=id)


@mcp.tool()
def move_annotation(page: int, id: int, dx: float, dy: float, path: str | None = None,
                    output: str | None = None) -> dict:  # noqa: A002
    """Déplace une annotation de (dx, dy) points (dy positif = vers le bas)."""
    return _exec("move_annotation", path, output, page=page, id=id, dx=dx, dy=dy)


@mcp.tool()
def set_annotation_text(page: int, id: int, text: str, path: str | None = None,  # noqa: A002
                        output: str | None = None) -> dict:
    """Remplace le texte d'une zone de texte (add_text) ou d'une note (add_note)."""
    return _exec("set_annotation_text", path, output, page=page, id=id, text=text)


@mcp.tool()
def clear_annotations(pages: Pages = None, path: str | None = None, output: str | None = None) -> dict:
    """Supprime toutes les annotations des pages indiquées (toutes par défaut)."""
    return _exec("clear_annotations", path, output, pages=pages)


@mcp.tool()
def flatten_annotations(path: str | None = None, output: str | None = None) -> dict:
    """Intègre définitivement les annotations dans les pages (elles ne sont plus modifiables)."""
    return _exec("flatten_annotations", path, output)


def main() -> None:
    mcp.run("stdio")


if __name__ == "__main__":
    main()
