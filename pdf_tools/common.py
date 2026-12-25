# -*- coding: utf-8 -*-
"""Lo que comparten las herramientas: errores, carpeta de resultados y apertura con contraseña."""
from pathlib import Path

import fitz

import userdirs
from i18n import tr

DOWNLOADS = userdirs.downloads_dir()


class ToolError(Exception):
    """Fallo esperable, con un mensaje listo para enseñar al usuario (se traduce aquí: se escribe en español, con los
    datos variables como {nombre})."""

    def __init__(self, msg: str, **values):
        super().__init__(tr(msg, **values))


_unique = userdirs.unique_path


def out_path(src: str, suffix: str, ext: str = ".pdf") -> Path:
    DOWNLOADS.mkdir(exist_ok=True)
    return _unique(DOWNLOADS / f"{Path(src).stem}{suffix}{ext}")


def _open(path: str, password: str = ""):
    doc = fitz.open(path)
    if doc.needs_pass:
        if not password or not doc.authenticate(password):
            doc.close()
            raise ToolError("Este PDF tiene contraseña de apertura. Desbloquéalo primero (o escribe la contraseña).")
    return doc


def is_locked(path: str) -> bool:
    """True si hace falta contraseña para abrir el PDF."""
    try:
        d = fitz.open(path)
        r = d.needs_pass
        d.close()
        return bool(r)
    except Exception:
        return False
