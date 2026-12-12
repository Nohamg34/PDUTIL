"""Fenêtre principale de PDUtil."""
from __future__ import annotations

import base64
import os
import threading
from pathlib import Path

from PySide6.QtCore import QObject, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QActionGroup, QIcon, QKeySequence
import pymupdf as fitz
from PySide6.QtWidgets import (QApplication, QComboBox, QDockWidget, QFileDialog, QInputDialog, QLabel, QLineEdit,
                               QMainWindow, QMenu, QMessageBox, QProgressDialog, QSizePolicy, QStackedWidget,
                               QToolBar, QToolButton, QWidget)

from .. import APP_NAME, __version__, bridge, core, paths, updater
from .dialogs import PDF_FILTER, McpDialog, about_text
from .merge_dialog import MergeDialog
from .icons import app_pixmap, dot, icon
from .model import DocModel
from .review_panel import ReviewPanel
from .thumbs import ThumbList
from . import tools_dialogs as td
from .. import advanced
from .viewer import IMAGE_FILTER, PageView
from .welcome import Welcome
from .widgets import TOOL_NAMES, PropsBar

TOOL_GROUPS = [
    [("select", "V"), ("hand", "H")],
    [("text", "T"), ("arrow", "A"), ("line", "L"), ("rect", "R"), ("ellipse", "E"), ("freehand", "D"),
     ("highlight", "U"), ("note", "N"), ("image", "I"), ("eraser", "X")],
    [("strike", "B"), ("replace", "M"), ("insert", "K"), ("comment", "C")],
    [("signature", "G"), ("redact", "Y"), ("link", "J")],
]
TOOL_KEYS = [t for g in TOOL_GROUPS for t in g]


class Invoker(QObject):
    """Exécute une fonction sur le thread de l'interface et attend le résultat (pour le pont MCP)."""
    _sig = Signal(object)

    def __init__(self):
        super().__init__()
        self._sig.connect(self._run, Qt.QueuedConnection)

    def _run(self, job):
        fn, ev, box = job
        try:
            box["r"] = fn()
        except Exception as e:  # noqa: BLE001
            box["e"] = e
        finally:
            ev.set()

    def call(self, fn, timeout: float = 600):
        ev, box = threading.Event(), {}
        self._sig.emit((fn, ev, box))
        if not ev.wait(timeout):
            raise TimeoutError("L'application n'a pas répondu à temps.")
        if "e" in box:
            raise box["e"]
        return box.get("r")


class Async(QObject):
    """Lance une fonction dans un thread et renvoie le résultat via signal."""
    done = Signal(object)
    failed = Signal(str)
    progress = Signal(int, int)


class MainWindow(QMainWindow):
    def __init__(self, controller=None):
        super().__init__()
        self.controller = controller
        self.settings = paths.Settings()
        self.model = DocModel()
        self.props = PropsBar(self)
        self.view = PageView(self.model, self.props, self)
        self.thumbs = ThumbList(self.model, self)
        self.welcome = Welcome(self)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.welcome)
        self.stack.addWidget(self.view)
        self.setCentralWidget(self.stack)
        self.setAcceptDrops(True)
        self.resize(1360, 880)
        self.setWindowIcon(icon("app"))
        self.setDockOptions(QMainWindow.AnimatedDocks)

        dock = QDockWidget("Pages", self)
        dock.setObjectName("pages")
        dock.setWidget(self.thumbs)
        dock.setFeatures(QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetClosable)
        self.addDockWidget(Qt.LeftDockWidgetArea, dock)
        self.pages_dock = dock

        self.review = ReviewPanel(self.model, self)
        rdock = QDockWidget("Corrections", self)
        rdock.setObjectName("review")
        rdock.setWidget(self.review)
        rdock.setFeatures(QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetClosable)
        rdock.setMinimumWidth(300)
        self.addDockWidget(Qt.RightDockWidgetArea, rdock)
        self.review_dock = rdock
        self.review.activated.connect(self._goto_mark)

        self.bookmarks = td.BookmarksPanel(self.model, lambda: self.view.current_page(), self)
        bdock = QDockWidget("Signets", self)
        bdock.setObjectName("bookmarks")
        bdock.setWidget(self.bookmarks)
        bdock.setFeatures(QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetClosable)
        self.addDockWidget(Qt.LeftDockWidgetArea, bdock)
        self.tabifyDockWidget(self.pages_dock, bdock)
        self.pages_dock.raise_()
        self.bookmarks_dock = bdock
        self.bookmarks.activated.connect(lambda p: (self.view.goto(p), self._on_page_changed(p)))
        self.view.signatureRequested.connect(self._place_signature)
        self.view.linkRequested.connect(self._place_link)
        self.signature_spec = None

        self.welcome.openRequested.connect(self.open_dialog)
        self.welcome.mergeRequested.connect(self.merge_dialog)
        self.welcome.imagesRequested.connect(self.pdf_from_images)
        self.welcome.mcpRequested.connect(self.mcp_dialog)
        self.welcome.recentRequested.connect(self.open_path)

        self._build_actions()
        self._build_menus()
        self._build_toolbars()
        self._build_status()

        self.model.stateChanged.connect(self._update_state)
        self.view.pageChanged.connect(self._on_page_changed)
        self.view.zoomChanged.connect(self._on_zoom_changed)
        self.view.status.connect(lambda m: self.statusBar().showMessage(m, 6000))
        self.thumbs.pageActivated.connect(self.view.goto)
        self.thumbs.orderChanged.connect(self._on_order_changed)
        self.thumbs.filesDropped.connect(self._on_files_dropped_thumbs)
        self.thumbs.contextRequested.connect(self._thumb_menu)
        self.set_tool("select")
        self.resizeDocks([self.pages_dock, self.review_dock], [175, 320], Qt.Horizontal)
        self._update_state()

        # pont MCP (porté par le contrôleur de l'appli s'il existe, sinon par cette fenêtre)
        self.invoker = Invoker()
        self.bridge = None
        try:
            if controller is not None:
                port = controller.bridge_port
                if port is None:
                    raise OSError(controller.bridge_error or "pont non démarré")
            else:
                self.bridge = bridge.BridgeServer(lambda m, p: self.invoker.call(lambda: self._bridge(m, p)))
                port = self.bridge.start()
            self.bridge_port = port
            self.mcp_chip.setIcon(dot("#22c55e"))
            self.mcp_chip.setText("Claude : prêt")
            self.mcp_chip.setToolTip(f"Serveur MCP joignable (pont local, port {port}).\nClique pour connecter Claude.")
        except OSError as e:
            self.bridge_port = None
            self.mcp_chip.setIcon(dot("#ef4444"))
            self.mcp_chip.setText("Claude : indisponible")
            self.statusBar().showMessage(f"Pont MCP indisponible : {e}", 8000)

        QTimer.singleShot(2500, lambda: self.check_updates(manual=False))

    # ================================================================== construction
    def _act(self, text, slot, shortcut=None, ic=None, tip=None) -> QAction:
        a = QAction(text, self)
        if ic:
            a.setIcon(icon(ic))
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        if tip:
            a.setToolTip(tip)
        a.triggered.connect(slot)
        return a

    def _build_actions(self):
        A = self._act
        self.a_open = A("&Ouvrir…", self.open_dialog, QKeySequence.Open, "open")
        self.a_save = A("&Enregistrer", self.save, QKeySequence.Save, "save")
        self.a_save_as = A("Enregistrer &sous…", self.save_as, "Ctrl+Shift+S")
        self.a_close = A("&Fermer le document", self.close_doc, "Ctrl+W")
        self.a_merge = A("&Fusionner des PDF…", self.merge_dialog, "Ctrl+M", "merge",
                         "Fusionner plusieurs PDF / images en un seul fichier")
        self.a_from_images = A("Créer un PDF depuis des &images…", self.pdf_from_images, None, "images_pdf")
        self.a_export_img = A("E&xporter la page en image…", self.export_image, "Ctrl+Shift+E", "export",
                              "Enregistrer la page courante (ou les pages sélectionnées) en PNG / JPG")
        self.a_quit = A("&Quitter", self.close, "Ctrl+Q")
        self.a_undo = A("&Annuler", self.undo, QKeySequence.Undo, "undo")
        self.a_redo = A("&Rétablir", self.redo, "Ctrl+Y", "redo")
        self.a_del_annot = A("Supprimer l'annotation sélectionnée", self.view.delete_selected)
        self.a_insert_pdf = A("Insérer un &PDF…", self.insert_pdf_dialog)
        self.a_insert_img_page = A("Insérer une &image comme nouvelle page…", self.insert_image_page_dialog)
        self.a_insert_blank = A("Insérer une page &blanche", self.insert_blank)
        self.a_delete_pages = A("&Supprimer les pages sélectionnées", self.delete_pages, "Ctrl+Del", "delete")
        self.a_extract_sel = A("E&xtraire les pages sélectionnées…", self.extract_selected, "Ctrl+E")
        self.a_extract_range = A("Extraire des pages (plage)…", self.extract_range)
        self.a_keep_range = A("Ne garder que certaines pages…", self.keep_range)
        self.a_duplicate = A("&Dupliquer la page", self.duplicate_page, "Ctrl+D")
        self.a_rot_l = A("Pivoter à gauche", lambda: self.rotate(-90), "Ctrl+L", "rotate_left")
        self.a_rot_r = A("Pivoter à droite", lambda: self.rotate(90), "Ctrl+R", "rotate_right")
        self.a_move_up = A("Déplacer vers le haut", lambda: self.move_pages(-1), "Ctrl+Up")
        self.a_move_down = A("Déplacer vers le bas", lambda: self.move_pages(1), "Ctrl+Down")
        self.a_split = A("Diviser le PDF…", self.split_dialog)
        self.a_flatten = A("Aplatir les annotations (les rendre définitives)", self.flatten)
        self.a_clear_page = A("Effacer les annotations de la page", self.clear_page_annots)
        self.a_zoom_in = A("Zoom avant", self.view.zoom_in, QKeySequence.ZoomIn, "zoom_in")
        self.a_zoom_out = A("Zoom arrière", self.view.zoom_out, QKeySequence.ZoomOut, "zoom_out")
        self.a_fit_w = A("Ajuster à la largeur", self.view.fit_width, "Ctrl+1")
        self.a_fit_p = A("Page entière", self.view.fit_page, "Ctrl+2")
        self.a_100 = A("Taille réelle (100 %)", lambda: self.view.set_zoom(1.0), "Ctrl+0")
        self.a_mcp = A("Connecter à &Claude (MCP)…", self.mcp_dialog, None, "mcp")
        self.a_update = A("Vérifier les &mises à jour…", lambda: self.check_updates(manual=True))
        self.a_about = A("À &propos", lambda: QMessageBox.about(self, APP_NAME, about_text()))
        self.a_default = A("Ouvrir les PDF avec PDUtil par défaut…", self.set_default_reader)

        self.tool_group = QActionGroup(self)
        self.tool_actions: dict[str, QAction] = {}
        for t, key in TOOL_KEYS:
            a = QAction(icon(t), TOOL_NAMES[t], self)
            a.setStatusTip(TOOL_NAMES[t])
            a.setCheckable(True)
            a.setShortcut(QKeySequence(key))
            a.setToolTip(f"{TOOL_NAMES[t]} ({key})")
            a.triggered.connect(lambda _=False, tt=t: self.set_tool(tt))
            self.tool_group.addAction(a)
            self.tool_actions[t] = a
        self.a_escape = A("Outil sélection", lambda: self.set_tool("select"), "Esc")
        self.addAction(self.a_escape)

    def _build_menus(self):
        mb = self.menuBar()
        m = mb.addMenu("&Fichier")
        m.addActions([self.a_open])
        self.recent_menu = m.addMenu("Fichiers &récents")
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        m.addSeparator()
        m.addActions([self.a_save, self.a_save_as])
        m.addSeparator()
        m.addActions([self.a_merge, self.a_from_images, self.a_split, self.a_export_img])
        m.addSeparator()
        m.addActions([self.a_close, self.a_quit])
        m = mb.addMenu("&Édition")
        m.addActions([self.a_undo, self.a_redo])
        m.addSeparator()
        m.addAction(self.a_del_annot)
        m = mb.addMenu("&Pages")
        m.addActions([self.a_insert_pdf, self.a_insert_img_page, self.a_insert_blank])
        m.addSeparator()
        m.addActions([self.a_delete_pages, self.a_extract_sel, self.a_extract_range, self.a_keep_range,
                      self.a_duplicate])
        m.addSeparator()
        m.addActions([self.a_rot_l, self.a_rot_r, self.a_move_up, self.a_move_down])
        m = mb.addMenu("&Annotations")
        for t, _ in TOOL_GROUPS[0] + TOOL_GROUPS[1]:
            m.addAction(self.tool_actions[t])
        m.addSeparator()
        m.addActions([self.a_clear_page, self.a_flatten])
        m = mb.addMenu("&Correction")
        for t, _ in TOOL_GROUPS[2]:
            m.addAction(self.tool_actions[t])
        m.addSeparator()
        m.addAction("Rechercher et remplacer dans le texte…", self.find_replace_dialog)
        m.addAction("Retirer les marques traitées / refusées", self.clear_closed_marks)
        m.addSeparator()
        m.addAction(self.review_dock.toggleViewAction())
        m = mb.addMenu("&Outils")
        self.tools_menu = m
        T = lambda text, fn, ic=None, sc=None: (m.addAction(icon(ic), text, fn) if ic else m.addAction(text, fn)) \
            if sc is None else self._menu_act(m, text, fn, ic, sc)
        T("Numéroter les pages…", self.tool_numbers, "numbers")
        T("En-tête / pied de page…", self.tool_header)
        T("Filigrane…", self.tool_watermark, "watermark")
        m.addSeparator()
        T("Signer…", self.tool_sign, "signature")
        T("Remplir le formulaire…", self.tool_form, "form")
        m.addSeparator()
        T("Caviarder un texte partout…", self.tool_redact_text, "redact")
        T("Appliquer les caviardages (effacement définitif)…", self.tool_apply_redactions)
        m.addSeparator()
        T("Recadrer les pages…", self.tool_crop, "crop")
        T("Changer le format des pages…", self.tool_resize)
        T("Ajouter un signet ici", self.bookmarks.add, "bookmark", "Ctrl+Shift+B")
        m.addSeparator()
        T("Reconnaître le texte (OCR)…", self.tool_ocr, "ocr")
        T("Comparer avec une autre version…", self.tool_compare, "compare")
        m.addSeparator()
        T("Protéger par mot de passe…", self.tool_protect, "lock")
        self.a_unlock = T("Enregistrer sans mot de passe…", self.tool_unlock)
        T("Compresser (réduire la taille)…", self.tool_compress, "compress")
        m.aboutToShow.connect(self._tools_menu_state)
        m = mb.addMenu("&Affichage")
        m.addActions([self.a_zoom_in, self.a_zoom_out, self.a_fit_w, self.a_fit_p, self.a_100])
        m.addSeparator()
        m.addAction(self.pages_dock.toggleViewAction())
        m.addAction(self.bookmarks_dock.toggleViewAction())
        m.addAction(self.review_dock.toggleViewAction())
        m.addSeparator()
        a = m.addAction("Afficher les PDF modifiés par Claude")
        a.setCheckable(True)
        a.setChecked(self.settings.get("show_agent_files", True))
        a.setToolTip("Quand Claude modifie un fichier PDF, il s'ouvre (ou se met à jour) dans une fenêtre de lecture")
        a.toggled.connect(lambda v: self.settings.set("show_agent_files", v))
        m = mb.addMenu("&Aide")
        m.addActions([self.a_mcp, self.a_default, self.a_update, self.a_about])

    def _build_toolbars(self):
        tb = QToolBar("Principal", self)
        tb.setObjectName("header")
        tb.setMovable(False)
        tb.setIconSize(QSize(20, 20))
        tb.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        logo = QLabel()
        logo.setPixmap(app_pixmap(56))
        logo.setScaledContents(True)
        logo.setFixedSize(26, 26)
        tb.addWidget(logo)
        name = QLabel("PDUtil")
        name.setObjectName("brand")
        tb.addWidget(name)
        tb.addSeparator()
        for a, short in ((self.a_open, "Ouvrir"), (self.a_save, "Enregistrer"), (self.a_merge, "Fusionner"),
                         (self.a_export_img, "Image")):
            a.setIconText(short)
            tb.addAction(a)
        tb.addSeparator()
        icon_only = [self.a_undo, self.a_redo, self.a_zoom_out]
        tb.addActions([self.a_undo, self.a_redo])
        tb.addSeparator()
        tb.addAction(self.a_zoom_out)
        self.zoom_combo = QComboBox()
        self.zoom_combo.setEditable(True)
        self.zoom_combo.addItems(["50 %", "75 %", "100 %", "125 %", "150 %", "200 %", "300 %", "Largeur", "Page"])
        self.zoom_combo.setMinimumWidth(92)
        self.zoom_combo.activated.connect(self._zoom_combo_changed)
        self.zoom_combo.lineEdit().returnPressed.connect(self._zoom_combo_changed)
        tb.addWidget(self.zoom_combo)
        tb.addAction(self.a_zoom_in)
        tb.addSeparator()
        tb.addActions([self.a_rot_l, self.a_rot_r, self.a_delete_pages])
        icon_only += [self.a_zoom_in, self.a_rot_l, self.a_rot_r, self.a_delete_pages]
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        tb.addWidget(spacer)
        self.review_dock.toggleViewAction().setIcon(icon("review"))
        self.pages_dock.toggleViewAction().setIcon(icon("pages"))
        self.review_btn = QToolButton()
        self.review_btn.setDefaultAction(self.review_dock.toggleViewAction())
        self.review_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.review_btn.setObjectName("reviewBtn")
        tb.addWidget(self.review_btn)
        self.mcp_chip = QToolButton()
        self.mcp_chip.setObjectName("chip")
        self.mcp_chip.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.mcp_chip.setIconSize(QSize(10, 10))
        self.mcp_chip.setCursor(Qt.PointingHandCursor)
        self.mcp_chip.clicked.connect(self.mcp_dialog)
        tb.addWidget(self.mcp_chip)
        for a in icon_only:
            w = tb.widgetForAction(a)
            if w:
                w.setToolButtonStyle(Qt.ToolButtonIconOnly)
        self.addToolBar(Qt.TopToolBarArea, tb)

        self.addToolBarBreak()
        self.props.setObjectName("props")
        self.props.setMovable(False)
        self.addToolBar(Qt.TopToolBarArea, self.props)

        rail = QToolBar("Outils", self)
        rail.setObjectName("rail")
        rail.setMovable(False)
        rail.setOrientation(Qt.Vertical)
        rail.setIconSize(QSize(18, 18))
        for gi, group in enumerate(TOOL_GROUPS):
            if gi:
                rail.addSeparator()
            for t, _ in group:
                rail.addAction(self.tool_actions[t])
        self.addToolBar(Qt.LeftToolBarArea, rail)

    def _build_status(self):
        sb = self.statusBar()
        self.page_label = QLabel()
        self.zoom_label = QLabel()
        self.review_label = QLabel()
        for w in (self.review_label, self.page_label, self.zoom_label):
            w.setObjectName("statusChip")
            sb.addPermanentWidget(w)

    # ================================================================== état
    def _update_state(self):
        has = self.model.is_open
        title = f"{self.model.title}{' *' if self.model.modified else ''} — " if has else ""
        self.setWindowTitle(f"{title}{APP_NAME} {__version__}")
        for a in (self.a_save, self.a_save_as, self.a_close, self.a_insert_pdf, self.a_insert_img_page,
                  self.a_insert_blank, self.a_delete_pages, self.a_extract_sel, self.a_extract_range,
                  self.a_keep_range, self.a_duplicate, self.a_rot_l, self.a_rot_r, self.a_move_up,
                  self.a_move_down, self.a_split, self.a_flatten, self.a_clear_page, self.a_zoom_in,
                  self.a_zoom_out, self.a_fit_w, self.a_fit_p, self.a_100):
            a.setEnabled(has)
        self.a_export_img.setEnabled(has)
        self.a_undo.setEnabled(self.model.can_undo())
        self.a_redo.setEnabled(self.model.can_redo())
        if (self.stack.currentWidget() is self.view) != has:
            # écran d'accueil : on masque les panneaux ; ils reviennent à l'ouverture d'un document
            self.pages_dock.setVisible(has)
            self.review_dock.setVisible(has)
        self.stack.setCurrentWidget(self.view if has else self.welcome)
        if not has:
            self.welcome.set_recent(self.settings.get("recent", []))
        n_open = len(core.review_marks(self.model.doc, None, "open")) if has else 0
        self.review_label.setText(f"{n_open} correction(s) à faire" if n_open else "")
        self.review_label.setVisible(bool(n_open))
        self._on_page_changed(self.view.current_page())
        self._on_zoom_changed(self.view.zoom)

    def _on_page_changed(self, p: int):
        n = self.model.page_count
        self.page_label.setText(f"Page {p + 1} / {n}" if n else "Aucun document")
        if n:
            self.thumbs.set_current(p)

    def _on_zoom_changed(self, z: float):
        self.zoom_label.setText(f"{round(z * 100)} %")
        self.zoom_combo.setEditText(f"{round(z * 100)} %")

    def _zoom_combo_changed(self, *_):
        t = self.zoom_combo.currentText().strip().lower()
        if t.startswith("larg"):
            self.view.fit_width()
        elif t.startswith("page"):
            self.view.fit_page()
        else:
            try:
                self.view.set_zoom(float(t.replace("%", "").replace(",", ".").strip()) / 100)
            except ValueError:
                pass

    def set_tool(self, tool: str):
        self.tool_actions[tool].setChecked(True)
        self.view.set_tool(tool)
        self.view.setFocus()

    def _err(self, e: Exception):
        QMessageBox.warning(self, APP_NAME, str(e) if isinstance(e, core.PdfError) else f"Erreur : {e}")

    def _op(self, _name: str, /, **params):
        try:
            return self.model.op(_name, **params)
        except Exception as e:  # noqa: BLE001
            self._err(e)
            return None

    def selected_or_current(self) -> list[int]:
        sel = self.thumbs.selected_pages()
        return sel or [self.view.current_page()]

    # ================================================================== fichiers
    def maybe_save(self) -> bool:
        if not self.model.modified:
            return True
        r = QMessageBox.question(self, APP_NAME, f"Enregistrer les modifications de « {self.model.title} » ?",
                                 QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        if r == QMessageBox.Save:
            return self.save()
        return r == QMessageBox.Discard

    def open_dialog(self):
        start = str(Path(self.model.path).parent) if self.model.path else self.settings.get("last_dir", "")
        path, _ = QFileDialog.getOpenFileName(self, "Ouvrir", start, PDF_FILTER)
        if path:
            self.open_path(path)

    def open_path(self, path: str, ask: bool = True) -> bool:
        if ask and not self.maybe_save():
            return False
        password = None
        while True:
            try:
                self.model.open(path, password)
                break
            except core.PasswordRequired as e:
                pw, ok = QInputDialog.getText(self, "PDF protégé", f"{e}\nMot de passe :", QLineEdit.Password)
                if not ok:
                    return False
                password = pw
            except Exception as e:  # noqa: BLE001
                self._err(e)
                return False
        self.settings.set("last_dir", str(Path(path).parent))
        if self.model.path:
            self.settings.add_recent(self.model.path)
        self._initial_zoom()
        self.statusBar().showMessage(f"Ouvert : {path}", 4000)
        return True

    def _initial_zoom(self):
        doc = self.model.doc
        if not doc:
            return
        w = max(p.rect.width for p in doc)
        z = (self.view.viewport().width() - 60) / w
        self.view.set_zoom(max(0.5, min(1.6, z)))
        self.view.goto(0)

    def _fill_recent(self):
        self.recent_menu.clear()
        rec = [p for p in self.settings.get("recent", []) if os.path.exists(p)]
        if not rec:
            self.recent_menu.addAction("(aucun)").setEnabled(False)
        for p in rec:
            self.recent_menu.addAction(p).triggered.connect(lambda _=False, pp=p: self.open_path(pp))

    def save(self) -> bool:
        if not self.model.is_open:
            return False
        if not self.model.path:
            return self.save_as()
        try:
            self.model.save()
            self.statusBar().showMessage(f"Enregistré : {self.model.path}", 4000)
            return True
        except Exception as e:  # noqa: BLE001
            self._err(e)
            return False

    def save_as(self) -> bool:
        if not self.model.is_open:
            return False
        start = self.model.path or os.path.join(self.settings.get("last_dir", ""), "document.pdf")
        path, _ = QFileDialog.getSaveFileName(self, "Enregistrer sous", start, "PDF (*.pdf)")
        if not path:
            return False
        if not path.lower().endswith(".pdf"):
            path += ".pdf"
        try:
            self.model.save(path)
            self.settings.add_recent(self.model.path)
            return True
        except Exception as e:  # noqa: BLE001
            self._err(e)
            return False

    def close_doc(self):
        if self.maybe_save():
            self.model.close()

    def merge_dialog(self):
        initial = [self.model.path] if self.model.path and not self.model.modified else []
        dlg = MergeDialog(self, initial)
        if not dlg.exec():
            return
        if dlg.open_in_app and dlg.result_doc is not None:
            if not self.maybe_save():
                dlg.result_doc.close()
                return
            self.model.load(dlg.result_doc, None, modified=True)
            self._initial_zoom()
            self.statusBar().showMessage("Document assemblé : pense à l'enregistrer (Ctrl+S).", 8000)
        elif dlg.output:
            if QMessageBox.question(self, APP_NAME, f"PDF enregistré :\n{dlg.output}\n\nL'ouvrir ?") \
                    == QMessageBox.Yes:
                self.open_path(dlg.output)

    def pdf_from_images(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Choisir les images", "", IMAGE_FILTER)
        if not files:
            return
        if not self.maybe_save():
            return
        try:
            doc = core.images_to_pdf(files, None)
        except Exception as e:  # noqa: BLE001
            self._err(e)
            return
        self.model.load(doc, None, modified=True)
        self._initial_zoom()

    def split_dialog(self):
        n, ok = QInputDialog.getInt(self, "Diviser le PDF", "Nombre de pages par fichier :", 1, 1,
                                    max(1, self.model.page_count))
        if not ok:
            return
        d = QFileDialog.getExistingDirectory(self, "Dossier de destination",
                                             str(Path(self.model.path).parent) if self.model.path else "")
        if not d:
            return
        base = Path(self.model.path).stem if self.model.path else "page"
        res = self._op("split", output_dir=d, every=n, basename=base)
        if res:
            QMessageBox.information(self, APP_NAME, f"{len(res['files'])} fichier(s) créé(s) dans :\n{d}")

    def export_image(self):
        if not self.model.is_open:
            return
        pages = self.selected_or_current()
        dpi, ok = QInputDialog.getItem(self, "Exporter en image", "Résolution :",
                                       ["150 ppp (écran, léger)", "300 ppp (impression)", "72 ppp (aperçu)"], 0,
                                       False)
        if not ok:
            return
        dpi_v = int(dpi.split()[0])
        base = Path(self.model.path) if self.model.path else Path(self.settings.get("last_dir", "")) / "page.pdf"
        suggestion = base.with_name(f"{base.stem}_page{pages[0] + 1}.png")
        out, _ = QFileDialog.getSaveFileName(self, "Exporter en image", str(suggestion),
                                             "Image PNG (*.png);;Image JPEG (*.jpg)")
        if not out:
            return
        if Path(out).suffix.lower() not in (".png", ".jpg", ".jpeg"):
            out += ".png"
        res = self._op("export_page_image", output=out, pages=[p + 1 for p in pages], dpi=dpi_v)
        if res:
            self.statusBar().showMessage(f"{len(res['files'])} image(s) enregistrée(s) : {res['files'][0]}", 8000)

    def find_replace_dialog(self):
        if not self.model.is_open:
            return
        find, ok = QInputDialog.getText(self, "Rechercher et remplacer", "Texte à chercher (accents et casse ignorés) :")
        if not ok or not find.strip():
            return
        repl, ok = QInputDialog.getText(self, "Rechercher et remplacer",
                                        f"Remplacer « {find} » par (vide = supprimer) :")
        if not ok:
            return
        res = self._op("replace_text", find=find, replace=repl)
        if res:
            warns = [w for r in res["results"] for w in r.get("warnings", [])]
            msg = f"{res['replaced']} occurrence(s) remplacée(s)."
            if warns:
                msg += "\n\nÀ vérifier :\n• " + "\n• ".join(warns[:10])
            QMessageBox.information(self, APP_NAME, msg)

    def clear_closed_marks(self):
        if self.model.is_open:
            res = self._op("clear_review", status="closed")
            if res is not None:
                self.statusBar().showMessage(f"{res['removed']} marque(s) retirée(s).", 5000)

    # ================================================================== outils 2.0
    def _menu_act(self, menu, text, fn, ic, sc):
        a = QAction(icon(ic) if ic else QIcon(), text, self)
        a.setShortcut(QKeySequence(sc))
        a.triggered.connect(fn)
        menu.addAction(a)
        self.addAction(a)
        return a

    def _tools_menu_state(self):
        has = self.model.is_open
        for a in self.tools_menu.actions():
            a.setEnabled(has)
        self.a_unlock.setEnabled(has and bool(getattr(self.model, "password", None)))

    def _scope(self, combo) -> list[int] | None:
        return None if combo.currentData() == "all" else [p + 1 for p in self.selected_or_current()]

    def _save_target(self, title: str, suffix: str) -> str | None:
        base = Path(self.model.path) if self.model.path else Path(self.settings.get("last_dir", "")) / "document.pdf"
        out, _ = QFileDialog.getSaveFileName(self, title, str(base.with_name(base.stem + suffix + ".pdf")), PDF_FILTER)
        if out and not out.lower().endswith(".pdf"):
            out += ".pdf"
        return out or None

    def _busy(self, fn):
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            return fn()
        finally:
            QApplication.restoreOverrideCursor()

    def tool_numbers(self):
        dlg = td.PageTextDialog(True, self)
        if dlg.exec():
            self._op("add_page_numbers", pages=self._scope(dlg.scope), **dlg.values())

    def tool_header(self):
        dlg = td.PageTextDialog(False, self)
        if dlg.exec() and dlg.values()["text"].strip():
            v = dlg.values()
            self._op("add_header_footer", pages=self._scope(dlg.scope),
                     filename=Path(self.model.path).name if self.model.path else None, **v)

    def tool_watermark(self):
        dlg = td.WatermarkDialog(self)
        if dlg.exec():
            self._op("add_watermark", pages=self._scope(dlg.scope), **dlg.values())

    def tool_sign(self):
        dlg = td.SignatureDialog(self.settings, self)
        if dlg.exec():
            self.signature_spec = dlg.spec
            self.set_tool("signature")
            self.statusBar().showMessage("Clique (ou trace un cadre) à l'endroit où signer.", 8000)

    def _place_signature(self, page: int, rect: list):
        if not self.signature_spec:
            dlg = td.SignatureDialog(self.settings, self)
            if not dlg.exec():
                return
            self.signature_spec = dlg.spec
        if self._op("add_signature", page=page + 1, rect=rect, **self.signature_spec) is not None:
            self.set_tool("select")

    def _place_link(self, page: int, rect: list):
        dlg = td.LinkDialog(self.model.page_count, self)
        if dlg.exec():
            v = dlg.values()
            if v.get("url") == "":
                return
            self._op("add_link", page=page + 1, rect=rect, **v)

    def tool_form(self):
        fields = self._op("get_form_fields") or []
        dlg = td.FormDialog(fields, self)
        if dlg.exec() and fields:
            res = self._op("fill_form", values=dlg.values(), flatten=dlg.flatten.isChecked())
            if res:
                self.statusBar().showMessage(f"{len(res['filled'])} champ(s) rempli(s).", 5000)

    def tool_redact_text(self):
        text, ok = QInputDialog.getText(self, "Caviarder", "Texte à masquer partout (accents et casse ignorés) :")
        if not ok or not text.strip():
            return
        n = 0
        for p in range(self.model.page_count):
            r = self._op("mark_redaction", page=p + 1, text=text)
            n += (r or {}).get("marked", 0)
        if not n:
            QMessageBox.information(self, APP_NAME, f"« {text} » introuvable.")
            return
        self.tool_apply_redactions(found=n)

    def tool_apply_redactions(self, found: int | None = None):
        doc = self.model.doc
        n = sum(len(list(pg.annots(types=[fitz.PDF_ANNOT_REDACT]) or [])) for pg in doc)
        if not n:
            QMessageBox.information(self, APP_NAME, "Aucune zone à caviarder : utilise l'outil Caviarder (Y) ou "
                                    "« Caviarder un texte partout ».")
            return
        msg = (f"{found} occurrence(s) marquée(s) en rouge.\n\n" if found else "") + \
            f"Effacer définitivement le contenu de {n} zone(s) (texte, images, dessins) et le remplacer par un " \
            "bloc noir ?\n\nAnnulable avec Ctrl+Z tant que le fichier n'est pas enregistré."
        if QMessageBox.question(self, "Caviardage", msg) == QMessageBox.Yes:
            self._op("apply_redactions")

    def tool_crop(self):
        dlg = td.CropDialog(self)
        if dlg.exec():
            self._op("crop_pages", pages=self._scope(dlg.scope), **dlg.values())

    def tool_resize(self):
        dlg = td.ResizeDialog(self)
        if dlg.exec():
            self._op("resize_pages", pages=self._scope(dlg.scope), **dlg.values())

    def tool_ocr(self):
        ok, msg = advanced.ocr_available()
        if not ok:
            QMessageBox.warning(self, APP_NAME, msg)
            return
        if QMessageBox.question(self, "OCR", "Reconnaître le texte des pages scannées (les pages qui ont déjà du "
                                "texte sont ignorées) ?\nLe texte devient sélectionnable et cherchable.") \
                != QMessageBox.Yes:
            return
        res = self._busy(lambda: self._op("ocr"))
        if res:
            QMessageBox.information(self, APP_NAME, f"OCR terminé : {len(res['pages_ocr'])} page(s), "
                                    f"{res['words']} mot(s) reconnus."
                                    + (f"\n{len(res['skipped_with_text'])} page(s) avaient déjà du texte."
                                       if res["skipped_with_text"] else ""))

    def tool_compare(self):
        other, _ = QFileDialog.getOpenFileName(self, "Ancienne version à comparer", self.settings.get("last_dir", ""),
                                               PDF_FILTER)
        if not other:
            return
        import tempfile
        tmp = Path(tempfile.gettempdir()) / f"pdutil_compare_{os.getpid()}.pdf"
        tmp.write_bytes(self.model.doc.tobytes())
        try:
            res = self._busy(lambda: advanced.compare(other, str(tmp)))
            dlg = td.CompareDialog(res, Path(other).name, self.model.title, self)
            if dlg.exec():
                out = self._save_target("Copie annotée", "_comparaison")
                if out:
                    self._busy(lambda: advanced.compare(other, str(tmp), out))
                    if QMessageBox.question(self, APP_NAME, "Copie annotée enregistrée. L'ouvrir maintenant ?") \
                            == QMessageBox.Yes:
                        self.open_path(out)
        except core.PdfError as e:
            self._err(e)
        finally:
            try:
                tmp.unlink()
            except OSError:
                pass

    def tool_protect(self):
        dlg = td.ProtectDialog(self)
        if dlg.exec():
            out = self._save_target("Copie protégée", "_protege")
            if out and self._op("protect", output=out, **dlg.values()):
                self.statusBar().showMessage(f"Copie protégée enregistrée : {out}", 8000)

    def tool_unlock(self):
        out = self._save_target("Copie sans mot de passe", "_sans_mdp")
        if out:
            try:
                self.model.doc.save(out, garbage=1, deflate=True, encryption=fitz.PDF_ENCRYPT_NONE)
                self.statusBar().showMessage(f"Copie sans mot de passe : {out}", 8000)
            except Exception as e:  # noqa: BLE001
                self._err(e)

    def tool_compress(self):
        dlg = td.CompressDialog(self)
        if dlg.exec():
            out = self._save_target("Copie compressée", "_compresse")
            if out:
                res = self._busy(lambda: self._op("compress", output=out, **dlg.values()))
                if res:
                    QMessageBox.information(self, APP_NAME, f"Taille : {res['size_before'] / 1e6:.2f} Mo → "
                                            f"{res['size_after'] / 1e6:.2f} Mo ({res['reduction']} de moins).\n{out}")

    def _goto_mark(self, page: int, xref: int):
        self.view.ensure_page_visible(page)
        self.set_tool("select")
        self.view.select_annotation(page, xref)

    def changeEvent(self, e):  # noqa: N802
        super().changeEvent(e)

    # ================================================================== glisser-déposer
    def dragEnterEvent(self, e):  # noqa: N802
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):  # noqa: N802
        paths_ = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        paths_ = [p for p in paths_ if p.lower().endswith(".pdf") or core.is_image(p)]
        if not paths_:
            return
        if not self.model.is_open:
            if self.open_path(paths_[0]):
                self._insert_files(paths_[1:], None)
            return
        box = QMessageBox(self)
        box.setWindowTitle(APP_NAME)
        box.setText(f"{len(paths_)} fichier(s) déposé(s).")
        b_add = box.addButton("Ajouter à la fin du document", QMessageBox.AcceptRole)
        b_open = box.addButton("Ouvrir" if len(paths_) == 1 else "Ouvrir le premier", QMessageBox.ActionRole)
        box.addButton("Annuler", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is b_add:
            self._insert_files(paths_, None)
        elif box.clickedButton() is b_open:
            self.open_path(paths_[0])

    def _on_files_dropped_thumbs(self, files: list, pos: int):
        files = [p for p in files if p.lower().endswith(".pdf") or core.is_image(p)]
        if not self.model.is_open:
            if files and self.open_path(files[0]):
                self._insert_files(files[1:], None)
            return
        self._insert_files(files, pos)

    def _insert_files(self, files: list[str], pos: int | None):
        if not files:
            return

        def do(doc):
            at = pos
            for f in files:
                if core.is_image(f):
                    core.insert_image_page(doc, f, at, "a4")
                    n = 1
                else:
                    n = core.insert_pdf(doc, f, None, at)
                if at is not None:
                    at += n

        try:
            self.model.apply(do)
        except Exception as e:  # noqa: BLE001
            self._err(e)

    # ================================================================== pages
    def _on_order_changed(self, order: list):
        self._op("reorder_pages", order=[i + 1 for i in order])

    def _thumb_menu(self, gpos):
        if not self.model.is_open:
            return
        m = QMenu(self)
        m.addActions([self.a_delete_pages, self.a_extract_sel, self.a_export_img, self.a_duplicate])
        m.addSeparator()
        m.addActions([self.a_rot_l, self.a_rot_r, self.a_move_up, self.a_move_down])
        m.addSeparator()
        m.addActions([self.a_insert_pdf, self.a_insert_img_page, self.a_insert_blank])
        m.exec(gpos)

    def delete_pages(self):
        pages = self.selected_or_current()
        if len(pages) >= self.model.page_count:
            QMessageBox.information(self, APP_NAME, "Impossible de supprimer toutes les pages.")
            return
        if QMessageBox.question(self, APP_NAME, f"Supprimer {len(pages)} page(s) ?") == QMessageBox.Yes:
            self._op("delete_pages", pages=[p + 1 for p in pages])

    def _ask_output(self, suffix: str) -> str | None:
        base = Path(self.model.path) if self.model.path else Path(self.settings.get("last_dir", "")) / "document.pdf"
        path, _ = QFileDialog.getSaveFileName(self, "Enregistrer l'extrait",
                                              str(base.with_name(base.stem + suffix + ".pdf")), "PDF (*.pdf)")
        if path and not path.lower().endswith(".pdf"):
            path += ".pdf"
        return path or None

    def extract_selected(self):
        pages = self.selected_or_current()
        out = self._ask_output("_extrait")
        if out and self._op("extract_pages", pages=[p + 1 for p in pages], output=out):
            self.statusBar().showMessage(f"{len(pages)} page(s) extraite(s) vers {out}", 6000)

    def _ask_range(self, title: str) -> str | None:
        spec, ok = QInputDialog.getText(self, title, f"Pages (ex. 1-3,5,8- ; le document en a "
                                                     f"{self.model.page_count}) :")
        if not ok or not spec.strip():
            return None
        try:
            core.parse_pages(spec, self.model.page_count)
        except Exception as e:  # noqa: BLE001
            self._err(e)
            return None
        return spec

    def extract_range(self):
        spec = self._ask_range("Extraire des pages")
        if spec:
            out = self._ask_output("_extrait")
            if out and self._op("extract_pages", pages=spec, output=out):
                self.statusBar().showMessage(f"Pages extraites vers {out}", 6000)

    def keep_range(self):
        spec = self._ask_range("Ne garder que ces pages (dans cet ordre)")
        if spec:
            self._op("reorder_pages", order=spec)

    def duplicate_page(self):
        self._op("duplicate_page", page=self.view.current_page() + 1)

    def rotate(self, angle: int):
        self._op("rotate_pages", pages=[p + 1 for p in self.selected_or_current()], angle=angle)

    def move_pages(self, d: int):
        pages = self.selected_or_current()
        n = self.model.page_count
        order = list(range(n))
        if d < 0 and pages[0] == 0 or d > 0 and pages[-1] == n - 1:
            return
        for p in (pages if d < 0 else reversed(pages)):
            i = order.index(p)
            order[i], order[i + d] = order[i + d], order[i]
        if self._op("reorder_pages", order=[i + 1 for i in order]) is not None:
            new = [order.index(p) for p in pages]
            self.thumbs.clearSelection()
            for p in new:
                self.thumbs.item(p).setSelected(True)
            self.view.ensure_page_visible(new[0])

    def _insert_pos(self) -> int:
        return self.view.current_page() + 2  # après la page courante (1-based)

    def insert_pdf_dialog(self):
        path, _ = QFileDialog.getOpenFileName(self, "Insérer un PDF", "", PDF_FILTER)
        if path:
            self._op("insert_pdf", source=path, at=self._insert_pos())

    def insert_image_page_dialog(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Insérer des images comme pages", "", IMAGE_FILTER)
        if files:
            self._insert_files(files, self._insert_pos() - 1)

    def insert_blank(self):
        self._op("insert_blank_page", at=self._insert_pos())

    def flatten(self):
        if QMessageBox.question(self, APP_NAME, "Intégrer définitivement toutes les annotations aux pages ?\n"
                                "Elles ne seront plus modifiables (Ctrl+Z reste possible).") == QMessageBox.Yes:
            self._op("flatten_annotations")

    def clear_page_annots(self):
        self._op("clear_annotations", pages=[p + 1 for p in self.selected_or_current()])

    def undo(self):
        self.view.clear_selection()
        self.model.undo()

    def redo(self):
        self.view.clear_selection()
        self.model.redo()

    # ================================================================== MCP
    def mcp_dialog(self):
        McpDialog(self, self.bridge_port).exec()

    def _status(self) -> dict:
        return {"running": True, "version": __version__, "path": self.model.path,
                "title": self.model.title if self.model.is_open else None,
                "page_count": self.model.page_count, "current_page": self.view.current_page() + 1,
                "modified": self.model.modified, "can_undo": self.model.can_undo(),
                "revision": self.model.revision,
                "review_open": len(core.review_marks(self.model.doc, None, "open")) if self.model.is_open else 0}

    def _raise(self):
        from .controller import bring_to_front
        bring_to_front(self)

    def _bridge(self, method: str, p: dict):
        if method == "ping":
            return "pong"
        if method == "status":
            return self._status()
        if method == "show":
            self._raise()
            return self._status()
        if method == "changes":
            since = int(p.get("since", 0))
            return {"revision": self.model.revision, "changes": self.model.changes_since(since),
                    "review_open": len(core.review_marks(self.model.doc, None, "open")) if self.model.is_open else 0,
                    "current_page": self.view.current_page() + 1, "path": self.model.path}
        if method == "screenshot":
            from PySide6.QtCore import QBuffer, QIODevice
            self.view.render_visible()
            QApplication.processEvents()
            buf = QBuffer()
            buf.open(QIODevice.WriteOnly)
            self.grab().save(buf, "PNG")
            return base64.b64encode(bytes(buf.data())).decode("ascii")
        if method == "open_interactive":  # 2e instance de l'appli : on demande à l'utilisateur
            self._raise()
            self.open_path(p["path"], ask=True)
            return self._status()
        if method == "open":
            if self.model.modified and not p.get("discard"):
                raise core.PdfError("Le document ouvert a des modifications non enregistrées : appelle app_save "
                                    "d'abord, ou app_open avec discard_changes=true.")
            self.model.source = "claude"
            try:
                self.model.open(p["path"], p.get("password"))
            finally:
                self.model.source = "user"
            if self.model.path:
                self.settings.add_recent(self.model.path)
            self._initial_zoom()
            self._raise()
            return self._status()
        if not self.model.is_open:
            raise core.PdfError("Aucun document ouvert dans PDUtil (utilise app_open).")
        if method == "save":
            return {"saved_to": self.model.save(p.get("path"))}
        if method == "op":
            params = p.get("params") or {}
            self.model.source = "claude"
            try:
                res = self.model.op(p["name"], **params)
            finally:
                self.model.source = "user"
            page = (res or {}).get("page") if isinstance(res, dict) else None
            if page is None and isinstance(params.get("page"), int):
                page = params["page"]
            if isinstance(page, int) and page > 0:
                self.view.ensure_page_visible(page - 1)
            return res
        if method == "render":
            idx = core.parse_pages(p.get("page", 1), self.model.page_count)[0]
            data = core.render_page(self.model.doc, idx, float(p.get("zoom") or 1.0), p.get("clip"))
            return base64.b64encode(data).decode("ascii")
        if method == "goto":
            idx = core.parse_pages(p.get("page", 1), self.model.page_count)[0]
            self.view.goto(idx)
            return self._status()
        if method in ("undo", "redo"):
            self.view.clear_selection()
            self.model.source = "claude"
            try:
                fn = self.model.undo if method == "undo" else self.model.redo
                return {"undone" if method == "undo" else "redone": fn(int(p.get("steps", 1)))}
            finally:
                self.model.source = "user"
        raise core.PdfError(f"Méthode inconnue : {method}")

    # ================================================================== mises à jour
    def set_default_reader(self):
        from .. import winassoc
        if winassoc.is_default():
            QMessageBox.information(self, APP_NAME, "PDUtil est déjà le lecteur PDF par défaut : un double-clic sur "
                                    "un PDF l'ouvre dans le lecteur rapide, avec le bouton « Modifier ».")
            return
        if not winassoc.is_registered():
            QMessageBox.information(self, APP_NAME, "Réinstalle PDUtil en cochant « Associer les fichiers PDF » "
                                    "pour pouvoir le choisir comme lecteur par défaut.")
            return
        QMessageBox.information(self, APP_NAME, "Windows va te demander avec quelle application ouvrir les PDF :\n"
                                "choisis PDUtil et coche « Toujours utiliser cette application ».")
        winassoc.ask_default(int(self.winId()))

    def check_updates(self, manual: bool):
        import time
        if not manual:
            if time.time() - float(self.settings.get("last_update_check", 0)) < 6 * 3600:
                return
        self.settings.set("last_update_check", time.time())
        a = Async(self)
        a.done.connect(lambda info: self._update_found(info, manual))
        a.failed.connect(lambda msg: manual and QMessageBox.warning(
            self, APP_NAME, f"Impossible de vérifier les mises à jour :\n{msg}"))

        def work():
            try:
                a.done.emit(updater.check())
            except Exception as e:  # noqa: BLE001
                a.failed.emit(str(e))

        threading.Thread(target=work, daemon=True).start()
        self._async_keep = a

    def _update_found(self, info: dict | None, manual: bool):
        if not info:
            if manual:
                QMessageBox.information(self, APP_NAME, f"PDUtil est à jour (version {__version__}).")
            return
        notes = (info.get("notes") or "").strip()
        msg = f"La version {info['version']} est disponible (vous avez la {__version__})."
        if notes:
            msg += "\n\nNouveautés :\n" + (notes[:1200] + ("…" if len(notes) > 1200 else ""))
        if not info.get("asset_url"):
            QMessageBox.information(self, APP_NAME, msg + f"\n\nTéléchargement : {info.get('page')}")
            return
        if QMessageBox.question(self, "Mise à jour disponible", msg + "\n\nInstaller maintenant ?") \
                != QMessageBox.Yes:
            return
        if not paths.is_frozen():
            QMessageBox.information(self, APP_NAME, "Mode développement : l'installation automatique n'est "
                                                    "possible que depuis la version installée.")
            return
        if not self.maybe_save():
            return
        self._download_update(info)

    def _download_update(self, info: dict):
        dlg = QProgressDialog("Téléchargement de la mise à jour…", "Annuler", 0, 100, self)
        dlg.setWindowTitle(APP_NAME)
        dlg.setWindowModality(Qt.WindowModal)
        dlg.setMinimumDuration(0)
        a = Async(self)
        cancelled = {"v": False}
        dlg.canceled.connect(lambda: cancelled.update(v=True))
        a.progress.connect(lambda d, t: dlg.setValue(int(d * 100 / t)) if t else None)

        def finished(path):
            dlg.close()
            try:
                updater.run_installer(path)
            except OSError as e:
                QMessageBox.warning(self, APP_NAME, f"Mise à jour annulée : {e}")
                return
            self.model.modified = False  # déjà proposé d'enregistrer
            QApplication.quit()

        a.done.connect(finished)
        a.failed.connect(lambda m: (dlg.close(), QMessageBox.warning(self, APP_NAME, f"Échec : {m}")))

        def work():
            try:
                p = updater.download(info["asset_url"], info["asset_name"],
                                     lambda d, t: (a.progress.emit(d, t), not cancelled["v"])[1])
                a.done.emit(p)
            except Exception as e:  # noqa: BLE001
                a.failed.emit(str(e))

        threading.Thread(target=work, daemon=True).start()
        self._dl_keep = a

    # ================================================================== fermeture
    def closeEvent(self, e):  # noqa: N802
        if not self.maybe_save():
            e.ignore()
            return
        if self.bridge is not None:
            self.bridge.stop()
        e.accept()
