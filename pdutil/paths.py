"""Emplacements des fichiers de l'application et réglages persistants."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from . import APP_NAME


def data_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    d = Path(base) / APP_NAME
    d.mkdir(parents=True, exist_ok=True)
    return d


def bridge_file() -> Path:
    return data_dir() / "bridge.json"


def settings_file() -> Path:
    return data_dir() / "settings.json"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def install_dir() -> Path:
    """Dossier des exécutables (installé) ou racine du projet (développement)."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def gui_command(*args: str) -> list[str]:
    """Commande pour lancer l'interface graphique."""
    if is_frozen():
        return [str(install_dir() / "PDUtil.exe"), *args]
    return [sys.executable, str(install_dir() / "run_gui.py"), *args]


def mcp_command() -> list[str]:
    """Commande pour lancer le serveur MCP (stdio)."""
    if is_frozen():
        return [str(install_dir() / "pdutil-mcp.exe")]
    return [sys.executable, str(install_dir() / "run_mcp.py")]


def asset(name: str) -> Path:
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS", install_dir())) / "assets" / name
    return install_dir() / "assets" / name


class Settings:
    def __init__(self):
        self.path = settings_file()
        try:
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            self.data = {}

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = value
        try:
            self.path.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass

    def add_recent(self, path: str, limit: int = 10):
        rec = [p for p in self.get("recent", []) if p != path]
        rec.insert(0, path)
        self.set("recent", rec[:limit])
