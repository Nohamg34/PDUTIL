# PDUtil

Boîte à outils PDF pour Windows, avec serveur MCP intégré pour Claude.

## Fonctions

- **Fusionner** plusieurs PDF et images (en choisissant les pages de chaque fichier) — `Ctrl+M`
- **Réorganiser** les pages par glisser-déposer dans le panneau des miniatures (ou `Ctrl+↑/↓`)
- **Supprimer**, **extraire**, **dupliquer**, **pivoter** des pages ; ne garder qu'une plage ; diviser un PDF
- **Annoter** : texte, flèche, trait, rectangle, ellipse, dessin libre, surlignage, note (outils `T A L R E D U N`)
  - outil Sélection (`V`) : déplacer à la souris ou aux flèches du clavier, `Suppr` pour effacer, double-clic pour modifier un texte
  - gomme (`X`), annuler/rétablir (`Ctrl+Z` / `Ctrl+Y`), aplatir les annotations
- **Images** : poser une image sur une page (outil `I`, cliquer ou tracer un cadre) ou l'ajouter comme nouvelle page ; créer un PDF depuis des images
- **Exporter** une ou plusieurs pages en image PNG / JPG (`Ctrl+Maj+E`)
- Glisser-déposer de fichiers sur la fenêtre ou dans les miniatures pour les insérer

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
