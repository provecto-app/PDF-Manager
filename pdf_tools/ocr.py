# -*- coding: utf-8 -*-
"""Reconocimiento de texto y revisión del resultado."""
import os

import fitz

import numfix
from i18n import tr

from .common import ToolError, _open, out_path
from .stamps import _page_font
from .ocr_langs import DEFAULT_LANGS, LANG_NAMES, _ascii_tessdata, available_languages
from .ocr_image import _deskew_angle, _find_rules, _pil_from_pix, prepare_image


def ocr_needed_pages(doc, min_chars: int = 25) -> list:
    """Páginas sin texto real (escaneadas)."""
    out = []
    for i in range(len(doc)):
        if len(doc[i].get_text().strip()) < min_chars:
            out.append(i)
    return out


def _text_font():
    for p in (r"C:\Windows\Fonts\arial.ttf", r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\calibri.ttf"):
        if os.path.exists(p):
            return p
    return None


def _ocr_layer(prep: dict, lang: str, folder: str):
    """Texto reconocido: [(x0, y0, x1, y1, texto)] en píxeles de la imagen enderezada (sin ampliar)."""
    pm = fitz.Pixmap(fitz.csRGB, prep["img"].width, prep["img"].height, prep["img"].tobytes(), False)
    layer = fitz.open("pdf", pm.pdfocr_tobytes(language=lang, tessdata=folder))
    lp = layer[0]
    sx, sy = prep["img"].width / lp.rect.width, prep["img"].height / lp.rect.height
    f = prep["factor"]
    out = [(w[0] * sx / f, w[1] * sy / f, w[2] * sx / f, w[3] * sy / f, w[4]) for w in lp.get_text("words")]
    layer.close()
    return out


def _page_rect_of(prep: dict, page_rect, w: tuple) -> tuple:
    """Caja de una palabra (píxeles de la imagen enderezada) → puntos de la página original."""
    import math
    cx, cy = prep["w"] / 2.0, prep["h"] / 2.0
    th = math.radians(prep["angle"])
    cs, sn = math.cos(th), math.sin(th)
    pts = []
    for x, y in ((w[0], w[1]), (w[2], w[1]), (w[2], w[3]), (w[0], w[3])):
        dx, dy = x - cx, y - cy
        pts.append((cx + dx * cs - dy * sn, cy + dx * sn + dy * cs))      # inversa del giro de PIL
    kx, ky = page_rect.width / prep["w"], page_rect.height / prep["h"]
    xs, ys = [p[0] * kx for p in pts], [p[1] * ky for p in pts]
    return (min(xs) + page_rect.x0, min(ys) + page_rect.y0, max(xs) + page_rect.x0, max(ys) + page_rect.y0)


def _write_invisible_text(page, words: list, fontfile):
    """Escribe las palabras (en el orden dado) como texto invisible, ajustado a su caja."""
    fname, font = _page_font(page, fontfile, "ocrtxt")
    rot, back = page.rotation, page.derotation_matrix
    failed = 0
    for x0, y0, x1, y1, text in words:
        text = str(text)
        bh, bw = y1 - y0, x1 - x0
        if bh < 1 or bw < 1 or not text.strip():
            continue
        fs = max(3.0, bh * 0.92)
        tl = font.text_length(text, fontsize=fs)
        if tl <= 0:
            continue
        sx = max(0.25, min(4.0, bw / tl))
        base = fitz.Point(x0, y1 - bh * 0.2)
        try:
            base = base * back                                 # las cajas están como se ve la página, con su giro
            page.insert_text(base, text, fontsize=fs, fontname=fname, render_mode=3,
                             morph=(base, fitz.Matrix(sx, 1) * fitz.Matrix(rot)))
        except Exception:
            failed += 1                                        # una palabra rara no estropea la página…
    if failed and failed >= len(words) / 2:                    # …pero si fallan casi todas, no se da por bueno
        raise ToolError("No se ha podido escribir el texto reconocido en el PDF.")


def native_dpi(page) -> float:
    """Resolución real del escaneo de la página (píxeles de su imagen principal por pulgada), 0 si no hay."""
    try:
        best, area = 0.0, 0.0
        for info in page.get_image_info():
            bw = info["bbox"][2] - info["bbox"][0]
            bh = info["bbox"][3] - info["bbox"][1]
            if bw > 0 and bw * bh > area:
                area, best = bw * bh, info["width"] * 72.0 / bw
        return best
    except Exception:
        return 0.0


def render_dpi_for(page, dpi: int) -> int:
    """Se lee a la resolución del propio escaneo (sin reescalar, que disimula el ruido y emborrona), con un tope
    según la calidad elegida; si la página no es una imagen, a la calidad elegida."""
    nat = native_dpi(page)
    if nat <= 0:
        return dpi
    cap = {150: 220, 200: 300, 300: 400}.get(dpi, int(dpi * 1.4))
    return int(max(100, min(nat, cap)))


# ── Motor RapidOCR (redes neuronales, local y gratuito): mejor que Tesseract en fotos y baja calidad ──
_RAPID = None


def rapid_available() -> bool:
    try:
        import rapidocr  # noqa: F401
        return True
    except Exception:
        return False


def _rapid_engine():
    global _RAPID
    if _RAPID is None:
        from rapidocr import RapidOCR
        _RAPID = RapidOCR()
    return _RAPID


def _prepare_rapid(pix, enhance: bool) -> dict:
    """Imagen para RapidOCR y lo necesario para volver a las coordenadas de la página (igual que prepare_image): gira la
    página hasta que el texto quede recto y agranda si la letra es diminuta. No limpia ni borra rayas (la red lo tolera)."""
    from PIL import Image, ImageOps
    im = _pil_from_pix(pix)
    w, h = im.size
    gray = ImageOps.autocontrast(im.convert("L"), cutoff=1)
    angle = 0.0
    if enhance:
        angle = _deskew_angle(gray)
        if angle:
            im = im.rotate(angle, resample=Image.BICUBIC, fillcolor=(255, 255, 255))
            gray = gray.rotate(angle, resample=Image.BICUBIC, fillcolor=255)
    h_lines, v_lines, _clear = _find_rules(gray) if enhance else ([], [], None)
    factor = 1.0                                               # RapidOCR ya redimensiona por su cuenta: agrandar no ayuda
    return {"img": im, "w": w, "h": h, "angle": angle, "factor": factor, "h_lines": h_lines, "v_lines": v_lines,
            "noise": 0.0, "mode": "rapidocr"}


def _rapid_words(prep: dict) -> list:
    """Palabras [(x0, y0, x1, y1, texto)] en el espacio (w, h) de la imagen enderezada. RapidOCR da líneas con su caja:
    cada línea se reparte entre sus palabras en proporción a su número de caracteres."""
    import numpy as np
    res = _rapid_engine()(np.ascontiguousarray(np.asarray(prep["img"].convert("RGB"))[:, :, ::-1]))   # BGR, como OpenCV
    boxes = getattr(res, "boxes", None)
    txts = getattr(res, "txts", None)
    if boxes is None or not txts:
        return []
    f = prep["factor"]
    out = []
    for box, txt in zip(boxes, txts):
        xs = [float(p[0]) / f for p in box]
        ys = [float(p[1]) / f for p in box]
        x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
        parts = str(txt).split()
        if not parts:
            continue
        total = sum(len(s) for s in parts) + (len(parts) - 1)
        cur = x0
        for s in parts:
            wpx = (x1 - x0) * len(s) / total
            out.append((cur, y0, cur + wpx, y1, s))
            cur += wpx + (x1 - x0) / total
    return out


def ocr_page_words(page, languages: list, dpi: int = 200, enhance: bool = True, folder: str = "",
                   engine: str = "tesseract") -> dict:
    """OCR de una página sin modificarla: palabras, bloques de maquetación y cómo se ha preparado la imagen."""
    import layout_tools as lt
    dpi = render_dpi_for(page, dpi)
    if engine == "rapid" and rapid_available():
        nat = native_dpi(page)                                 # a la resolución real de la imagen: sin reescalar píxeles
        pix = page.get_pixmap(dpi=int(round(nat)) if nat > 0 else dpi)
        prep = _prepare_rapid(pix, enhance)
        words = _rapid_words(prep)
    else:
        pix = page.get_pixmap(dpi=dpi)
        prep = prepare_image(pix, enhance, dpi)
        words = _ocr_layer(prep, "+".join(languages), folder)
    blocks = lt.analyze(words, prep["h_lines"], prep["v_lines"])
    return {"prep": prep, "words": words, "blocks": blocks}


def ocr(path: str, languages: list, dpi: int = 200, only_scanned: bool = True, password: str = "",
        progress=None, enhance: bool = True, precise: bool = False, engine: str = "tesseract",
        review: bool = False) -> dict:
    """Añade una capa de texto invisible a las páginas escaneadas: la página original NO se toca (misma imagen,
    mismo peso), pero pasa a poder buscarse y copiarse, con el texto en orden de lectura (columnas separadas,
    tablas por filas, párrafos). `enhance` prepara la imagen (ruido, inclinación, líneas de tabla) antes de leer.
    `languages` p. ej. ['spa', 'eng']. progress(i, n) opcional.
    Con `review` no se escribe nada: se devuelve el texto leído de cada página (por líneas y con su posición) para que
    la persona lo revise y lo corrija; después `ocr_apply` guarda el resultado."""
    use_rapid = engine == "rapid" and rapid_available()
    avail = available_languages()
    missing = [l for l in languages if l not in avail]
    if not use_rapid and (not languages or missing):
        raise ToolError("Faltan los datos del idioma: {langs}",
                        langs=", ".join(tr(LANG_NAMES.get(l, l)) for l in (missing or ["?"])))
    folder = "" if use_rapid else _ascii_tessdata(languages, avail, precise)
    doc = _open(path, password)
    try:
        pages = ocr_needed_pages(doc) if only_scanned else list(range(len(doc)))
        if not pages:
            raise ToolError("Todas las páginas ya tienen texto: no hay nada que reconocer.")
        import layout_tools as lt
        fontfile = _text_font()
        n_words = n_tables = 0
        pages_data, rotated = [], []
        fixer = numfix.NumberFixer(languages)          # separadores de miles/decimales mal leídos
        for k, i in enumerate(pages):
            if progress:
                progress(k, len(pages))
            page = doc[i]
            if page.rotation and not use_rapid:                   # página girada: se reemplaza por su versión con texto
                if review:
                    rotated.append(i)
                    continue
                _ocr_replace_page(doc, i, "+".join(languages), folder, dpi)
                n_words += len(doc[i].get_text().split())
                continue
            res = ocr_page_words(page, languages, dpi, enhance, folder, "rapid" if use_rapid else "tesseract")
            prep = res["prep"]
            ordered = [(*_page_rect_of(prep, page.rect, w), w[4]) for w in lt.ordered_words(res["blocks"])]
            if not review:
                fixer.learn(ordered)
                ordered, _info = fixer.fix(ordered)
            n_words += len(ordered)
            n_tables += sum(1 for b in res["blocks"] if b.kind == "table")
            if review:
                pages_data.append(_review_page(i, page, res, fixer))
                continue
            _write_invisible_text(page, ordered, fontfile)
        if review:
            if progress:
                progress(len(pages), len(pages))
            return {"review": True, "src": path, "password": password, "pages": pages_data, "rotated": rotated,
                    "languages": list(languages), "precise": precise, "dpi": dpi, "words": n_words,
                    "tables": n_tables, "n_pages": len(pages)}
        try:
            doc.subset_fonts()
        except Exception:
            pass
        dest = out_path(path, "_ocr")
        doc.save(str(dest), garbage=4, deflate=True)
    finally:
        doc.close()
    if progress:
        progress(len(pages), len(pages))
    return {"out": str(dest), "pages": len(pages), "words": n_words, "tables": n_tables}


# ── Revisión del texto reconocido ───────────────────────────────────────
def _group_lines(words: list) -> list:
    """Palabras en orden de lectura → líneas [{"words", "bbox", "text"}] (misma altura, avanzando hacia la derecha)."""
    lines: list = []
    for w in words:
        if lines:
            cur = lines[-1]
            ov = min(cur["y1"], w[3]) - max(cur["y0"], w[1])
            h = min(cur["y1"] - cur["y0"], w[3] - w[1])
            if h > 0 and ov > 0.5 * h and w[0] > cur["words"][-1][0] - 0.3 * h:
                cur["words"].append(w)
                cur["y0"], cur["y1"] = min(cur["y0"], w[1]), max(cur["y1"], w[3])
                continue
        lines.append({"words": [w], "y0": w[1], "y1": w[3]})
    out = []
    for ln in lines:
        ws = ln["words"]
        out.append({"words": ws, "text": " ".join(str(w[4]) for w in ws),
                    "bbox": (min(w[0] for w in ws), ln["y0"], max(w[2] for w in ws), ln["y1"])})
    return out


def _review_page(i: int, page, res: dict, fixer=None) -> dict:
    """Lo leído en una página, en puntos de página: líneas (con su bloque), rayas de tabla y tamaño. Con `fixer` se
    corrigen los separadores de las cantidades y cada línea lleva en «marks» las palabras corregidas o dudosas."""
    prep = res["prep"]
    blocks_ws = [[(*_page_rect_of(prep, page.rect, w), w[4]) for w in b.ordered if str(w[4]).strip()]
                 for b in res["blocks"]]
    info = {}
    if fixer is not None:
        fixer.learn([w for ws in blocks_ws for w in ws])
        fixed = []
        for ws in blocks_ws:
            ws, inf = fixer.fix(ws)
            info.update(inf)
            fixed.append(ws)
        blocks_ws = fixed
    lines = []
    for bi, ws in enumerate(blocks_ws):
        for ln in _group_lines(ws):
            ln["block"] = bi
            marks = {wi: info[k] for wi, w in enumerate(ln["words"])
                     if (k := tuple(round(float(v), 2) for v in w[:4])) in info}
            if marks:
                ln["marks"] = marks
            lines.append(ln)
    rules = []
    for y, x0, x1 in prep.get("h_lines", []):
        rules.append(_page_rect_of(prep, page.rect, (x0, y, x1, y)))
    for x, y0, y1 in prep.get("v_lines", []):
        rules.append(_page_rect_of(prep, page.rect, (x, y0, x, y1)))
    r = page.rect
    return {"index": i, "rect": (r.x0, r.y0, r.x1, r.y1), "lines": lines, "rules": rules}


def review_text(pd: dict) -> str:
    """Texto de una página para editarlo: una línea por renglón y una línea en blanco entre bloques."""
    out, prev = [], None
    for ln in pd["lines"]:
        if prev is not None and ln.get("block") != prev:
            out.append("")
        out.append(ln["text"])
        prev = ln.get("block")
    return "\n".join(out)


def align_lines(old: list, new: list) -> list:
    """Empareja las líneas antiguas con las editadas: [(i_antigua | None, j_nueva | None)] en orden."""
    import difflib
    res = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if tag == "equal":
            res += [(i1 + k, j1 + k) for k in range(i2 - i1)]
        elif tag == "replace":
            n = min(i2 - i1, j2 - j1)
            res += [(i1 + k, j1 + k) for k in range(n)]
            res += [(i1 + k, None) for k in range(n, i2 - i1)]
            res += [(None, j1 + k) for k in range(n, j2 - j1)]
        elif tag == "delete":
            res += [(i, None) for i in range(i1, i2)]
        else:
            res += [(None, j) for j in range(j1, j2)]
    return res


def _line_words(bbox: tuple, old_words: list, text: str) -> list:
    """Reparte el texto corregido de una línea en palabras con caja. Si hay las mismas palabras que antes, cada una
    conserva su sitio; si no, se reparten a lo ancho de la línea en proporción a su longitud."""
    parts = text.split()
    if not parts:
        return []
    if len(parts) == len(old_words):
        return [(*w[:4], s) for w, s in zip(old_words, parts)]
    x0, y0, x1, y1 = bbox
    total = sum(len(s) for s in parts) + len(parts) - 1
    cur, out = x0, []
    for s in parts:
        wpx = (x1 - x0) * len(s) / total
        out.append((cur, y0, cur + wpx, y1, s))
        cur += wpx + (x1 - x0) / total
    return out


def edited_lines(pd: dict, new_text: str) -> list:
    """Líneas finales de una página tras la corrección de la persona (con posición): las que no cambian se quedan donde
    estaban, las corregidas conservan su sitio y las nuevas se colocan bajo la anterior."""
    old = pd["lines"]
    new = [s.strip() for s in new_text.split("\n") if s.strip()]
    x0p, y0p, x1p, y1p = pd["rect"]
    out, prev = [], None
    for oi, nj in align_lines([l["text"] for l in old], new):
        if nj is None:
            continue
        if oi is not None:
            ln = old[oi]
            ln = {"bbox": ln["bbox"], "text": new[nj], "block": ln.get("block", 0),
                  "words": _line_words(ln["bbox"], ln["words"], new[nj]) if new[nj] != ln["text"] else ln["words"]}
        else:
            if prev is not None:
                a, b, c, d = prev["bbox"]
                h = max(d - b, 8.0)
                box = (a, min(d, y1p - h), a + max((c - a) * len(new[nj]) / max(1, len(prev["text"])), 20.0),
                       min(d + h, y1p))
                blk = prev["block"]
            else:
                box, blk = (x0p + 36, y0p + 36, x1p - 36, y0p + 48), 0
            ln = {"bbox": box, "text": new[nj], "block": blk, "words": _line_words(box, [], new[nj])}
        out.append(ln)
        prev = ln
    return out


def _draw_page_text(newp, lines: list, rules: list, fontfile):
    """Dibuja a la vista el texto de las líneas (cada palabra en su caja) y las rayas de las tablas."""
    for x0, y0, x1, y1 in rules:
        newp.draw_line((x0, y0), (x1, y1), color=(0.45, 0.45, 0.45), width=0.6)
    if fontfile:
        newp.insert_font(fontname="ocrdraw", fontfile=fontfile)
        font = fitz.Font(fontfile=fontfile)
        fname = "ocrdraw"
    else:
        font, fname = fitz.Font("helv"), "helv"
    helv = fitz.Font("helv")
    for ln in lines:
        words = ln["words"]
        if not words:
            continue
        bh = max(w[3] - w[1] for w in words)
        cap = max(4.0, bh * 0.85)
        base = ln["bbox"][3] - bh * 0.2
        runs, cur = [], [words[0]]                       # tramos de texto continuo (se separan en huecos grandes: columnas)
        for prev, w in zip(words, words[1:]):
            if w[0] - prev[2] <= bh * 0.9:
                cur.append(w)
            else:
                runs.append(cur)
                cur = [w]
        runs.append(cur)
        texts = [(r[0][0], r[-1][2], " ".join(str(w[4]) for w in r)) for r in runs]
        latin = all(ord(c) < 256 for _a, _b, s in texts for c in s)      # Helvetica estándar: espacios normales al copiar
        f_obj, f_name = (helv, "helv") if latin else (font, fname)
        fs = cap                                         # un solo tamaño por línea: el que cabe en todos sus tramos
        for x0, x1, s in texts:
            tl = f_obj.text_length(s, fontsize=cap)
            if tl > 0:
                fs = min(fs, cap * (x1 - x0) / tl)
        fs = max(cap * 0.5, fs)
        for x0, x1, s in texts:
            try:
                newp.insert_text((x0, base), s, fontname=f_name, fontsize=fs, color=(0, 0, 0))
            except Exception:
                pass


def ocr_apply(review: dict, texts: dict, searchable: bool = True, redrawn: bool = False, progress=None) -> dict:
    """Guarda lo revisado. `texts` = {índice de página: texto corregido}. `searchable`: el PDF de siempre con la imagen y
    el texto (corregido) invisible detrás. `redrawn`: PDF nuevo en el que el texto se dibuja a la vista, sin la imagen.
    Devuelve {"out": ruta del primero, "outs": [rutas], "pages", "words"}."""
    src = review["src"]
    doc = _open(src, review.get("password", ""))
    outs, n_words = [], 0
    final = {}
    try:
        for pd in review["pages"]:
            final[pd["index"]] = edited_lines(pd, texts.get(pd["index"], review_text(pd)))
        fontfile = _text_font()
        total = len(final) + 1
        if searchable:
            if review["rotated"]:
                avail = available_languages()
                folder = _ascii_tessdata(review["languages"], avail, review.get("precise", False))
                for i in review["rotated"]:
                    _ocr_replace_page(doc, i, "+".join(review["languages"]), folder, review.get("dpi", 200))
            for k, (i, lines) in enumerate(final.items()):
                if progress:
                    progress(k, total)
                words = [w for ln in lines for w in ln["words"]]
                _write_invisible_text(doc[i], words, fontfile)
                n_words += len(words)
            try:
                doc.subset_fonts()
            except Exception:
                pass
            dest = out_path(src, "_ocr")
            doc.save(str(dest), garbage=4, deflate=True)
            outs.append(str(dest))
        else:
            n_words = sum(len(ln["words"]) for ls in final.values() for ln in ls)
        if redrawn:
            new = fitz.open()
            rules = {pd["index"]: pd["rules"] for pd in review["pages"]}
            orig = _open(src, review.get("password", ""))
            try:
                for i in range(orig.page_count):
                    if i in final:
                        r = orig[i].rect
                        np_ = new.new_page(width=r.width, height=r.height)
                        _draw_page_text(np_, final[i], rules.get(i, []), fontfile)
                    else:
                        new.insert_pdf(orig, from_page=i, to_page=i)
                dest2 = out_path(src, "_texto")
                new.save(str(dest2), garbage=4, deflate=True)
                outs.append(str(dest2))
            finally:
                orig.close()
                new.close()
    finally:
        doc.close()
    if progress:
        progress(1, 1)
    return {"out": outs[0], "outs": outs, "pages": len(final), "words": n_words}


def _ocr_replace_page(doc, i: int, lang: str, folder: str, dpi: int):
    """Plan B para páginas con giro: se sustituye la página por una imagen con la capa de texto."""
    page = doc[i]
    pm = page.get_pixmap(dpi=dpi)
    layer = fitz.open("pdf", pm.pdfocr_tobytes(language=lang, tessdata=folder))
    keep = page.rect
    new = doc.new_page(pno=i + 1, width=keep.width, height=keep.height)
    new.show_pdf_page(new.rect, layer, 0)
    layer.close()
    doc.delete_page(i)


# ── Maquetación de una página para copiar zonas ──────────────────────────
def page_layout(page, languages: list | None = None, dpi: int = 200, enhance: bool = True,
                engine: str = "tesseract") -> dict:
    """Palabras, líneas y bloques de una página, listos para copiar zonas. Si la página tiene texto se usa tal cual;
    si es un escaneo se reconoce al momento (no se modifica el PDF). Todo queda en un mismo sistema de coordenadas
    ("espacio de análisis"), que para un escaneo girado es el de la imagen enderezada. Devuelve
    {"words", "h_lines", "v_lines", "blocks", "ocr", "angle", "w", "h", "rect"}."""
    import layout_tools as lt
    rect = page.rect
    words = [(w[0], w[1], w[2], w[3], w[4]) for w in page.get_text("words")]
    if len(" ".join(w[4] for w in words)) >= 25:
        hl, vl = lt.lines_from_page(page)
        return {"words": words, "h_lines": hl, "v_lines": vl, "blocks": lt.analyze(words, hl, vl), "ocr": False,
                "angle": 0.0, "w": rect.width, "h": rect.height, "rect": rect}
    avail = available_languages()
    langs = [l for l in (languages or []) if l in avail] or [l for l in DEFAULT_LANGS if l in avail][:1]
    use_rapid = engine == "rapid" and rapid_available()
    if not langs and not use_rapid:
        raise ToolError("Esta página es una imagen y no hay ningún idioma de OCR instalado (Herramientas → OCR).")
    folder = "" if use_rapid else _ascii_tessdata(langs, avail)
    res = ocr_page_words(page, langs, dpi, enhance, folder, "rapid" if use_rapid else "tesseract")
    prep = res["prep"]
    return {"words": res["words"], "h_lines": [(y / 1.0, x0, x1) for y, x0, x1 in prep["h_lines"]],
            "v_lines": prep["v_lines"], "blocks": res["blocks"], "ocr": True, "angle": prep["angle"],
            "w": prep["w"], "h": prep["h"], "rect": rect, "langs": langs}


def to_analysis_rect(entry: dict, rect: tuple) -> tuple:
    """Rectángulo en puntos de página → espacio de análisis de `page_layout`."""
    if not entry["ocr"]:
        return rect
    import math
    r = entry["rect"]
    kx, ky = entry["w"] / r.width, entry["h"] / r.height
    cx, cy = entry["w"] / 2.0, entry["h"] / 2.0
    th = math.radians(entry["angle"])
    cs, sn = math.cos(th), math.sin(th)
    pts = []
    for x, y in ((rect[0], rect[1]), (rect[2], rect[1]), (rect[2], rect[3]), (rect[0], rect[3])):
        px, py = (x - r.x0) * kx, (y - r.y0) * ky
        dx, dy = px - cx, py - cy
        pts.append((cx + dx * cs + dy * sn, cy - dx * sn + dy * cs))
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return (min(xs), min(ys), max(xs), max(ys))


def from_analysis_rect(entry: dict, rect: tuple) -> tuple:
    """Rectángulo del espacio de análisis → puntos de página (para dibujar en pantalla)."""
    if not entry["ocr"]:
        return rect
    prep = {"w": entry["w"], "h": entry["h"], "angle": entry["angle"]}
    return _page_rect_of(prep, entry["rect"], rect)
