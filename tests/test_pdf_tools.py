# -*- coding: utf-8 -*-
"""Herramientas sueltas: marca de agua, numeración, modo oscuro, contraseñas, Excel, texto y OCR."""
import fitz
import pytest

import i18n
import pdf_tools as pt


def make(tmp_path, rotation=0, background=False):
    doc = fitz.open()
    page = doc.new_page()
    if background:
        page.draw_rect(page.rect, color=None, fill=(1, 1, 1))
    page.insert_text((72, 100), "Texto normal", fontsize=12)
    page.set_rotation(rotation)
    path = str(tmp_path / "a.pdf")
    doc.save(path)
    return path


def seen(page, needle):
    """Dónde se ve un texto, con el giro de la página aplicado, y su dirección en pantalla."""
    for b in page.get_text("dict")["blocks"]:
        for ln in b.get("lines", []):
            if needle in "".join(s["text"] for s in ln["spans"]).replace("\u00a0", " "):
                d = fitz.Point(ln["dir"]) * fitz.Matrix(page.rotation_matrix.a, page.rotation_matrix.b,
                                                        page.rotation_matrix.c, page.rotation_matrix.d, 0, 0)
                return (fitz.Rect(ln["bbox"]) * page.rotation_matrix).normalize(), (round(d.x), round(d.y))
    raise AssertionError(f"no está «{needle}»")


@pytest.fixture(params=["con fuentes de Windows", "sin ellas"])
def fonts(request, monkeypatch):
    if request.param == "sin ellas":
        for module in (pt, pt.stamps, pt.from_pdf, pt.ocr):
            if hasattr(module, "_wm_font"):
                monkeypatch.setattr(module, "_wm_font", lambda: None)


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_page_numbers(tmp_path, fonts, rotation):
    with fitz.open(pt.number_pages(make(tmp_path, rotation), fmt="NUM {n}", position="Abajo centro")["out"]) as doc:
        page = doc[0]
        box, way = seen(page, "NUM 1")
        assert way == (1, 0)
        assert abs((box.x0 + box.x1) / 2 - page.rect.width / 2) < 3 and box.y0 > page.rect.height * 0.9


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_watermark_is_straight_and_centred(tmp_path, fonts, rotation):
    with fitz.open(pt.watermark(make(tmp_path, rotation), text="BORRADOR", angle=0)) as doc:
        box, way = seen(doc[0], "BORRADOR")
        assert way == (1, 0) and doc[0].rect.contains(box)
        assert abs((box.x0 + box.x1) / 2 - doc[0].rect.width / 2) < 3


def test_watermark_shows_over_an_opaque_background(tmp_path):
    with fitz.open(pt.watermark(make(tmp_path, background=True), text="BORRADOR", opacity=0.5)) as doc:
        pix = doc[0].get_pixmap(clip=fitz.Rect(100, 250, 500, 600), colorspace=fitz.csGRAY)
        assert min(pix.samples) < 230


@pytest.mark.parametrize("rotation", [0, 90])
def test_dark_mode(tmp_path, rotation):
    with fitz.open(pt.invert_colors(make(tmp_path, rotation))["out"]) as doc:
        pix = doc[0].get_pixmap(colorspace=fitz.csGRAY)
        assert pix.pixel(2, 2)[0] < 60 and pix.pixel(pix.width - 3, pix.height - 3)[0] < 60
        assert max(pix.samples) > 200                               # el texto (sin color propio) se lee


def test_permissions_apply_with_the_opening_password(tmp_path):
    with fitz.open(pt.lock(make(tmp_path), user_pw="abcd", allow_print=False)) as doc:
        assert doc.authenticate("abcd") == 2                        # usuario, no propietario
        assert not doc.permissions & fitz.PDF_PERM_PRINT
    with pytest.raises(pt.ToolError):
        pt.lock(make(tmp_path), user_pw="abcd", owner_pw="abcd", allow_print=False)


@pytest.mark.parametrize("text, value", [
    ("08001", "08001"), ("007", "007"), ("0", 0), ("0,5", 0.5), ("15 %", 0.15), ("12,5%", 0.125), ("1.234,50 €", 1234.5),
    ("-5", -5), ("12345678901234567890", "12345678901234567890"), ("+34", "+34"), ("=1+1", "=1+1"), ("Total", "Total")])
def test_excel_values(text, value):
    assert pt._to_cell(text) == value


def test_excel_never_writes_formulas(tmp_path):
    from openpyxl import load_workbook
    dest = str(tmp_path / "t.xlsx")
    pt.tables_to_xlsx([[["=1+1", "a\x0bb", "15 %"]]], dest)
    cells = list(load_workbook(dest).active[1])
    assert cells[0].data_type == "s" and cells[1].value == "ab" and cells[2].number_format == "0%"


def test_long_lines_are_not_cut(tmp_path):
    src = tmp_path / "largo.txt"
    src.write_text("palabra " * 80 + "FINAL\n" + "x" * 400 + "OTRO", encoding="utf-8")
    with fitz.open(pt.convert_one(str(src))) as doc:
        for word in ("FINAL", "OTRO"):
            hits = doc[0].search_for(word)
            assert hits and doc[0].rect.contains(hits[0])


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_ocr_text_lands_where_the_word_is_seen(fonts, rotation):
    doc = fitz.open()
    page = doc.new_page()
    page.set_rotation(rotation)
    pt._write_invisible_text(page, [(100, 100, 200, 120, "Hola")], None)
    w = page.get_text("words")[0]
    box = (fitz.Rect(w[:4]) * page.rotation_matrix).normalize()
    assert w[4] == "Hola" and abs(box.x0 - 100) < 2 and abs(box.x1 - 200) < 2 and abs(box.y0 - 100) < 8


def test_errors_are_translated(monkeypatch):
    monkeypatch.setattr(i18n, "LANG", "en")
    assert "wrong" in str(pt.ToolError("Contraseña incorrecta.")).lower()
