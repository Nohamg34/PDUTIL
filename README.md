# PDUtil

Boîte à outils PDF pour Windows, avec serveur MCP intégré pour Claude.

## Lecteur rapide

Un double-clic sur un PDF l'ouvre dans un **lecteur léger** (environ une seconde, quasi instantané si PDUtil est déjà
ouvert) : défilement continu, zoom (`Ctrl+molette`, `Ctrl+1` largeur, `Ctrl+2` page entière), recherche (`Ctrl+F`, `F3`),
impression (`Ctrl+P`). Le bouton **Modifier** (`Ctrl+E`) ouvre le fichier dans l'éditeur complet, à la même page.
Le lecteur se met à jour tout seul si le fichier change sur le disque.

À l'installation, cocher « Associer les fichiers PDF » (double-clic = lecteur, clic droit → **Modifier avec PDUtil**)
et, si on veut, « Choisir PDUtil comme lecteur PDF par défaut » : Windows demande de confirmer. Plus tard :
menu **Aide → Ouvrir les PDF avec PDUtil par défaut…**. En ligne de commande : `PDUtil.exe --view fichier.pdf`,
`PDUtil.exe --edit fichier.pdf` (option `--page=N`).

## Fonctions

- **Fusionner et réorganiser** (`Ctrl+M`) : grande fenêtre où toutes les pages des PDF importés s'affichent en vignettes.
  On les glisse pour changer l'ordre ou **entremêler les pages de plusieurs PDF** ; on peut y déposer des images.
  **Maintenir une image sur une autre** (une demi-seconde, le cadre devient vert « Même page ») les réunit sur une
  seule page : elles sont disposées et redimensionnées automatiquement selon leurs proportions, et restent
  déplaçables ensuite. Clic droit : pivoter, dupliquer, séparer les images, retirer. On enregistre le résultat
  ou on l'ouvre directement pour le modifier
- **Réorganiser** les pages par glisser-déposer dans le panneau des miniatures (ou `Ctrl+↑/↓`)
- **Supprimer**, **extraire**, **dupliquer**, **pivoter** des pages ; ne garder qu'une plage ; diviser un PDF
- **Annoter** : texte, flèche, trait, rectangle, ellipse, dessin libre, surlignage, note (outils `T A L R E D U N`)
  - outil Sélection (`V`) : une annotation créée reste sélectionnée ; on la **déplace** en la glissant (`Maj` = un seul axe),
    on la **redimensionne** avec ses 8 poignées (`Maj` = garder les proportions ; les images les gardent par défaut),
    on bouge les **extrémités** d'une flèche ou d'un trait (`Maj` = angles de 15°), `Alt`+glisser fait une copie,
    `Échap` annule le geste en cours ; flèches du clavier, `Suppr`, double-clic pour modifier un texte
  - clic droit sur une annotation : couleur, remplissage, épaisseur, opacité, dupliquer, copier / coller (`Ctrl+C` / `Ctrl+V`)
  - en traçant, `Maj` donne un carré, un cercle ou un trait à 15°
  - gomme (`X`), annuler/rétablir (`Ctrl+Z` / `Ctrl+Y`), aplatir les annotations
- **Images** : poser une image sur une page (outil `I`, cliquer ou tracer un cadre) ou l'ajouter comme nouvelle page ; créer un PDF depuis des images
- **Exporter** une ou plusieurs pages en image PNG / JPG (`Ctrl+Maj+E`)
- Glisser-déposer de fichiers sur la fenêtre ou dans les miniatures pour les insérer

### Menu Outils (2.0)

- **Numéroter les pages**, **en-tête / pied de page** (variables `{n}`, `{total}`, `{date}`, `{title}`, `{filename}`)
- **Filigrane** texte ou image (opacité, angle, dessus ou sous le contenu)
- **Signer** : signature dessinée, écrite ou importée (fond blanc rendu transparent), avec date et mention ;
  outil `G` pour la placer. Les signatures dessinées sont gardées pour la prochaine fois
- **Remplir un formulaire** (texte, cases, boutons radio, listes), avec option pour le figer
- **Caviarder** (outil `Y` ou « Caviarder un texte partout ») : effacement définitif du texte, des images et des dessins
- **Recadrer** les pages, **changer leur format** (A4, A3, A5, Letter, Legal)
- **Signets** (panneau à gauche, `Ctrl+Maj+B`) et **liens** (outil `J`, vers une page ou une adresse web/e-mail)
- **OCR** des pages scannées (OCR intégré à Windows) : le texte devient sélectionnable et cherchable
- **Comparer** avec une autre version : liste des différences et copie annotée (ajouts en vert, suppressions en rouge)
- **Protéger par mot de passe** (AES-256, droits d'impression / copie / modification), ouvrir un PDF protégé,
  l'enregistrer sans mot de passe
- **Compresser** (images ré-échantillonnées, polices réduites)
- **Rechercher et remplacer** dans le texte du PDF (menu Correction), en gardant la police, la taille et la couleur ;
  accents et majuscules ignorés pour la recherche

## Mode correction

Outils de la barre de gauche (menu **Correction**) : **Barrer** `B` (texte à supprimer, barré rouge),
**Remplacer** `M` (barré orange + nouveau texte), **Insérer** `K` (signe ^ bleu), **Commenter** `C` (surlignage violet).
Les demandes s'affichent dans le panneau **Corrections** (à droite) : *Appliquer* supprime ou remplace réellement le texte
dans le PDF, *Traité* / *Refuser* changent le statut. Ce sont des annotations PDF standard, visibles dans tout lecteur.

Claude les lit avec `get_review`, les applique (`apply_review`) ou propose les siennes (`add_review`), et peut suivre
tes modifications en direct avec `app_wait_for_changes`.

## Serveur MCP

`pdutil-mcp.exe` (installé à côté de `PDUtil.exe`) est un serveur MCP stdio. Menu **Aide → Connecter à Claude (MCP)**
configure Claude Desktop (tous les emplacements de config détectés, y compris `%LOCALAPPDATA%\Claude-Data\…`,
avec vérification après écriture ; quitte Claude Desktop avant) et/ou Claude Code. Manuellement :

```powershell
claude mcp add --scope user pdutil -- "C:\Program Files\PDUtil\pdutil-mcp.exe"
```

Chaque outil d'édition accepte un `path` : avec, il travaille sur le fichier ; sans, il agit en direct sur le document
ouvert dans l'application (le serveur lance l'application si besoin via `app_open`). `render_page` et `app_screenshot`
permettent à Claude de voir le résultat.

Quand Claude modifie ou crée un fichier PDF, **il s'affiche automatiquement** dans le lecteur PDUtil (ou se recharge
s'il est déjà ouvert, y compris dans l'éditeur quand il n'y a pas de modifications en cours). Désactivable dans
**Affichage → Afficher les PDF modifiés par Claude**. `assemble_pdf` construit un PDF page par page (pages de
plusieurs fichiers entremêlées, plusieurs images sur une même page).

## Mises à jour

L'application vérifie au démarrage (au plus toutes les 6 h) la dernière release de
[Nohamg34/PDUTIL](https://github.com/Nohamg34/PDUTIL/releases), télécharge l'installateur, l'exécute en silencieux
et se relance (Windows demande l'autorisation administrateur, l'appli étant dans Program Files). Menu **Aide → Vérifier les mises à jour** pour forcer la vérification.

Publier une version :

```powershell
.\release.ps1 1.1.0 "Description des changements"
```

Le script met à jour `pdutil/__init__.py`, commit, crée le tag `v1.1.0` et pousse ; le workflow GitHub Actions
`.github/workflows/release.yml` construit l'installateur et crée la release.

## Développement

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements-build.txt
.venv\Scripts\python run_gui.py        # l'application
.venv\Scripts\python run_mcp.py        # le serveur MCP
.\build.ps1                            # dist\PDUtil-Setup-<version>.exe (nécessite Inno Setup 6)
```

Structure : `pdutil/core.py` (moteur PyMuPDF), `pdutil/ops.py` (opérations communes app + MCP),
`pdutil/mcp_server.py`, `pdutil/bridge.py` (pont local app ↔ MCP), `pdutil/updater.py`, `pdutil/gui/` (interface Qt).

Licence des dépendances : PyMuPDF est sous AGPL-3.0, PySide6 sous LGPL-3.0.
