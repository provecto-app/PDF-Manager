# -*- coding: utf-8 -*-
"""Leer, cambiar y borrar los metadatos."""
from datetime import datetime

from .common import HAS_FITZ, _out_path, fitz


def read_metadata(path: str) -> dict:
    if not HAS_FITZ:
        return {}
    try:
        doc = fitz.open(path)
        meta = dict(doc.metadata or {})
        doc.close()
        return meta
    except Exception:
        return {}


def format_pdf_date(raw: str) -> str:
    """'D:20240315142030+01'00'' -> '15/03/2024 14:20'. Vacío si no hay fecha."""
    if not raw or not raw.startswith("D:"):
        return "—"
    digits = raw[2:16]
    try:
        dt = datetime.strptime(digits[:14], "%Y%m%d%H%M%S")
        return dt.strftime("%d/%m/%Y %H:%M")
    except ValueError:
        try:
            dt = datetime.strptime(digits[:8], "%Y%m%d")
            return dt.strftime("%d/%m/%Y")
        except ValueError:
            return "—"


def write_metadata(path: str, meta: dict) -> str | None:
    if not HAS_FITZ:
        return None
    try:
        doc = fitz.open(path)
        actual = dict(doc.metadata or {})
        actual.update(meta)
        doc.set_metadata(actual)
        # Muchos PDF llevan los mismos datos por duplicado en XMP, y hay lectores que prefieren esos: si se dejan,
        # seguiría viéndose el autor o el título antiguo.
        doc.del_xml_metadata()
        out_path = _out_path(path, "_metadatos")
        doc.save(str(out_path), deflate=True, garbage=4)
        doc.close()
        return str(out_path)
    except Exception:
        return None


def clear_metadata(path: str) -> str | None:
    if not HAS_FITZ:
        return None
    try:
        doc = fitz.open(path)
        doc.set_metadata({})
        try:
            doc.del_xml_metadata()
        except Exception:
            pass
        out_path = _out_path(path, "_sin_metadatos")
        doc.save(str(out_path), deflate=True, garbage=4)
        doc.close()
        return str(out_path)
    except Exception:
        return None
