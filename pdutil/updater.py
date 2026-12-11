"""Mises à jour automatiques via les Releases GitHub.

Chaque release GitHub doit contenir un installateur nommé "PDUtil-Setup-<version>.exe".
L'appli compare le tag de la dernière release (ex. v1.2.0) à sa version, télécharge
l'installateur puis le lance en mode silencieux ; l'installateur relance PDUtil.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import urllib.error
import urllib.request
from typing import Callable

from . import GITHUB_REPO, __version__

API = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
HEADERS = {"User-Agent": "PDUtil-Updater", "Accept": "application/vnd.github+json"}


def parse_version(v: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", v or "")
    return tuple(int(n) for n in nums[:4]) or (0,)


def is_newer(remote: str, local: str = __version__) -> bool:
    return parse_version(remote) > parse_version(local)


def check(timeout: float = 10) -> dict | None:
    """Renvoie les infos de la nouvelle version si elle existe, sinon None. Lève en cas d'erreur réseau."""
    req = urllib.request.Request(API, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None  # aucune release publiée (ou dépôt privé)
        raise
    tag = data.get("tag_name", "")
    if not is_newer(tag):
        return None
    asset = next((a for a in data.get("assets", [])
                  if a.get("name", "").lower().endswith(".exe") and "setup" in a.get("name", "").lower()), None)
    return {
        "version": tag.lstrip("vV"),
        "notes": data.get("body") or "",
        "page": data.get("html_url"),
        "asset_url": asset.get("browser_download_url") if asset else None,
        "asset_name": asset.get("name") if asset else None,
        "size": asset.get("size") if asset else None,
    }


def download(url: str, name: str, progress: Callable[[int, int], bool] | None = None) -> str:
    """Télécharge l'installateur dans le dossier temporaire. progress(lu, total) -> False pour annuler."""
    dest_dir = os.path.join(tempfile.gettempdir(), "PDUtil-update")
    os.makedirs(dest_dir, exist_ok=True)
    dest = os.path.join(dest_dir, os.path.basename(name))
    req = urllib.request.Request(url, headers={"User-Agent": HEADERS["User-Agent"]})
    with urllib.request.urlopen(req, timeout=30) as r, open(dest + ".part", "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = r.read(256 * 1024)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            if progress and progress(done, total) is False:
                raise InterruptedError("Téléchargement annulé.")
    os.replace(dest + ".part", dest)
    return dest


def run_installer(setup_path: str) -> None:
    """Lance l'installateur en silencieux (Windows demande l'autorisation administrateur) ;
    il ferme PDUtil, met à jour et le relance (/update=1)."""
    import ctypes
    params = "/SILENT /SUPPRESSMSGBOXES /NORESTART /CLOSEAPPLICATIONS /update=1"
    rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", setup_path, params, None, 1)
    if rc <= 32:  # élévation refusée ou erreur
        raise OSError(f"Impossible de lancer l'installateur (code {rc}).")
