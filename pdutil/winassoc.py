"""Association des fichiers PDF sous Windows (lecteur par défaut)."""
from __future__ import annotations

import os
import sys
import tempfile

PROGID = "PDUtil.pdf"


def default_pdf_progid() -> str | None:
    """ProgID choisi par l'utilisateur pour ouvrir les .pdf (None si aucun choix ou hors Windows)."""
    if sys.platform != "win32":
        return None
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer"
                            r"\FileExts\.pdf\UserChoice") as k:
            return winreg.QueryValueEx(k, "ProgId")[0]
    except OSError:
        return None


def is_default() -> bool:
    return default_pdf_progid() == PROGID


def is_registered() -> bool:
    """L'installateur a-t-il déclaré PDUtil pour les PDF ?"""
    if sys.platform != "win32":
        return False
    import winreg
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            winreg.OpenKey(root, rf"Software\Classes\{PROGID}\shell\open\command").Close()
            return True
        except OSError:
            continue
    return False


def ask_default(hwnd: int = 0) -> bool:
    """Ouvre la fenêtre Windows « Comment voulez-vous ouvrir ce fichier ? » pour les .pdf
    (Windows ne permet pas à une appli de se déclarer lecteur par défaut sans l'accord de l'utilisateur)."""
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes

    class OPENASINFO(ctypes.Structure):
        _fields_ = [("pcszFile", wintypes.LPCWSTR), ("pcszClass", wintypes.LPCWSTR), ("oaifInFlags", ctypes.c_int)]

    OAIF_ALLOW_REGISTRATION, OAIF_REGISTER_EXT, OAIF_FORCE_REGISTRATION = 0x1, 0x2, 0x8
    sample = os.path.join(tempfile.gettempdir(), "PDUtil - choisir le lecteur PDF.pdf")
    if not os.path.exists(sample):
        with open(sample, "wb") as f:  # PDF minimal (une page vide) : la fenêtre a besoin d'un vrai fichier .pdf
            f.write(b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj 2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>"
                    b"endobj 3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]>>endobj\ntrailer<</Root 1 0 R>>\n"
                    b"%%EOF\n")
    info = OPENASINFO(sample, None, OAIF_ALLOW_REGISTRATION | OAIF_REGISTER_EXT | OAIF_FORCE_REGISTRATION)
    try:
        hr = ctypes.windll.shell32.SHOpenWithDialog(wintypes.HWND(hwnd), ctypes.byref(info))
        return hr == 0
    except Exception:  # noqa: BLE001
        return False
