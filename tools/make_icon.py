# -*- coding: utf-8 -*-
"""Genera provecto_icon.ico a partir de provecto_logo.svg (16, 24, 32, 48, 64, 128 y 256 px).

    python tools/make_icon.py

Cada tamaño se dibuja a 4× y se reduce con suavizado, y se guarda como PNG dentro del .ico (el formato que usan
Windows Vista y posteriores). Ojo: el SVG no puede llevar <svg> anidados, porque Qt (SVG Tiny) se los salta."""
import os
import struct
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

ROOT = Path(__file__).resolve().parents[1]
SIZES = (16, 24, 32, 48, 64, 128, 256)


def render_png(renderer: QSvgRenderer, size: int) -> bytes:
    big = QImage(size * 4, size * 4, QImage.Format_ARGB32_Premultiplied)
    big.fill(Qt.transparent)
    p = QPainter(big)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    renderer.render(p)
    p.end()
    img = big.scaled(size, size, Qt.IgnoreAspectRatio, Qt.SmoothTransformation).convertToFormat(QImage.Format_ARGB32)
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    return bytes(data)


def build_ico(pngs: list[tuple[int, bytes]]) -> bytes:
    header = struct.pack("<HHH", 0, 1, len(pngs))
    entries, blobs = b"", b""
    offset = 6 + 16 * len(pngs)
    for size, png in pngs:
        dim = 0 if size >= 256 else size                  # 0 significa 256 en el formato .ico
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(png), offset)
        blobs += png
        offset += len(png)
    return header + entries + blobs


def main(svg: Path = ROOT / "provecto_logo.svg", out: Path = ROOT / "provecto_icon.ico") -> None:
    app = QGuiApplication.instance() or QGuiApplication(sys.argv)  # noqa: F841 (Qt necesita la aplicación)
    renderer = QSvgRenderer(str(svg))
    if not renderer.isValid():
        raise SystemExit(f"No se puede leer {svg}")
    out.write_bytes(build_ico([(s, render_png(renderer, s)) for s in SIZES]))
    print(f"{out.name}: {', '.join(map(str, SIZES))} px")


if __name__ == "__main__":
    main()
