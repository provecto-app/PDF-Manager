# -*- coding: utf-8 -*-
"""Preparar la imagen para el OCR: enderezar, limpiar y buscar líneas."""
import fitz


def _pil_from_pix(pix):
    from PIL import Image
    if pix.colorspace is None or pix.colorspace.n != 3 or pix.alpha:
        pix = fitz.Pixmap(fitz.csRGB, pix)
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def _otsu(a):
    import numpy as np
    hist, _ = np.histogram(a, bins=256, range=(0, 256))
    tot, s = a.size, float(np.dot(np.arange(256), hist))
    sum_b = w_b = 0.0
    best, thr = 0.0, 128
    for k in range(256):
        w_b += hist[k]
        if w_b == 0:
            continue
        w_f = tot - w_b
        if w_f == 0:
            break
        sum_b += k * hist[k]
        v = w_b * w_f * (sum_b / w_b - (s - sum_b) / w_f) ** 2
        if v > best:
            best, thr = v, k
    return thr


def _noise_level(gray) -> tuple:
    """(ruido de fondo, fracción de píxeles sueltos): 0 en imágenes limpias, ~20 en escaneos ruidosos."""
    import numpy as np
    from PIL import ImageFilter
    a = np.asarray(gray, dtype=np.float32)
    med = np.asarray(gray.filter(ImageFilter.MedianFilter(3)), dtype=np.float32)
    gy, gx = np.gradient(np.asarray(gray.filter(ImageFilter.GaussianBlur(1.2)), dtype=np.float32))
    flat = np.hypot(gx, gy) < 2.0
    r = (a - med)[flat] if flat.sum() > 1000 else (a - med).ravel()
    noise = float(1.4826 * np.median(np.abs(r - np.median(r))))
    speck = float((np.abs(a - med) > 90).mean())
    return noise, speck


def _deskew_angle(gray, rng: float = 20.0) -> float:
    """Inclinación del texto (grados a aplicar para enderezarlo), hasta ±20°. Prueba giros y se queda con el que deja
    las líneas de letras más nítidas (las bases de las letras se alinean y el perfil de filas se afila): primero a pasos
    de 1° y después afinando alrededor del mejor."""
    import numpy as np
    from PIL import Image
    sm = gray.resize((700, max(1, int(gray.height * 700 / max(gray.width, 1)))))
    a = np.asarray(sm)
    bw = Image.fromarray(((a < _otsu(a)) * 255).astype(np.uint8))

    def score(ang: float) -> float:
        prof = np.asarray(bw.rotate(float(ang), resample=Image.BILINEAR, fillcolor=0), dtype=np.float32).sum(axis=1)
        return float(np.sum(np.diff(prof) ** 2))
    coarse = {float(x): score(x) for x in np.arange(-rng, rng + 1e-6, 1.0)}
    best = max(coarse, key=coarse.get)
    fine = {float(x): score(x) for x in np.arange(best - 1.0, best + 1.0 + 1e-6, 0.2)}
    best = max(fine, key=fine.get)
    return best if abs(best) >= 0.2 else 0.0


def _deskew_scan(gray, rng: float = 12.0) -> tuple:
    """(grados para enderezar el texto, confianza). La confianza compara lo nítidas que quedan las líneas con el mejor
    giro frente a la media de todos los giros probados: cerca de 1 = no hay líneas de texto claras en esa zona."""
    import numpy as np
    from PIL import Image
    sm = gray.resize((700, max(1, int(gray.height * 700 / max(gray.width, 1)))))
    a = np.asarray(sm)
    if a.size == 0 or float(a.max()) - float(a.min()) < 40:
        return 0.0, 1.0
    bw = Image.fromarray(((a < _otsu(a)) * 255).astype(np.uint8))

    def score(ang: float) -> float:
        prof = np.asarray(bw.rotate(float(ang), resample=Image.BILINEAR, fillcolor=0), dtype=np.float32).sum(axis=1)
        return float(np.sum(np.diff(prof) ** 2))
    coarse = {float(x): score(x) for x in np.arange(-rng, rng + 1e-6, 1.0)}
    best = max(coarse, key=coarse.get)
    fine = {float(x): score(x) for x in np.arange(best - 1.0, best + 1.0 + 1e-6, 0.2)}
    best = max(fine, key=fine.get)
    mean = float(np.mean(list(coarse.values()))) or 1.0
    return best, max(fine.values()) / mean


def _runs_mask(dark, length: int, axis: int):
    """Máscara de los píxeles que forman parte de un tramo recto oscuro de al menos `length` píxeles."""
    import numpy as np
    m = dark if axis == 1 else dark.T
    h, w = m.shape
    if w <= length:
        return np.zeros_like(dark)
    cs = np.cumsum(np.pad(m.astype(np.int32), ((0, 0), (1, 0))), axis=1)
    starts = ((cs[:, length:] - cs[:, :-length]) == length).astype(np.int32)         # inicios de ventanas oscuras
    c2 = np.cumsum(np.pad(starts, ((0, 0), (1, 0))), axis=1)
    n_starts = c2.shape[1] - 1
    out = np.zeros((h, w), dtype=bool)
    idx = np.arange(w)
    hi = np.minimum(idx, n_starts - 1) + 1
    lo = np.maximum(idx - length + 1, 0)
    out = (c2[:, hi] - c2[:, lo]) > 0
    return out if axis == 1 else out.T


def _find_rules(gray):
    """Líneas de tabla: ([(y, x0, x1)], [(x, y0, y1)], máscara de píxeles de línea). Coordenadas en píxeles."""
    import numpy as np
    a = np.asarray(gray)
    dark = a < min(_otsu(a), 140)
    hgt, wid = dark.shape
    band = _text_band_height(gray)                                  # una raya es mucho más larga que una palabra
    mh = _runs_mask(dark, max(60, int(wid * 0.08), int(12 * band)), 1)
    mv = _runs_mask(dark, max(60, int(hgt * 0.05), int(12 * band)), 0)

    def bands(mask, along_rows: bool):
        prof = mask.sum(axis=1 if along_rows else 0)
        thr = (mask.shape[1] if along_rows else mask.shape[0]) * 0.08
        idx = np.nonzero(prof >= thr)[0]
        out, start = [], None
        for i, k in enumerate(idx):
            if start is None:
                start = prev = k
            elif k - prev > 2:
                out.append((start, prev))
                start = k
            prev = k
        if start is not None:
            out.append((start, prev))
        lines = []
        for s, e in out:
            if e - s > 8:                                        # demasiado grueso: es texto o un bloque, no una línea
                continue
            sel = mask[s:e + 1].any(axis=0) if along_rows else mask[:, s:e + 1].any(axis=1)
            pos = np.nonzero(sel)[0]
            if not len(pos):
                continue
            runs, a0, pv = [], pos[0], pos[0]
            for p in pos[1:]:
                if p - pv > 25:
                    runs.append((a0, pv))
                    a0 = p
                pv = p
            runs.append((a0, pv))
            for r0, r1 in runs:
                if r1 - r0 >= (mask.shape[1] if along_rows else mask.shape[0]) * 0.08:
                    # una raya de verdad está aislada: si por encima y por debajo hay tinta (letras), es una línea de texto
                    if along_rows:
                        side_a, side_b = dark[max(0, s - 3):s, int(r0):int(r1) + 1], dark[e + 1:e + 4, int(r0):int(r1) + 1]
                    else:
                        side_a, side_b = dark[int(r0):int(r1) + 1, max(0, s - 3):s], dark[int(r0):int(r1) + 1, e + 1:e + 4]
                    if (side_a.size and side_b.size and side_a.mean() > 0.35 and side_b.mean() > 0.35):
                        continue
                    lines.append(((s + e) / 2.0, float(r0), float(r1)))
        return lines
    h_lines = bands(mh, True)
    v_lines = bands(mv, False)
    if len(h_lines) > 60 or len(v_lines) > 60:                   # demasiadas «líneas»: se está leyendo texto o ruido
        return [], [], None
    clear = mh | mv
    if clear.sum() > 0.35 * max(int(dark.sum()), 1):             # lo detectado es gran parte de la tinta: no son líneas
        return [], [], None
    if clear.any():                                              # engrosa 1 píxel para borrar también el borde
        c = clear.copy()
        c[1:] |= clear[:-1]; c[:-1] |= clear[1:]
        c[:, 1:] |= clear[:, :-1]; c[:, :-1] |= clear[:, 1:]
        clear = c
    return h_lines, v_lines, clear


def _text_band_height(gray) -> float:
    """Alto típico (en píxeles) de una línea de texto: mediana de las franjas de filas con tinta. 0 si no se distingue."""
    import numpy as np
    a = np.asarray(gray)
    dark = a < _otsu(a)
    prof = dark.sum(axis=1).astype(np.float32)
    if prof.max() <= 0:
        return 0.0
    rows = prof > 0.12 * prof.max()
    runs, n = [], 0
    for r in rows:
        if r:
            n += 1
        elif n:
            runs.append(n)
            n = 0
    if n:
        runs.append(n)
    runs = [r for r in runs if r >= 3]                      # las rayas finas (subrayados, líneas de tabla) no cuentan
    return float(np.median(runs)) if runs else 0.0


def prepare_image(pix, enhance: bool = True, dpi: int = 200) -> dict:
    """Imagen lista para el OCR y lo necesario para volver a las coordenadas de la página:
    {"img", "w", "h" (tamaño tras enderezar), "angle", "factor", "h_lines", "v_lines", "noise", "mode"}."""
    import numpy as np
    from PIL import Image, ImageFilter, ImageOps
    im = _pil_from_pix(pix)
    gray = ImageOps.autocontrast(im.convert("L"), cutoff=1)
    band = _text_band_height(gray)
    pre = 1.0
    if 0 < band < 24:                                          # letra muy pequeña (foto de poca resolución): se agranda
        pre = min(4.0, 30.0 / band)                            # antes de limpiar, para que el filtrado no se coma los trazos
        gray = gray.resize((int(gray.width * pre), int(gray.height * pre)), Image.LANCZOS)
        gray = gray.filter(ImageFilter.GaussianBlur(pre * 0.35))   # suaviza los escalones de las letras agrandadas
    mode, factor, angle = "original", 1.0, 0.0
    noise = speck = 0.0
    if enhance:
        noise, speck = _noise_level(gray)
        if noise >= 27 or speck >= 0.04:
            gray = gray.filter(ImageFilter.MedianFilter(3)).filter(ImageFilter.GaussianBlur(1.0))
            mode, factor = "ruido alto", (2.0 if pre == 1.0 else 1.0)
        elif noise >= 3:
            gray = gray.filter(ImageFilter.MedianFilter(3))
            mode, factor = "ruido medio", (1.5 if pre == 1.0 else 1.0)
        else:
            mode, factor = "limpia", (300.0 / dpi if (dpi < 200 and pre == 1.0) else 1.0)
        angle = _deskew_angle(gray)
        if angle:
            gray = gray.rotate(angle, resample=Image.BICUBIC, fillcolor=255)
    w, h = gray.size
    h_lines, v_lines, clear = _find_rules(gray) if (enhance and mode != "ruido alto") else ([], [], None)
    if clear is not None and clear.any():
        arr = np.asarray(gray).copy()
        arr[clear] = 255
        gray = Image.fromarray(arr)
    if factor != 1.0:
        gray = gray.resize((int(w * factor), int(h * factor)), Image.LANCZOS)
    return {"img": gray.convert("RGB"), "w": w, "h": h, "angle": angle, "factor": factor,
            "h_lines": h_lines, "v_lines": v_lines, "noise": noise, "mode": mode}
