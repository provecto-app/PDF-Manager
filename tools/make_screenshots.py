# -*- coding: utf-8 -*-
"""Hace las capturas del README con documentos inventados:  python tools/make_screenshots.py
No usa la configuración ni los archivos de quien lo ejecuta, y la ventana no llega a verse en pantalla."""
import os
import signal
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TMP = Path(tempfile.mkdtemp(prefix="capturas_"))
tempfile.tempdir = str(TMP)          # también el borrador del editor
os.environ["APPDATA"] = os.environ["XDG_CONFIG_HOME"] = str(TMP)
sys.path.insert(0, str(ROOT))

import fitz  # noqa: E402

import theme  # noqa: E402

theme.update_config(offline=True, tour_done=True, lang="es")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

import pdf_qt  # noqa: E402

OUT = ROOT / "docs" / "img"
SIZE = (1280, 800)
INK, SOFT, ACCENT = (0.13, 0.14, 0.17), (0.42, 0.44, 0.5), (0.75, 0.51, 0.35)


def invoice(name: str, number: str, rows: list) -> str:
    doc = fitz.open()
    page = doc.new_page()
    page.draw_rect((0, 0, 595, 12), color=None, fill=ACCENT)
    page.insert_text((60, 80), "Papelería Ejemplo, S. L.", fontsize=20, fontname="hebo", color=INK)
    page.insert_text((60, 100), "Calle Inventada, 12 · 00000 Ciudad Ficticia", fontsize=10, color=SOFT)
    page.insert_text((400, 80), f"Factura {number}", fontsize=15, fontname="hebo", color=ACCENT)
    page.insert_text((400, 100), "Fecha: 12/01/2026", fontsize=10, color=SOFT)
    page.insert_text((60, 150), "Cliente: Ana Ejemplo Prueba", fontsize=11, color=INK)
    page.insert_text((60, 168), "Teléfono: 000 000 000", fontsize=11, color=INK)
    y = 215
    page.draw_rect((55, y - 16, 540, y + 8), color=None, fill=(0.95, 0.93, 0.9))
    for x, text in ((62, "Concepto"), (340, "Cantidad"), (460, "Importe")):
        page.insert_text((x, y), text, fontsize=10.5, fontname="hebo", color=INK)
    for concept, qty, price in rows:
        y += 28
        page.insert_text((62, y), concept, fontsize=10.5, color=INK)
        page.insert_text((340, y), str(qty), fontsize=10.5, color=INK)
        page.insert_text((460, y), price, fontsize=10.5, color=INK)
        page.draw_line((55, y + 10), (540, y + 10), color=(0.88, 0.88, 0.9))
    page.insert_textbox((60, y + 50, 540, y + 130), "Documento de ejemplo creado para las capturas de PDF Manager. "
                        "Los nombres, las direcciones y los importes son inventados.", fontsize=10.5, color=SOFT)
    path = TMP / name
    doc.save(path)
    doc.close()
    return str(path)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    rows = [("Cuadernos A5", 10, "25,00 EUR"), ("Bolígrafos azules", 24, "18,00 EUR"), ("Carpetas de cartón", 5, "9,50 EUR")]
    first = invoice("Factura ejemplo.pdf", "001", rows)
    second = invoice("Factura ejemplo corregida.pdf", "001", rows[:1] + [("Bolígrafos negros", 30, "22,50 EUR")] + rows[2:])
    third = invoice("Presupuesto.pdf", "P-07", rows[::-1])

    app = pdf_qt._App(sys.argv[:1])
    app.setStyleSheet(pdf_qt.QSS)
    win = pdf_qt.MainWindow()
    win.setAttribute(Qt.WA_DontShowOnScreen)
    win.resize(*SIZE)
    win.show()

    def shot(name: str, wait: int = 1200) -> None:
        QTest.qWait(wait)
        win.grab().save(str(OUT / f"{name}.png"))

    win.add_files_any([first, second, third])
    shot("inicio", 2500)
    win.open_edit_view()
    shot("editar", 2500)
    win.open_compare_view()
    QTest.qWait(500)
    win.compare_page._do_compare()
    while win.compare_page.summary.text().startswith("Comparando"):
        QTest.qWait(100)
    shot("comparar", 2500)
    win.open_tool("Marca de agua")
    shot("herramientas", 2500)
    app.processEvents()
    os.kill(os.getpid(), signal.SIGTERM)       # sin destruir la ventana: los hilos de Qt siguen vivos


if __name__ == "__main__":
    main()
