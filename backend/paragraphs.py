# -*- coding: utf-8 -*-
"""Leer el texto de una página: fragmentos, líneas y párrafos."""
import re

import winfonts

from .common import fitz
from .redact import _core_rect, _line_dirs
from .fonts import _insert_text_with_fallback
from .geometry import _doc_geometry


def get_page_text_spans(doc, page_idx: int) -> list[dict]:
    """Fragmentos de texto de una página (de un documento ya abierto), con
    su caja en puntos PDF (mismo sistema que page.rect), tamaño y fuente."""
    try:
        pg = doc[page_idx]
        data = pg.get_text("dict")
    except Exception:
        return []
    spans = []
    for block in data.get("blocks", []):
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                text = span.get("text", "")
                if not text.strip():
                    continue
                spans.append({
                    "text": text,
                    "bbox": tuple(span["bbox"]),
                    "size": span.get("size", 10.0),
                    "color": span.get("color", 0),
                    "font": span.get("font", ""),
                })
    return spans


def recolor_text_in_boxes(doc, page_idx: int, boxes: list, rgb) -> int:
    """Cambia el color del texto que queda dentro de las cajas (p. ej. a azul de hipervínculo) conservando la fuente, el
    tamaño y la posición. Solo cambia lo que está dentro: un tramo a medias de una línea se parte en lo que se
    recolorea y lo que no. Devuelve cuántos tramos cambió."""
    try:
        pg = doc[page_idx]
        data = pg.get_text("rawdict")
    except Exception:
        return 0
    zones = [fitz.Rect(b) for b in boxes]
    runs = []
    for block in data.get("blocks", []):
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                cur = []
                for ch in span.get("chars", []):
                    cb = fitz.Rect(ch["bbox"])
                    centre = fitz.Point((cb.x0 + cb.x1) / 2, (cb.y0 + cb.y1) / 2)
                    if any(z.contains(centre) for z in zones):
                        cur.append(ch)
                    elif cur:
                        runs.append((span, cur))
                        cur = []
                if cur:
                    runs.append((span, cur))
    clean = []
    for span, chars in runs:                      # sin espacios sueltos al principio o al final de un tramo
        while chars and not chars[0]["c"].strip():
            chars = chars[1:]
        while chars and not chars[-1]["c"].strip():
            chars = chars[:-1]
        if chars:
            clean.append((span, chars))
    if not clean:
        return 0
    dirs = _line_dirs(pg)
    for _span, chars in clean:
        r = fitz.Rect(chars[0]["bbox"])
        for ch in chars[1:]:
            r |= fitz.Rect(ch["bbox"])
        pg.add_redact_annot(_core_rect(r, dirs), fill=False)
    pg.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=fitz.PDF_REDACT_LINE_ART_NONE,
                        text=fitz.PDF_REDACT_TEXT_REMOVE)
    color = tuple(float(c) for c in rgb)
    for span, chars in clean:
        text = "".join(ch["c"] for ch in chars)
        font = span.get("font", "")
        flags = span.get("flags", 0)
        bold, italic = winfonts.style_from_ps_name(font)
        bold, italic = bold or bool(flags & 16), italic or bool(flags & 2)
        matched, family = winfonts.find_font_file(font) if font else (None, "")
        if matched and (bold or italic):
            matched = winfonts.find_styled_font(family, bold, italic) or matched
        base14 = {(False, False): "helv", (True, False): "hebo", (False, True): "heit", (True, True): "hebi"}[(bold, italic)]
        _insert_text_with_fallback(pg, fitz.Point(chars[0]["origin"]), text, float(span.get("size", 10.0)), matched,
                                   color, base14)
    return len(clean)


# ── Edición por párrafos con reflujo ──────────────────────────────────────
_LABEL_RE = re.compile(r"^\s*(?:\(?[A-Za-z0-9]{1,4}(?:\.[A-Za-z0-9]{1,4})*[\.\)]|[-–—•·*])\s*$")


def _is_label(text: str) -> bool:
    """Etiqueta de lista: «h)», «3.», una viñeta o una flecha."""
    t = text.strip()
    return bool(t) and (bool(_LABEL_RE.match(t)) or (len(t) == 1 and not t.isalnum()))


def _span_style(s: dict) -> dict:
    font = s.get("font", "")
    bold, italic = winfonts.style_from_ps_name(font)
    flags = s.get("flags", 0)
    return {"font": font, "family": None, "bold": bold or bool(flags & 16),
            "italic": italic or bool(flags & 2), "size": round(float(s.get("size", 10.0)), 1),
            "color": int(s.get("color", 0)) & 0xFFFFFF}


def _mk_line(spans: list, bbox: tuple, y: float) -> dict:
    label = False
    if spans and _is_label(spans[0]["text"]):
        rest = [s for s in spans[1:] if s["text"].strip()]
        if rest:
            first = spans.index(rest[0])
            label = (first > 1 or spans[0]["text"].endswith(" ")      # hay un espacio de por medio
                     or rest[0]["bbox"][0] - spans[0]["bbox"][2] > 1.0)
    return {"spans": spans, "bbox": tuple(bbox), "y": y, "label": label}


def _merge_lines(a: dict, b: dict) -> dict:
    """Dos trozos de la misma línea visual (p. ej. «h)» y su texto), de izquierda a derecha."""
    bb = (min(a["bbox"][0], b["bbox"][0]), min(a["bbox"][1], b["bbox"][1]),
          max(a["bbox"][2], b["bbox"][2]), max(a["bbox"][3], b["bbox"][3]))
    return _mk_line(a["spans"] + b["spans"], bb, b["y"])


def _label_only(line: dict) -> bool:
    """Línea que es solo una etiqueta o viñeta (puede ir seguida de un espacio)."""
    sp = line["spans"]
    return bool(sp) and _is_label(sp[0]["text"]) and all(not s["text"].strip() for s in sp[1:])


def _same_line(prev: dict, cur: dict) -> bool:
    """¿cur es la continuación, a la derecha y a la misma altura, de prev?"""
    size = float(prev["spans"][0].get("size", 10.0))
    gap = cur["bbox"][0] - prev["bbox"][2]
    label_only = _label_only(prev)
    return (abs(cur["y"] - prev["y"]) < 0.4 * size and gap >= -1
            and (gap < 80 if label_only else gap < 1.5 * size))


def _read_lines(block: dict) -> list[dict]:
    """Líneas de un bloque (sin las que solo tienen espacios)."""
    lines: list[dict] = []
    for ln in block.get("lines", []):
        spans = [s for s in ln.get("spans", []) if s.get("text") is not None]
        if not "".join(s["text"] for s in spans).strip():
            continue
        lines.append(_mk_line(spans, ln["bbox"], spans[0]["origin"][1]))
    return lines


def _attach_labels(lines: list[dict]) -> list[dict]:
    """Une cada etiqueta suelta («e)», una viñeta) con la línea del cuerpo que tiene a su
    derecha, aunque no sean consecutivas (tras mover contenido, PyMuPDF las separa)."""
    out = list(lines)
    for lab in [ln for ln in lines if _label_only(ln)]:
        size = float(lab["spans"][0].get("size", 10.0))
        best = None
        for other in out:
            if other is lab or _label_only(other):
                continue
            gap = other["bbox"][0] - lab["bbox"][2]
            if abs(other["y"] - lab["y"]) < 0.5 * size and 0 <= gap < 80:
                if best is None or gap < best[0]:
                    best = (gap, other)
        if best is not None:
            merged = _merge_lines(lab, best[1])
            out[out.index(best[1])] = merged
            out.remove(lab)
    return out


def _join_same_baseline(lines: list[dict]) -> list[dict]:
    out: list[dict] = []
    for ln in lines:
        if out and _same_line(out[-1], ln):
            out[-1] = _merge_lines(out[-1], ln)
        else:
            out.append(ln)
    return out


def _line_style(line: dict) -> tuple:
    """Estilo dominante de una línea (tamaño, negrita, color), sin contar la etiqueta."""
    spans = [s for s in line["spans"][1:] if s["text"].strip()] if line["label"] else line["spans"]
    weight: dict[tuple, int] = {}
    for s in spans:
        st = _span_style(s)
        key = (round(st["size"] * 2) / 2, st["bold"], st["color"])
        weight[key] = weight.get(key, 0) + len(s["text"].strip())
    return max(weight, key=weight.get) if weight else (0, False, 0)


def _split_lines(lines: list[dict]) -> list[tuple[list[dict], float | None]]:
    """Agrupa las líneas de la página en párrafos (PyMuPDF los reparte en bloques que
    no coinciden con ellos). Un párrafo nuevo empieza tras un hueco mayor que el
    interlineado de ese tamaño de letra, al cambiar el estilo de la línea, en una
    línea con etiqueta de lista o si la línea sube (otra columna)."""
    pitches: dict[float, float] = {}
    for a, b in zip(lines, lines[1:]):
        ka, kb = _line_style(a), _line_style(b)
        gap = b["y"] - a["y"]
        if ka == kb and 0.5 < gap < 3 * (ka[0] or 10.0):
            pitches[ka[0]] = min(pitches.get(ka[0], gap), gap)
    groups: list[tuple[list[dict], float | None]] = []
    for ln in lines:
        new = not groups
        if groups:
            prev = groups[-1][0][-1]
            size = _line_style(prev)[0] or 10.0
            hint = pitches.get(size)
            gap = ln["y"] - prev["y"]
            new = (gap < 0.5 or gap > (hint or size * 1.25) * 1.2 or ln["label"]
                   or _line_style(ln) != _line_style(prev))
        if new:
            groups.append(([], pitches.get(_line_style(ln)[0])))
        groups[-1][0].append(ln)
    return groups


def get_page_paragraphs(doc, page_idx: int, manual: bool = False) -> list[dict]:
    """Párrafos de una página, con su texto en tramos de estilo (runs), la etiqueta de
    lista si la tiene, la sangría, la alineación (izquierda, centro, justificado),
    el interlineado, el margen derecho hasta el que puede crecer y la franja
    horizontal que se desplaza si cambia su altura."""
    try:
        pg = doc[page_idx]
        data = pg.get_text("dict")
        page_w = pg.rect.width
    except Exception:
        return []
    all_lines: list[dict] = []
    for b in data.get("blocks", []):
        if b.get("type") == 0:
            all_lines.extend(_read_lines(b))
    joined = _join_same_baseline(_attach_labels(all_lines))
    # Modo manual: cada línea es una unidad, sin deducir párrafos ni listas.
    groups = [([ln], None) for ln in joined] if manual else _split_lines(joined)
    if not groups:
        return []
    margin_right = page_w - _doc_geometry(doc)["left"]       # margen simétrico al izquierdo

    paras = []
    for lines, base in groups:
        label = lines[0]["spans"][0] if lines[0]["label"] else None
        def _after_label(sp):
            sp = sp[1:]
            while sp and not sp[0]["text"].strip():
                sp = sp[1:]
            return sp

        body = [(_after_label(ln["spans"]) if (i == 0 and label) else ln["spans"])
                for i, ln in enumerate(lines)]
        x0 = min(ln["bbox"][0] for ln in lines)
        y0 = min(ln["bbox"][1] for ln in lines)
        x1 = max(ln["bbox"][2] for ln in lines)
        y1 = max(ln["bbox"][3] for ln in lines)
        x_first = body[0][0]["bbox"][0]
        x_cont = body[1][0]["bbox"][0] if len(lines) > 1 else x_first
        rights = [sp[-1]["bbox"][2] for sp in body]
        line_right_max = max(rights)

        # tramos de texto con su estilo; saltos de línea solo donde la línea era corta
        runs: list[dict] = []

        def add(text: str, st: dict):
            if not text:
                return
            if runs and all(runs[-1][k] == st[k] for k in st):
                runs[-1]["text"] += text
            else:
                runs.append({"text": text, **st})

        for i, sp in enumerate(body):
            for s in sp:
                add(s["text"].replace("\xa0", " ").replace("\xad", "-"), _span_style(s))
            if i < len(lines) - 1:
                full = rights[i] >= line_right_max - 0.2 * max(line_right_max - x_cont, 1.0)
                last = runs[-1] if runs else None
                if last is not None:
                    st = {k: last[k] for k in ("font", "family", "bold", "italic", "size", "color")}
                    if full:
                        if not last["text"].endswith(" "):
                            add(" ", st)
                    else:
                        last["text"] = last["text"].rstrip()
                        add("\n", st)
        if runs:
            runs[0]["text"] = runs[0]["text"].lstrip()
            if not runs[-1]["text"].strip():
                runs.pop()
        text = "".join(r["text"] for r in runs)

        weight: dict[tuple, int] = {}
        for r in runs:
            key = (r["size"], r["color"], r["font"])
            weight[key] = weight.get(key, 0) + len(r["text"].strip())
        dom = max(weight, key=weight.get) if weight else (10.0, 0, "")
        size, color, font = float(dom[0]), dom[1], dom[2]
        origins = [ln["y"] for ln in lines]
        diffs = sorted(b2 - a for a, b2 in zip(origins, origins[1:]) if b2 - a > 0.5)
        pitch = diffs[len(diffs) // 2] if diffs else (base or size * 1.2)
        pitch = min(max(pitch, size * 0.9), size * 3.0)

        justify = (len(lines) >= 2 and max(rights[:-1]) - min(rights[:-1]) <= 2.0
                   and min(rights[:-1]) - x_cont > 20)
        sure = len(lines) >= 3
        paras.append({
            "text": text, "runs": runs, "bbox": (x0, y0, x1, y1), "size": size, "color": color,
            "font": font, "pitch": pitch, "n_lines": len(lines), "origin_y": origins[0],
            "x_first": x_first, "x_cont": x_cont, "body_x": min(x_first, x_cont),
            "line_right": line_right_max, "align": "justify" if justify else "left",
            "label": ({"text": label["text"], "x": label["bbox"][0], "style": _span_style(label),
                       "span": label} if label else None), "_sure": sure,
            "shift_x0": 0.0, "shift_x1": page_w,
        })

    # segunda pasada: margen derecho y franja de desplazamiento según lo que hay al lado
    content_left = min(p["bbox"][0] for p in paras)
    content_right = max(p["bbox"][2] for p in paras)
    column_right = max((p["line_right"] for p in paras if p["align"] == "justify" and p["_sure"]),
                       default=content_right)
    for p in paras:
        if p["align"] == "justify" and not p["_sure"] and p["line_right"] < column_right - 3:
            p["align"] = "left"
        x0, y0, x1, y1 = p["bbox"]
        right = max(margin_right, content_right)
        for o in paras:
            if o is p or not (o["bbox"][1] < y1 and o["bbox"][3] > y0):
                continue                          # no comparte franja vertical
            if o["bbox"][0] >= x1 - 1:
                right = min(right, o["bbox"][0] - 6)
                p["shift_x1"] = min(p["shift_x1"], o["bbox"][0] - 1)
            elif o["bbox"][2] <= x0 + 1:
                p["shift_x0"] = max(p["shift_x0"], o["bbox"][2] + 1)
        if p["align"] == "justify":
            right = p["line_right"]               # el texto justificado ya fija el borde de la columna
        right = max(right, x1)
        centered = (not p["label"] and p["n_lines"] >= 1 and abs((x0 + x1) / 2 - page_w / 2) < 4
                    and x0 > content_left + 8 and p["align"] != "justify")
        if centered:
            p["align"] = "center"
            wrap = 2 * min((x0 + x1) / 2 - content_left, max(margin_right, content_right) - (x0 + x1) / 2)
            p["wrap_first"] = p["wrap_cont"] = p["wrap_w"] = max(wrap, x1 - x0)
        else:
            p["wrap_right"] = right
            p["wrap_first"] = right - p["x_first"]
            p["wrap_cont"] = right - p["x_cont"]
            p["wrap_w"] = right - p["body_x"]
    return paras
