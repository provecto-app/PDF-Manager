# -*- coding: utf-8 -*-
"""Unir, organizar y dividir PDF, y descargar uno desde un enlace."""
import io
import re
import tempfile
import zipfile
from pathlib import Path

from pypdf import PdfReader, PdfWriter

import userdirs

from .common import _reader

MAX_URL_PDF_BYTES = 200 * 1024 * 1024


def download_pdf_from_url(url: str) -> str:
    """Descarga el PDF de un enlace que ha pegado el usuario (solo https, hasta 200 MB) y comprueba que de verdad
    es un PDF antes de abrirlo. Devuelve la ruta del archivo temporal; si algo falla, net.NetError con el motivo."""
    import net
    from i18n import tr
    url = url.strip()
    if "://" not in url:
        url = "https://" + url
    data = net.get_bytes(url, "user", max_bytes=MAX_URL_PDF_BYTES, timeout=30)
    if b"%PDF-" not in data[:1024]:                  # la cabecera puede ir precedida de algo de basura
        raise net.NetError(tr("El enlace no lleva a un PDF."))
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
        tmp.write(data)
    return tmp.name


# ── MERGE / ORGANIZE ─────────────────────────────────────────────────────
def merge_pdfs(paths_in_order: list[str], out_path: str) -> None:
    """Une los PDF en ese orden, conservando los marcadores y los campos de formulario de cada uno."""
    writer = PdfWriter()
    for p in paths_in_order:
        writer.append(_reader(p))
    with open(out_path, "wb") as f:
        writer.write(f)


def organize_pdf(pages: list[dict], out_path: str) -> None:
    """pages: [{"path": str, "page_idx": int, "rotation": int}, ...]"""
    writer = PdfWriter()
    readers: dict[str, PdfReader] = {}
    for pg in pages:
        path = pg["path"]
        if path not in readers:
            readers[path] = _reader(path)
        page_obj = readers[path].pages[pg["page_idx"]]
        new_page = writer.add_page(page_obj)
        if pg.get("rotation"):
            new_page.rotate(pg["rotation"])      # en la copia: girar la original afectaría a sus otras apariciones
    with open(out_path, "wb") as f:
        writer.write(f)


# ── DIVIDIR PDF ───────────────────────────────────────────────────────────


def _safe_names(names: list[str]) -> list[str]:
    """Nombres de archivo válidos en cualquier sistema y sin repetir («Factura», «Factura» → «Factura», «Factura (2)»):
    si no, uno pisaría al otro y se perderían páginas."""
    used, out = set(), []
    for name in names:
        stem = name[:-4] if name.lower().endswith(".pdf") else name
        stem = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", stem).strip(" .")[:150] or "Pagina"
        if re.fullmatch(r"(?i)con|prn|aux|nul|com\d|lpt\d", stem):      # nombres reservados de Windows
            stem += "_"
        cand, n = stem, 2
        while cand.casefold() in used:
            cand, n = f"{stem} ({n})", n + 1
        used.add(cand.casefold())
        out.append(cand + ".pdf")
    return out


def extract_pages_as_files(path: str, pages_per_file: list[list[int]],
                            names: list[str]) -> list[tuple[str, bytes]]:
    """
    pages_per_file: una lista de listas de índices de página (0-based), una
    por archivo de salida. names: nombre (sin extensión) de cada archivo,
    mismo largo que pages_per_file. Devuelve [(nombre.pdf, bytes), ...],
    sin escribir nada a disco todavía (lo decide quien llame: carpeta o zip).
    """
    reader = _reader(path)
    outputs = []
    for idxs, name in zip(pages_per_file, _safe_names(names)):
        writer = PdfWriter()
        for i in idxs:
            writer.add_page(reader.pages[i])
        buf = io.BytesIO()
        writer.write(buf)
        outputs.append((name, buf.getvalue()))
    return outputs


def save_outputs_to_folder(outputs: list[tuple[str, bytes]], folder: str) -> list[str]:
    out_dir = Path(folder)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, data in outputs:
        p = userdirs.unique_path(out_dir / name)
        with open(p, "wb") as f:
            f.write(data)
        paths.append(str(p))
    return paths


def save_outputs_to_zip(outputs: list[tuple[str, bytes]], zip_path: str) -> str:
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in outputs:
            zf.writestr(name, data)
    return zip_path
