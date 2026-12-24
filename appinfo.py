# -*- coding: utf-8 -*-
"""Datos de la aplicación y de dónde recibir comentarios."""
import platform
import sys

APP_NAME = "PDF Manager by Provecto"
APP_VERSION = "1.1.1"
REPO_URL = "https://github.com/provecto-app/PDF-Manager"
ISSUES_NEW_URL = REPO_URL + "/issues/new"
FEEDBACK_EMAIL = ""      # si se rellena, el formulario ofrece también «Enviar por correo»


_STORE_PACKAGE = None


def is_store_package() -> bool:
    """¿Se está ejecutando como paquete MSIX (Microsoft Store)? Ahí Windows aísla el registro y la carpeta de la
    app, se actualiza sola y hay funciones que se hacen de otra manera (ver msix/README.md)."""
    global _STORE_PACKAGE
    if _STORE_PACKAGE is None:
        _STORE_PACKAGE = False
        if sys.platform == "win32":
            try:
                import ctypes
                length = ctypes.c_uint32(0)
                # 15700 = APPMODEL_ERROR_NO_PACKAGE (no es un paquete); 122 = el búfer es pequeño (sí lo es)
                rc = ctypes.windll.kernel32.GetCurrentPackageFullName(ctypes.byref(length), None)
                _STORE_PACKAGE = rc != 15700
            except Exception:
                _STORE_PACKAGE = "\\WindowsApps\\" in (sys.executable or "")
    return _STORE_PACKAGE


def system_summary() -> str:
    packaged = ("Microsoft Store" if is_store_package() else "exe") if getattr(sys, "frozen", False) else "código fuente"
    return f"{platform.system()} {platform.release()} ({platform.machine()}) · Python {platform.python_version()} · {packaged}"
