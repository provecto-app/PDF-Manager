# -*- coding: utf-8 -*-
"""Comparar dos PDF."""
import tempfile
from pathlib import Path

import fitz

from .common import _open


def _diff_image(pix_a, pix_b, dest: Path):
    """Imagen con las diferencias resaltadas en rojo sobre una mezcla en gris de ambas páginas. Devuelve además
    la fracción de píxeles que cambian (0 = idénticas)."""
    from PIL import Image, ImageChops
    ia = Image.frombytes("RGB", (pix_a.width, pix_a.height), pix_a.samples)
    ib = Image.frombytes("RGB", (pix_b.width, pix_b.height), pix_b.samples)
    if ib.size != ia.size:
        ib = ib.resize(ia.size)
    ga, gb = ia.convert("L"), ib.convert("L")
    diff = ImageChops.difference(ga, gb)
    changed = sum(diff.histogram()[28:])
    ratio = changed / max(ia.width * ia.height, 1)
    base = Image.blend(ga, gb, 0.5).convert("RGB")
    mask = diff.point(lambda v: 255 if v > 28 else 0)
    red = Image.new("RGB", ia.size, (224, 70, 70))
    Image.composite(red, base, mask).save(dest)
    return ratio


def compare_pdfs(path_a: str, path_b: str, password_a: str = "", password_b: str = "", dpi: int = 110) -> dict:
    """Compara dos PDFs página a página (texto y aspecto visual). Por cada página: 'igual', 'diferente',
    'añadida' (solo está en B) o 'quitada' (solo está en A); si es diferente, se guarda una imagen con lo que
    cambia resaltado en rojo. No modifica ninguno de los dos archivos."""
    doc_a = _open(path_a, password_a)
    try:
        doc_b = _open(path_b, password_b)
        try:
            na, nb = len(doc_a), len(doc_b)
            work_dir = Path(tempfile.mkdtemp(prefix="pdfm_cmp_"))
            zoom = dpi / 72.0
            pages = []
            counts = {"igual": 0, "diferente": 0, "añadida": 0, "quitada": 0}
            for i in range(max(na, nb)):
                has_a, has_b = i < na, i < nb
                if not has_a or not has_b:
                    status = "añadida" if has_b else "quitada"
                    counts[status] += 1
                    pages.append({"index": i, "status": status, "similarity": 0.0, "diff_image": "",
                                  "text_a": doc_a[i].get_text() if has_a else "",
                                  "text_b": doc_b[i].get_text() if has_b else ""})
                    continue
                pa, pb = doc_a[i], doc_b[i]
                ta, tb = pa.get_text(), pb.get_text()
                pixa = pa.get_pixmap(matrix=fitz.Matrix(zoom, zoom))
                pixb = pb.get_pixmap(matrix=fitz.Matrix(zoom, zoom))
                diff_path = work_dir / f"p{i}.png"
                ratio = _diff_image(pixa, pixb, diff_path)
                same = ratio < 0.003 and ta.strip() == tb.strip()
                status = "igual" if same else "diferente"
                counts[status] += 1
                pages.append({"index": i, "status": status, "similarity": round(1 - ratio, 4),
                              "diff_image": "" if same else str(diff_path), "text_a": ta, "text_b": tb})
            return {"pages": pages, "n_a": na, "n_b": nb, "work_dir": str(work_dir),
                    "identical": counts["diferente"] == counts["añadida"] == counts["quitada"] == 0, **counts}
        finally:
            doc_b.close()
    finally:
        doc_a.close()
