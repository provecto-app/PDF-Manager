# -*- coding: utf-8 -*-
"""Censura: lo tapado tiene que desaparecer del archivo, y lo de alrededor tiene que quedarse."""
import io
import random

import fitz
import pytest
from PIL import Image

import backend as be

SECRET = "SECRETO"


def make(tmp_path, lines=("Hola SECRETO fin",), leading=20, rotation=0, name="a.pdf"):
    doc = fitz.open()
    page = doc.new_page()
    for i, text in enumerate(lines):
        page.insert_text((72, 100 + i * leading), text, fontsize=12)
    page.set_rotation(rotation)
    path = str(tmp_path / name)
    doc.save(path)
    return path


def scan(tmp_path):
    """Página que es una imagen entera (ruido) con el texto reconocido encima, invisible."""
    rnd = random.Random(1)
    img = Image.frombytes("L", (595, 842), bytes(rnd.randrange(100, 256) for _ in range(595 * 842)))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    doc = fitz.open()
    page = doc.new_page()
    page.insert_image(page.rect, stream=buf.getvalue())
    page.insert_text((72, 100), "Hola SECRETO fin", fontsize=12, render_mode=3)
    path = str(tmp_path / "escaneo.pdf")
    doc.save(path)
    return path


def pixels_under(doc, rect):
    """Píxeles de las imágenes de la página que caen dentro de la zona censurada."""
    page = doc[0]
    out = []
    for info in page.get_image_info(xrefs=True):
        pix = fitz.Pixmap(fitz.csGRAY, fitz.Pixmap(doc, info["xref"]))
        im = Image.frombytes("L", (pix.width, pix.height), pix.samples)
        box = fitz.Rect(info["bbox"])
        sx, sy = im.width / box.width, im.height / box.height
        r = rect + (2, 2, -2, -2)
        crop = im.crop((int((r.x0 - box.x0) * sx), int((r.y0 - box.y0) * sy),
                        int((r.x1 - box.x0) * sx), int((r.y1 - box.y0) * sy)))
        out += list(crop.tobytes())
    return set(out)


def test_scanned_image_is_erased_under_the_bar(tmp_path):
    path = scan(tmp_path)
    rect = fitz.open(path)[0].search_for(SECRET)[0]
    assert len(pixels_under(fitz.open(path), rect)) > 50
    with fitz.open(be.censor_text_in_pdf(path, SECRET)) as doc:
        assert SECRET not in doc[0].get_text()
        assert len(pixels_under(doc, rect)) == 1


@pytest.mark.parametrize("how", ["clic", "arrastrar"])
def test_scanned_image_is_erased_in_the_editor(tmp_path, how):
    doc = fitz.open(scan(tmp_path))
    rect = doc[0].search_for(SECRET)[0]
    censor = be.censor_rect_in_doc if how == "clic" else be.censor_area_in_doc
    assert censor(doc, 0, tuple(rect))
    assert SECRET not in doc[0].get_text()
    assert len(pixels_under(doc, rect)) == 1


@pytest.mark.parametrize("leading", [11, 12, 14, 20])
def test_neighbour_lines_survive(tmp_path, leading):
    path = make(tmp_path, ["linea de arriba uno", "aqui va SECRETO dos", "linea de abajo tres"], leading)
    with fitz.open(be.censor_text_in_pdf(path, SECRET)) as doc:
        text = doc[0].get_text()
    assert SECRET not in text
    for part in ("linea de arriba uno", "aqui va", "dos", "linea de abajo tres"):
        assert part in text


@pytest.mark.parametrize("angle", [0, 45, 90, 180, 270])
def test_text_in_any_direction(tmp_path, angle):
    doc = fitz.open()
    c = fitz.Point(300, 400)
    doc.new_page().insert_text(c, SECRET, fontsize=14, morph=(c, fitz.Matrix(angle)))
    path = str(tmp_path / "giro.pdf")
    doc.save(path)
    with fitz.open(be.censor_text_in_pdf(path, SECRET)) as res:
        assert SECRET not in res[0].get_text().replace("\n", "")


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_dragged_area_on_rotated_page(tmp_path, rotation):
    doc = fitz.open(make(tmp_path, rotation=rotation))
    page = doc[0]
    seen = (page.search_for(SECRET)[0] * page.rotation_matrix).normalize()
    assert be.censor_area_in_doc(doc, 0, tuple(seen))
    assert SECRET not in doc[0].get_text() and "Hola" in doc[0].get_text()


def test_fields_notes_bookmarks_and_metadata(tmp_path):
    doc = fitz.open(make(tmp_path))
    page = doc[0]
    w = fitz.Widget()
    w.field_name, w.field_type, w.rect = "campo", fitz.PDF_WIDGET_TYPE_TEXT, fitz.Rect(72, 200, 300, 220)
    w.field_value = "valor SECRETO"
    page.add_widget(w)
    page.add_text_annot((300, 300), "nota SECRETO")
    doc.set_toc([[1, "Capítulo SECRETO", 1]])
    doc.set_metadata({"title": "Título SECRETO", "author": "Ana"})
    doc.set_xml_metadata("<x:xmpmeta xmlns:x='adobe:ns:meta/'>SECRETO</x:xmpmeta>")
    path = str(tmp_path / "todo.pdf")
    doc.save(path)
    res = be.censor_text_in_pdf(path, SECRET)
    with fitz.open(res) as d:
        assert d.metadata["author"] == "Ana"
        assert [x.field_value for x in d[0].widgets()] == ["valor *******"]
        for xref in range(1, d.xref_length()):                       # ni un solo objeto del archivo lo conserva
            assert SECRET not in d.xref_object(xref)
            if d.xref_is_stream(xref):
                assert SECRET.encode() not in (d.xref_stream(xref) or b"")


def test_not_found_and_failure_are_different(tmp_path):
    assert be.censor_text_in_pdf(make(tmp_path), "no está") is None
    broken = tmp_path / "roto.pdf"
    broken.write_bytes(b"esto no es un PDF")
    with pytest.raises(Exception):
        be.censor_text_in_pdf(str(broken), SECRET)
