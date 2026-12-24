# -*- coding: utf-8 -*-
"""Unir, dividir, organizar, márgenes, ajuste, metadatos y buscar/reemplazar."""
from pathlib import Path

import fitz
import pytest

import backend as be


def make(tmp_path, name="a.pdf", pages=2, field=False, toc=False):
    doc = fitz.open()
    for i in range(pages):
        doc.new_page().insert_text((72, 100), f"Texto de {name} pagina {i + 1}", fontsize=12)
    if field:
        w = fitz.Widget()
        w.field_name, w.field_type, w.rect = "campo", fitz.PDF_WIDGET_TYPE_TEXT, fitz.Rect(72, 200, 300, 220)
        w.field_value = "relleno"
        doc[0].add_widget(w)
    if toc:
        doc.set_toc([[1, "Capítulo " + name, 1]])
    path = str(tmp_path / name)
    doc.save(path)
    return path


def text(path):
    with fitz.open(path) as doc:
        return [p.get_text() for p in doc]


def test_results_never_overwrite_each_other(tmp_path):
    a = make(tmp_path)
    one, two = be.adjust_margins_pdf(a, 5, 5, 5, 5), be.adjust_margins_pdf(a, 9, 9, 9, 9)
    assert one != two and Path(one).exists() and Path(two).exists()


def test_merge_keeps_bookmarks_and_form(tmp_path):
    dest = str(tmp_path / "unido.pdf")
    be.merge_pdfs([make(tmp_path, "a.pdf", toc=True), make(tmp_path, "b.pdf", field=True, toc=True)], dest)
    with fitz.open(dest) as doc:
        assert [t[1:] for t in doc.get_toc()] == [["Capítulo a.pdf", 1], ["Capítulo b.pdf", 3]]
        assert doc.is_form_pdf and [w.field_value for w in doc[2].widgets()] == ["relleno"]


def test_same_page_twice_with_different_rotation(tmp_path):
    a, dest = make(tmp_path), str(tmp_path / "org.pdf")
    be.organize_pdf([{"path": a, "page_idx": 0, "rotation": r} for r in (90, 0, 180)], dest)
    with fitz.open(dest) as doc:
        assert [p.rotation for p in doc] == [90, 0, 180]


def test_split_names_repeated_or_invalid(tmp_path):
    parts = be.extract_pages_as_files(make(tmp_path, pages=4), [[0], [1], [2], [3]], ["Fac", "fac", "a/b:c", "CON"])
    names = [n for n, _ in parts]
    assert names == ["Fac.pdf", "fac (2).pdf", "a_b_c.pdf", "CON_.pdf"]
    assert all(data.startswith(b"%PDF") for _, data in parts)


def test_adjust_one_page_leaves_the_rest_untouched(tmp_path):
    res = be.apply_adjustment_to_pdf(make(tmp_path), 0.2, 1.1, 1.0, False, pages=[0])
    assert text(res)[0].strip() == "" and "pagina 2" in text(res)[1]


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_margin_goes_to_the_side_you_see(tmp_path, rotation):
    doc = fitz.open(make(tmp_path, pages=1))
    page = doc[0]
    page.set_rotation(rotation)
    before = (page.search_for("Texto")[0] * page.rotation_matrix).normalize()
    size = page.rect
    path = str(tmp_path / "g.pdf")
    doc.save(path)
    with fitz.open(be.adjust_margins_pdf(path, 20, 0, 0, 0)) as res:
        p = res[0]
        after = (p.search_for("Texto")[0] * p.rotation_matrix).normalize()
        pt = 20 * 72 / 25.4
        assert abs(p.rect.height - size.height - pt) < 0.5 and abs(p.rect.width - size.width) < 0.5
        assert abs(after.y0 - before.y0 - pt) < 0.5 and abs(after.x0 - before.x0) < 0.5


def test_margins_do_not_reveal_cropped_content(tmp_path):
    doc = fitz.open(make(tmp_path, pages=1))
    doc[0].set_cropbox(fitz.Rect(50, 300, 400, 650))
    path = str(tmp_path / "c.pdf")
    doc.save(path)
    with fitz.open(be.adjust_margins_pdf(path, 10, 10, 10, 10)) as res:
        assert abs(res[0].rect.width - 350 - 2 * 10 * 72 / 25.4) < 0.5


def test_replace_keeps_the_font_size(tmp_path):
    doc = fitz.open()
    doc.new_page().insert_text((72, 100), "Titulo viejo", fontsize=40)
    path = str(tmp_path / "t.pdf")
    doc.save(path)
    with fitz.open(be.find_replace_in_pdf(path, "viejo", "nuevo")) as res:
        spans = [s for b in res[0].get_text("dict")["blocks"] for ln in b["lines"] for s in ln["spans"]]
    assert any("nuevo" in s["text"] and abs(s["size"] - 40) < 1 for s in spans)


def test_metadata_does_not_keep_the_old_author(tmp_path):
    doc = fitz.open(make(tmp_path))
    doc.set_xml_metadata("<x:xmpmeta xmlns:x='adobe:ns:meta/'>Autor Antiguo</x:xmpmeta>")
    path = str(tmp_path / "m.pdf")
    doc.save(path)
    with fitz.open(be.write_metadata(path, {"author": "Nuevo"})) as res:
        assert res.metadata["author"] == "Nuevo" and "Antiguo" not in (res.get_xml_metadata() or "")


def test_page_count_of_bad_files(tmp_path):
    bad = tmp_path / "x.pdf"
    bad.write_bytes(b"nada")
    assert be.safe_page_count(str(bad)) == 0
    assert be.safe_page_count(make(tmp_path)) == 2
