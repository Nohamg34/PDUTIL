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
from . import advanced
from .ops import OPS, run_op

INSTRUCTIONS = """PDUtil : outils PDF (fusion, réorganisation, suppression/extraction de pages, annotations,
images) qui fonctionnent sur des fichiers OU en direct dans l'application PDUtil ouverte.

- Pages numérotées à partir de 1. Sélections : 3, "1-3,5", "4-" (jusqu'à la fin), "last", -1, [1,3].
- Coordonnées en points PDF (1/72 pouce), origine en HAUT à gauche de la page telle qu'elle s'affiche.
  Avec relative=true, les coordonnées sont des fractions 0..1 de la largeur/hauteur de la page.
  Utilise pdf_info pour connaître la taille des pages et render_page pour voir le résultat.
- Sans `path`, l'outil agit sur le document ouvert dans l'appli (l'utilisateur voit les changements ;
  rien n'est écrit sur disque avant app_save). Avec `path`, le fichier est modifié (ou copié vers `output`).
- Couleurs : "#ff0000", noms CSS ("red", "lightyellow", "navy"…), "rouge"/"bleu"/"jaune"…, "none" = transparent.
- Les id d'annotation renvoyés restent valables après enregistrement (fichier ou appli).
- Après une annotation, vérifie avec render_page ; corrige avec move_annotation / delete_annotation / app_undo.
- MODE CORRECTION : l'utilisateur marque dans l'appli ce qu'il veut supprimer (barré rouge), remplacer
  (barré orange + nouveau texte), insérer (signe ^ bleu) ou commenter (surlignage violet). Lis ces demandes
  avec get_review (texte visé + remplacement/commentaire), applique-les (apply_review, ou tes propres
  modifications) puis marque-les traitées avec set_review_status. Tu peux aussi proposer tes corrections
  avec add_review. app_wait_for_changes attend que l'utilisateur modifie quelque chose dans l'appli.
- Aussi : replace_text (rechercher/remplacer), add_page_numbers, add_header_footer, add_watermark,
  get_form_fields/fill_form, add_signature, redact (caviardage définitif), crop_pages/resize_pages,
  signets (get/add/delete/set_bookmarks), liens (list/add/delete_link), compare_pdfs, ocr (scans),
  protect_pdf/unlock_pdf (mot de passe), compress_pdf, assemble_pdf (pages de plusieurs PDF entremêlées,
  plusieurs images réunies sur une même page).
- Quand tu modifies ou crées un fichier PDF (avec `path`/`output`), il s'affiche automatiquement chez
  l'utilisateur dans le lecteur PDUtil (ou se met à jour s'il est déjà ouvert) : inutile d'appeler app_open
  juste pour le lui montrer.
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
                page = params.get("page") if isinstance(params.get("page"), int) else None
                _show(res, output or path, page)
                return res
            doc = core.open_doc(path)
            try:
                res = run_op(doc, name, params)
            finally:
                doc.close()
            if name in SHOW_OUTPUT_OPS and isinstance(res, dict):
                _show(res, params.get("output"))
            return res
        return bridge.call("op", {"name": name, "params": params})
    except (PdfError, bridge.BridgeError) as e:
        msg = str(e)
        if isinstance(e, bridge.BridgeError) and not path:
            msg += " Passe `path` pour travailler sur un fichier, ou ouvre un document avec app_open."
        raise ToolError(msg) from e


# opérations « fichier » qui écrivent un nouveau PDF dans `output` (protect : il faudrait le mot de passe)
SHOW_OUTPUT_OPS = {"extract_pages", "compress"}


def _show(res: dict | None, target: str | None, page: int | None = None) -> None:
    """Montre à l'utilisateur le PDF que l'agent vient d'écrire : le lecteur PDUtil s'ouvre (ou se met
    à jour s'il l'affiche déjà). Désactivable dans l'appli (Affichage) ou avec PDUTIL_NO_SHOW=1."""
    if not target or not str(target).lower().endswith(".pdf") or not os.path.isfile(target):
        return
    if os.environ.get("PDUTIL_NO_SHOW") == "1":
        return
    try:
        if not paths.Settings().get("show_agent_files", True):
            return
    except Exception:  # noqa: BLE001
        pass
    p0 = max(0, page - 1) if isinstance(page, int) and page > 0 else None
    shown = None
    try:
        if bridge.is_running():
            shown = (bridge.call("view", {"path": target, "page": p0, "source": "agent"}, timeout=30) or {}).get("shown")
        else:
            args = ["--view", target] + ([f"--page={p0 + 1}"] if p0 is not None else [])
            flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            subprocess.Popen(paths.gui_command(*args), close_fds=True, creationflags=flags,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            # on attend le pont pour que l'appel suivant réutilise cette fenêtre au lieu d'en relancer une
            deadline = time.time() + 12
            while time.time() < deadline and not bridge.is_running():
                time.sleep(0.25)
            shown = "reader"
    except Exception:  # noqa: BLE001  (l'affichage ne doit jamais faire échouer l'outil)
        shown = None
    if res is not None and shown:
        res["shown_to_user"] = shown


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
def app_open(path: str | None = None, discard_changes: bool = False, password: str | None = None) -> dict:
    """Ouvre un PDF (ou une image) dans l'application PDUtil, en la lançant si besoin.
    Sans path, lance simplement l'application. password : pour un PDF protégé. Si le document affiché a des modifications non
    enregistrées, l'ouverture est refusée sauf discard_changes=true (ou appelle app_save avant)."""
    path = _norm(path)
    if path and not os.path.exists(path):
        raise ToolError(f"Fichier introuvable : {path}")
    if not bridge.is_running():
        _launch_app(None if password else path)
        if path and password:
            # fichier protégé : on attend que l'appli réponde puis on l'ouvre avec le mot de passe
            for _ in range(30):
                try:
                    bridge.call("status", timeout=5)
                    break
                except bridge.BridgeError:
                    time.sleep(0.3)
            try:
                return bridge.call("open", {"path": path, "discard": True, "password": password})
            except bridge.BridgeError as e:
                raise ToolError(str(e)) from e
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
            return bridge.call("open", {"path": path, "discard": discard_changes, "password": password})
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
    """Cherche un texte (casse, accents et retours à la ligne ignorés : « reparer » trouve « réparer »).
    Renvoie la page, le rectangle [x0,y0,x1,y1] de chaque occurrence, le texte trouvé et, si
    l'occurrence est sur plusieurs lignes, `rects` (un rectangle par ligne)."""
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
                 reflow: str = "auto", path: str | None = None, output: str | None = None) -> dict:
    """Applique réellement les corrections dans le texte du PDF : suppressions, remplacements ET
    insertions. Le nouveau texte reprend le style d'origine (taille, couleur, gras, italique, famille).
    Une marque précise (page + id) ou toutes les marques ouvertes des pages indiquées.
    reflow : auto (si le texte ne tient pas, ou s'il resterait un grand blanc, la fin du paragraphe est
    recomposée et les lignes remontent/descendent), always, never (sur place uniquement).
    Le résultat donne la méthode, le style, et des `warnings` (débordement sur le contenu en dessous,
    blanc laissé en fin de paragraphe). Vérifie avec render_page."""
    return _exec("apply_review", path, output, page=page, id=id, pages=pages, reflow=reflow)


@mcp.tool()
def replace_text(find: str, replace: str, pages: Pages = None, occurrence: int | None = None,
                 reflow: str = "auto", path: str | None = None, output: str | None = None) -> dict:
    """Rechercher / remplacer directement dans le texte du PDF (toutes les occurrences, ou la n-ième).
    Recherche au caractère près (« R34 » ne touche pas « ×2 » qui suit), accents/casse ignorés,
    peut couvrir plusieurs lignes. Le style d'origine est conservé. replace="" supprime.
    Même logique de recomposition que apply_review (reflow)."""
    return _exec("replace_text", path, output, find=find, replace=replace, pages=pages,
                 occurrence=occurrence, reflow=reflow)


@mcp.tool()
def clear_review(pages: Pages = None, status: str = "done", path: str | None = None,
                 output: str | None = None) -> dict:
    """Retire du PDF les marques de correction : status done (traitées, défaut), rejected,
    closed (traitées + refusées), open ou all."""
    return _exec("clear_review", path, output, pages=pages, status=status)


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
    else:
        _show(res, output)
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
    res = {"output": _norm(output), "page_count": n}
    _show(res, res["output"])
    return res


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
                 keep_proportion: bool = True, behind: bool = False, movable: bool = False,
                 path: str | None = None, output: str | None = None) -> dict:
    """Pose une image (logo, signature, photo...) SUR une page existante, dans rect=[x0,y0,x1,y1].
    Sans rect : centrée. behind=true la place derrière le contenu. Par défaut l'image fait partie de la
    page ; movable=true la pose comme annotation (renvoie un id) que l'on peut ensuite déplacer,
    redimensionner (resize_annotation) ou supprimer."""
    return _exec("insert_image", path, output, page=page, image=image, rect=rect, relative=relative,
                 keep_proportion=keep_proportion, behind=behind, movable=movable)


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
                       color: str = "black", font: str = "helv", bold: bool = False, italic: bool = False,
                       align: str = "left", width: float | None = None, relative: bool = False,
                       path: str | None = None, output: str | None = None) -> dict:
    """Écrit du texte directement dans la page (non modifiable ensuite, contrairement à add_text).
    (x, y) = coin haut-gauche de la 1re ligne ; \n pour aller à la ligne ; width = largeur max (retour
    à la ligne automatique) ; align left/center/right. Polices complètes (€, œ, —, ✓…) :
    font = helv/arial, times, courier, calibri, verdana, georgia, tahoma, segoe ; bold / italic."""
    return _exec("add_permanent_text", path, output, page=page, x=x, y=y, text=text, fontsize=fontsize,
                 color=color, font=font, bold=bold, italic=italic, align=align, width=width,
                 relative=relative)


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
def resize_annotation(page: int, id: int, rect: list[float], relative: bool = False,  # noqa: A002
                      path: str | None = None, output: str | None = None) -> dict:
    """Redimensionne / repositionne une annotation pour qu'elle occupe rect=[x0,y0,x1,y1] (rectangle,
    ellipse, zone de texte, image, dessin mis à l'échelle). Renvoie l'id (il peut changer)."""
    return _exec("resize_annotation", path, output, page=page, id=id, rect=rect, relative=relative)


@mcp.tool()
def set_line_points(page: int, id: int, x1: float, y1: float, x2: float, y2: float,  # noqa: A002
                    relative: bool = False, path: str | None = None, output: str | None = None) -> dict:
    """Change les extrémités d'une ligne ou d'une flèche (la pointe reste du côté (x2, y2) si elle y était)."""
    return _exec("set_line_points", path, output, page=page, id=id, x1=x1, y1=y1, x2=x2, y2=y2,
                 relative=relative)


@mcp.tool()
def set_annotation_style(page: int, id: int, color: str | None = None, fill: str | None = None,  # noqa: A002
                         width: float | None = None, opacity: float | None = None, path: str | None = None,
                         output: str | None = None) -> dict:
    """Change l'apparence d'une annotation : color (trait, ou texte pour une zone de texte), fill (fond ;
    "none" = transparent), width (épaisseur du trait), opacity (0..1)."""
    return _exec("set_annotation_style", path, output, page=page, id=id, color=color, fill=fill, width=width,
                 opacity=opacity)


@mcp.tool()
def duplicate_annotation(page: int, id: int, to_page: int | None = None, dx: float | None = None,  # noqa: A002
                         dy: float | None = None, path: str | None = None, output: str | None = None) -> dict:
    """Copie une annotation : sur la même page (décalée de 14 pt par défaut) ou sur to_page (même endroit
    par défaut), puis décalée de (dx, dy)."""
    return _exec("duplicate_annotation", path, output, page=page, id=id, to_page=to_page, dx=dx, dy=dy)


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


# =========================================================================== 2.0
@mcp.tool()
def protect_pdf(output: str, password: str, owner_password: str | None = None, allow_print: bool = True,
                allow_copy: bool = True, allow_edit: bool = False, path: str | None = None) -> dict:
    """Enregistre une copie chiffrée (AES-256) protégée par mot de passe dans `output`.
    owner_password : mot de passe « propriétaire » (droits), sinon dérivé du mot de passe.
    Sans path : le document ouvert dans l'appli."""
    return _exec("protect", path, None, output=output, password=password, owner_password=owner_password,
                 allow_print=allow_print, allow_copy=allow_copy, allow_edit=allow_edit)


@mcp.tool()
def unlock_pdf(path: str, password: str, output: str) -> dict:
    """Retire le mot de passe d'un PDF (il faut le connaître) et enregistre la copie dans `output`."""
    try:
        res = advanced.unlock(_norm(path), password, _norm(output))
    except PdfError as e:
        raise ToolError(str(e)) from e
    _show(res if isinstance(res, dict) else None, _norm(output))
    return res


@mcp.tool()
def compress_pdf(output: str, image_dpi: int = 150, image_quality: int = 75, grayscale: bool = False,
                 remove_metadata: bool = False, path: str | None = None) -> dict:
    """Enregistre une copie allégée dans `output` (images ré-échantillonnées à image_dpi, qualité JPEG
    image_quality, polices réduites, objets nettoyés). Renvoie les tailles avant/après.
    Repères : 150 dpi / 75 = écran et e-mail ; 100 dpi / 60 = très léger ; 200 dpi / 85 = impression."""
    return _exec("compress", path, None, output=output, image_dpi=image_dpi, image_quality=image_quality,
                 grayscale=grayscale, remove_metadata=remove_metadata)


@mcp.tool()
def add_page_numbers(pages: Pages = None, format: str = "{n} / {total}", position: str = "bottom-center",  # noqa: A002
                     fontsize: float = 9, color: str = "#444444", margin: float = 24, start_number: int = 1,
                     skip_first: bool = False, path: str | None = None, output: str | None = None) -> dict:
    """Numérote les pages (texte intégré à la page). format : « {n} / {total} », « Page {n} »…
    position : top-left|top-center|top-right|bottom-left|bottom-center|bottom-right.
    skip_first : pas de numéro sur la 1re page (page de garde)."""
    return _exec("add_page_numbers", path, output, pages=pages, format=format, position=position,
                 fontsize=fontsize, color=color, margin=margin, start_number=start_number, skip_first=skip_first)


@mcp.tool()
def add_header_footer(text: str, position: str = "top-center", pages: Pages = None, fontsize: float = 9,
                      color: str = "#444444", margin: float = 24, font: str = "helv", bold: bool = False,
                      italic: bool = False, skip_first: bool = False, path: str | None = None,
                      output: str | None = None) -> dict:
    """En-tête ou pied de page répété sur chaque page. Variables : {n}, {total}, {date}, {title},
    {author}, {filename}. \n pour plusieurs lignes. Une position par appel (appelle plusieurs fois
    pour gauche + droite)."""
    return _exec("add_header_footer", path, output, text=text, position=position, pages=pages, fontsize=fontsize,
                 color=color, margin=margin, font=font, bold=bold, italic=italic, skip_first=skip_first,
                 filename=os.path.basename(path) if path else None)


@mcp.tool()
def add_watermark(text: str | None = None, image: str | None = None, pages: Pages = None,
                  fontsize: float | None = None, color: str = "#9e9e9e", opacity: float = 0.25, angle: float = 45,
                  behind: bool = False, scale: float = 0.6, path: str | None = None,
                  output: str | None = None) -> dict:
    """Filigrane centré sur chaque page : texte en diagonale (« BROUILLON », « DEVIS »… ; taille auto si
    fontsize absent) ou image (scale = fraction de la largeur). opacity 0..1 ; behind = sous le contenu."""
    return _exec("add_watermark", path, output, text=text, image=image, pages=pages, fontsize=fontsize,
                 color=color, opacity=opacity, angle=angle, behind=behind, scale=scale)


@mcp.tool()
def get_form_fields(pages: Pages = None, path: str | None = None) -> list:
    """Liste les champs de formulaire : nom, type (text, checkbox, radio, combobox, listbox…), valeur,
    options, rectangle."""
    return _exec("get_form_fields", path, pages=pages)


@mcp.tool()
def fill_form(values: dict, flatten: bool = False, path: str | None = None, output: str | None = None) -> dict:
    """Remplit le formulaire : values = {"nom_du_champ": valeur}. Cases à cocher : true/false.
    Radio : valeur « on » du bouton (voir get_form_fields). flatten=true fige le formulaire."""
    return _exec("fill_form", path, output, values=values, flatten=flatten)


@mcp.tool()
def add_signature(page: int, x: float | None = None, y: float | None = None, width: float = 180,
                  height: float = 70, image: str | None = None, name: str | None = None, date: bool = True,
                  date_text: str | None = None, label: str | None = None, color: str = "#1a237e",
                  relative: bool = False, path: str | None = None, output: str | None = None) -> dict:
    """Signature visible dans la zone (x, y, width, height) : image (fond blanc rendu transparent) ou
    `name` écrit en écriture manuscrite ; date « Signé le JJ/MM/AAAA » dessous (date_text pour la
    personnaliser) et `label` optionnel (« Le client »). Signature visuelle, pas un certificat."""
    return _exec("add_signature", path, output, page=page, x=x, y=y, width=width, height=height, image=image,
                 name=name, date=date, date_text=date_text, label=label, color=color, relative=relative)


@mcp.tool()
def redact(text: str | None = None, pages: Pages = None, rects: list[dict] | None = None, images: bool = True,
           scrub_metadata: bool = False, path: str | None = None, output: str | None = None) -> dict:
    """VRAI caviardage, définitif : efface le texte (toutes les occurrences de `text`, accents/casse
    ignorés) et/ou les zones rects=[{"page":1,"rect":[x0,y0,x1,y1]}], images et dessins compris, et met
    un bloc noir. scrub_metadata efface aussi titre/auteur. Irréversible une fois enregistré."""
    return _exec("redact", path, output, text=text, pages=pages, rects=rects, images=images,
                 scrub_metadata=scrub_metadata)


@mcp.tool()
def mark_redaction(page: int, rect: list[float] | None = None, text: str | None = None, relative: bool = False,
                   path: str | None = None, output: str | None = None) -> dict:
    """Marque une zone ou un texte à caviarder SANS l'effacer encore (cadre rouge visible par
    l'utilisateur). apply_redactions efface ensuite pour de bon."""
    return _exec("mark_redaction", path, output, page=page, rect=rect, text=text, relative=relative)


@mcp.tool()
def apply_redactions(pages: Pages = None, images: bool = True, scrub_metadata: bool = False,
                     path: str | None = None, output: str | None = None) -> dict:
    """Applique les caviardages marqués : le contenu dessous est effacé définitivement."""
    return _exec("apply_redactions", path, output, pages=pages, images=images, scrub_metadata=scrub_metadata)


@mcp.tool()
def crop_pages(pages: Pages = None, margins: list[float] | None = None, rect: list[float] | None = None,
               relative: bool = False, path: str | None = None, output: str | None = None) -> dict:
    """Recadre les pages : margins = [gauche, haut, droite, bas] à retirer (points), ou rect = zone à
    garder [x0,y0,x1,y1]. Réversible tant que le contenu n'est pas modifié (rien n'est effacé)."""
    return _exec("crop_pages", path, output, pages=pages, margins=margins, rect=rect, relative=relative)


@mcp.tool()
def resize_pages(pages: Pages = None, size: str | list[float] = "a4", orientation: str = "auto",
                 path: str | None = None, output: str | None = None) -> dict:
    """Change le format des pages (a4, a3, a5, letter, legal ou [largeur, hauteur] en points) : le contenu
    est mis à l'échelle et centré. orientation : auto, portrait, landscape. Les annotations sont figées."""
    return _exec("resize_pages", path, output, pages=pages, size=size, orientation=orientation)


@mcp.tool()
def get_bookmarks(path: str | None = None) -> list:
    """Signets (table des matières) : index, niveau, titre, page."""
    return _exec("get_bookmarks", path)


@mcp.tool()
def set_bookmarks(entries: list, path: str | None = None, output: str | None = None) -> dict:
    """Remplace tous les signets : entries = [{"level":1,"title":"Intro","page":1}, …]."""
    return _exec("set_bookmarks", path, output, entries=entries)


@mcp.tool()
def add_bookmark(title: str, page: int, level: int = 1, path: str | None = None,
                 output: str | None = None) -> dict:
    """Ajoute un signet vers une page (rangé dans l'ordre des pages). level 2 = sous-signet."""
    return _exec("add_bookmark", path, output, title=title, page=page, level=level)


@mcp.tool()
def delete_bookmark(index: int, path: str | None = None, output: str | None = None) -> dict:
    """Supprime un signet (index donné par get_bookmarks)."""
    return _exec("delete_bookmark", path, output, index=index)


@mcp.tool()
def list_links(pages: Pages = None, path: str | None = None) -> list:
    """Liens des pages : rectangle, url ou page de destination."""
    return _exec("list_links", path, pages=pages)


@mcp.tool()
def add_link(page: int, rect: list[float], url: str | None = None, to_page: int | None = None,
             border: bool = False, relative: bool = False, path: str | None = None,
             output: str | None = None) -> dict:
    """Rend une zone cliquable : vers une adresse web / e-mail (url) ou une page du document (to_page).
    Astuce : search_text donne le rectangle d'un texte à transformer en lien."""
    return _exec("add_link", path, output, page=page, rect=rect, url=url, to_page=to_page, border=border,
                 relative=relative)


@mcp.tool()
def delete_link(page: int, index: int, path: str | None = None, output: str | None = None) -> dict:
    """Supprime un lien (index donné par list_links)."""
    return _exec("delete_link", path, output, page=page, index=index)


@mcp.tool()
def assemble_pdf(items: list[dict], output: str, page_size: str = "a4") -> dict:
    """Construit un PDF page par page à partir de plusieurs PDF et images, dans l'ordre donné (pour
    entremêler des pages de différents fichiers). items :
    {"path": "a.pdf", "page": 2} une page d'un PDF · {"path": "photo.jpg"} une image sur sa propre page ·
    {"images": ["a.jpg", "b.png", "c.jpg"]} plusieurs images sur UNE page, disposées et redimensionnées
    automatiquement selon leurs proportions (déplaçables ensuite) · "rotate": 90/180/270 en option.
    page_size : a4 (orientation choisie automatiquement), letter, a3, a5, image."""
    norm = []
    for it in items:
        d = dict(it)
        if d.get("path"):
            d["path"] = _norm(d["path"])
        if d.get("images"):
            d["images"] = [_norm(x) for x in d["images"]]
        norm.append(d)
    try:
        out = _norm(output)
        doc = core.assemble(norm, out, page_size=page_size)
        n = doc.page_count
        doc.close()
    except PdfError as e:
        raise ToolError(str(e)) from e
    res = {"output": out, "page_count": n}
    _show(res, out)
    return res


@mcp.tool()
def compare_pdfs(path_a: str, path_b: str, output: str | None = None) -> dict:
    """Compare deux versions d'un PDF (A = ancienne, B = nouvelle) : texte mot à mot (ajouté, supprimé,
    modifié, avec le rectangle dans B) et changements visuels par page. Avec `output`, enregistre une
    copie de B annotée : ajouts/modifications surlignés en vert, suppressions en notes rouges."""
    try:
        res = advanced.compare(_norm(path_a), _norm(path_b), _norm(output) if output else None)
    except PdfError as e:
        raise ToolError(str(e)) from e
    if output:
        _show(res, _norm(output))
    return res


@mcp.tool()
def ocr(pages: Pages = None, language: str = "fr-FR", dpi: int = 300, force: bool = False,
        path: str | None = None, output: str | None = None) -> dict:
    """Reconnaissance de texte (OCR intégré à Windows) sur les pages scannées : ajoute une couche de texte
    invisible, sélectionnable et cherchable. Les pages qui ont déjà du texte sont ignorées sauf force.
    language : fr-FR, en-US… (langues OCR installées dans Windows)."""
    return _exec("ocr", path, output, pages=pages, language=language, dpi=dpi, force=force)


def main() -> None:
    mcp.run("stdio")


if __name__ == "__main__":
    main()
