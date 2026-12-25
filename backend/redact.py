# -*- coding: utf-8 -*-
"""Censurar: borra de verdad el texto, la imagen de debajo, los campos, las notas y los metadatos."""
import re

from .common import HAS_FITZ, _out_path, fitz


def _line_dirs(page) -> list:
    """[(caja, dirección)] de las líneas de texto de la página."""
    flags = fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES
    return [(fitz.Rect(ln["bbox"]), ln["dir"]) for b in page.get_text("dict", flags=flags)["blocks"]
            for ln in b.get("lines", [])]


def _core_rect(r, dirs: list) -> "fitz.Rect":
    """Franja central de una caja de texto. Las cajas de dos líneas juntas se solapan por arriba y por abajo, y al
    redactar se borra todo carácter que toque la caja: con la franja central solo caen los de esa línea. Se estrecha
    a lo alto o a lo ancho según vaya el texto (horizontal o vertical); si va inclinado se deja entera."""
    r = fitz.Rect(r)
    centre = (r.tl + r.br) / 2
    way = {(abs(round(d[0], 2)), abs(round(d[1], 2))) for box, d in dirs if box.contains(centre)}
    if way == {(1.0, 0.0)}:
        m = r.height * 0.32
        return fitz.Rect(r.x0 + 0.2, r.y0 + m, r.x1 - 0.2, r.y1 - m)
    if way == {(0.0, 1.0)}:
        m = r.width * 0.32
        return fitz.Rect(r.x0 + m, r.y0 + 0.2, r.x1 - m, r.y1 - 0.2)
    return r


def _redact_text_rects(page, rects) -> None:
    """Censura cajas de texto: borra los caracteres de debajo, borra los píxeles de cualquier imagen que haya detrás
    (en un escaneo, la palabra está en la imagen: taparla con una barra no basta) y pinta la barra negra."""
    rects = [fitz.Rect(r) for r in rects]
    if not rects:
        return
    dirs = _line_dirs(page)
    for r in rects:
        page.add_redact_annot(_core_rect(r, dirs), fill=False)
    page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=fitz.PDF_REDACT_LINE_ART_NONE)
    scanned = bool(page.get_image_info())
    for r in rects:
        # con imagen detrás, con holgura; si no, justa para no tapar las líneas vecinas
        m = -1.5 if scanned else min(r.width, r.height) * 0.06
        page.add_redact_annot(r + (m, m, -m, -m), fill=(0, 0, 0))
    page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_PIXELS, text=fitz.PDF_REDACT_TEXT_NONE)


def _censor_fields_and_notes(page, pattern, mask) -> bool:
    """El texto censurado también puede estar en campos de formulario y en notas."""
    found = False
    for w in list(page.widgets() or []):
        if w.field_type_string == "Signature":
            continue
        value = w.field_value if isinstance(w.field_value, str) else ""
        options = " ".join(str(c) for c in (w.choice_values or []))
        if w.field_type == fitz.PDF_WIDGET_TYPE_TEXT:
            if pattern.search(value):
                w.field_value = pattern.sub(mask, value)
                w.update()
                found = True
        elif pattern.search(options) or (options and pattern.search(value)):
            rect = fitz.Rect(w.rect)                # lista de opciones: no se puede enmascarar una sola, se quita
            page.delete_widget(w)
            page.draw_rect(rect, color=None, fill=(0, 0, 0))
            found = True
    for a in list(page.annots() or []):
        info = a.info
        hit = {k: pattern.sub(mask, info[k]) for k in ("content", "title", "subject") if pattern.search(info.get(k) or "")}
        if hit:
            a.set_info(**hit)
            if a.type[0] == fitz.PDF_ANNOT_FREE_TEXT:
                a.update()                          # el texto se ve en la página: hay que redibujarlo
            found = True
    return found


def _censor_doc_info(doc, pattern, mask) -> bool:
    """Marcadores y metadatos (título, autor…) que contengan el texto censurado."""
    found = False
    toc = doc.get_toc(simple=False)
    if any(pattern.search(t[1]) for t in toc):
        for t in toc:
            t[1] = pattern.sub(mask, t[1])
        doc.set_toc(toc)
        found = True
    meta = dict(doc.metadata or {})
    hit = {k: pattern.sub(mask, v) for k, v in meta.items() if isinstance(v, str) and pattern.search(v)}
    if hit:
        doc.set_metadata({**meta, **hit})
        found = True
    if pattern.search(doc.get_xml_metadata() or ""):
        doc.del_xml_metadata()
        found = True
    return found


def censor_text_in_pdf(path: str, texto: str) -> str | None:
    """
    Busca 'texto' en todo el PDF y lo elimina de forma permanente: en la página (con una barra negra, también sobre
    la imagen si es un escaneo), en campos de formulario, notas, marcadores y metadatos. Devuelve la ruta del PDF
    censurado o None si el texto no aparece. Si algo falla lanza la excepción: en una censura, «ha fallado» no se
    puede confundir con «no estaba».
    """
    texto = texto.strip()
    if not HAS_FITZ or not texto:
        return None
    pattern = re.compile(re.escape(texto), re.IGNORECASE)

    def mask(m):
        return "*" * len(m.group())
    doc = fitz.open(path)
    try:
        if doc.needs_pass:
            raise ValueError("El PDF tiene contraseña")
        encontrado = False
        for page in doc:
            encontrado = _censor_fields_and_notes(page, pattern, mask) or encontrado     # antes: también se «encuentran»
            for _ in range(3):                      # se repite hasta que ya no queda ninguna aparición
                rects = page.search_for(texto)
                if not rects:
                    break
                encontrado = True
                _redact_text_rects(page, rects)
            else:
                if page.search_for(texto):
                    raise RuntimeError(f"No se ha podido eliminar el texto de la página {page.number + 1}")
        encontrado = _censor_doc_info(doc, pattern, mask) or encontrado
        if not encontrado:
            return None
        out_path = _out_path(path, "_censurado")
        doc.save(str(out_path), deflate=True, garbage=4)
        return str(out_path)
    finally:
        doc.close()


def censor_rect_in_doc(doc, page_idx: int, bbox: tuple) -> bool:
    """Tapa con una barra negra sólida e irreversible un área rectangular
    exacta (en puntos PDF) de una página YA ABIERTA en sesión de edición.
    No busca nada: censura justo el rectángulo recibido tal cual (se usa
    para un clic directo sobre un fragmento de texto ya localizado)."""
    if not HAS_FITZ:
        return False
    try:
        _redact_text_rects(doc[page_idx], [bbox])
        return True
    except Exception:
        return False


def censor_area_in_doc(doc, page_idx: int, bbox: tuple) -> bool:
    """Censura un área arrastrada con el ratón de forma inteligente: si hay
    texto dentro de esa zona, tapa solo las palabras exactas que caen en
    ella (nada de manchas negras gigantes). Si no hay texto, o hay una imagen
    debajo (una foto, una firma, un escaneo con OCR…), censura además el
    rectángulo completo tal como se arrastró: el texto reconocido puede no
    incluir todo lo que se ve."""
    if not HAS_FITZ:
        return False
    try:
        pg = doc[page_idx]
        # `bbox` viene de lo que se ve en pantalla; en una página girada hay que pasarlo a la hoja sin girar
        r = (fitz.Rect(*bbox) * pg.derotation_matrix).normalize()
        hits = []
        for w in pg.get_text("words"):
            wr = fitz.Rect(w[:4])
            # rozar la línea de al lado no cuenta: tiene que entrar una parte apreciable de su altura
            over = min(wr.y1, r.y1) - max(wr.y0, r.y0)
            if wr.intersects(r) and over >= 0.35 * min(wr.height, r.height):
                hits.append(wr)
        images = pg.get_image_info()
        on_image = bool(images) and (bool(pg.rotation) or any(fitz.Rect(i["bbox"]).intersects(r) for i in images))
        _redact_text_rects(pg, hits)
        if on_image or not hits:
            pg.add_redact_annot(r, fill=(0, 0, 0))
            pg.apply_redactions(images=fitz.PDF_REDACT_IMAGE_PIXELS)
        return True
    except Exception:
        return False
