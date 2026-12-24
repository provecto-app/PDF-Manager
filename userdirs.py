# -*- coding: utf-8 -*-
"""Carpetas del usuario según el sistema: dónde guarda el programa su configuración y datos, y cuál es la carpeta
de Descargas. Sin dependencias del resto del programa.

  Windows: %APPDATA%\\PDFManager                     (como siempre)
  macOS:   ~/Library/Application Support/PDFManager
  Linux:   $XDG_CONFIG_HOME/PDFManager  (por defecto ~/.config/PDFManager)
"""
import os
import re
import sys
from pathlib import Path

APP_DIR_NAME = "PDFManager"


def data_dir() -> Path:
    """Carpeta de configuración y datos del programa (no se crea aquí)."""
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home())
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / APP_DIR_NAME


def _xdg_download_dir() -> Path | None:
    """La carpeta de Descargas de Linux según ~/.config/user-dirs.dirs (en un escritorio en español suele ser
    ~/Descargas, no ~/Downloads)."""
    cfg = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "user-dirs.dirs"
    try:
        text = cfg.read_text(encoding="utf-8")
    except OSError:
        return None
    m = re.search(r'^\s*XDG_DOWNLOAD_DIR\s*=\s*"([^"]+)"', text, re.MULTILINE)
    if not m:
        return None
    path = Path(m.group(1).replace("$HOME", str(Path.home())))
    return path if path != Path.home() else None      # «$HOME» a secas: mejor ~/Downloads que el propio home


def downloads_dir() -> Path:
    """Carpeta de Descargas del usuario (no se crea aquí)."""
    if sys.platform not in ("win32", "darwin"):
        xdg = _xdg_download_dir()
        if xdg:
            return xdg
    return Path.home() / "Downloads"


def unique_path(path: Path) -> Path:
    """La misma ruta si está libre; si ya existe, «nombre (2).pdf», «nombre (3).pdf»… Ningún resultado pisa otro."""
    path = Path(path)
    cand, n = path, 2
    while cand.exists():
        cand = path.with_name(f"{path.stem} ({n}){path.suffix}")
        n += 1
    return cand
