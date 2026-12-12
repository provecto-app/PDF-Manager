# -*- coding: utf-8 -*-
"""Genera las imágenes del paquete MSIX (msix/Assets) a partir de provecto_logo.svg.

    python tools/make_msix_assets.py

Iconos de la barra de tareas y del menú Inicio (Square44x44Logo, con tamaños exactos «targetsize» para que no se
vean borrosos), mosaicos (Square150x150, Wide310x150, Small, Large) y el logo de la tienda (StoreLogo), cada uno en
las escalas 100–400 % de Windows. build_msix.ps1 los indexa con MakePri (resources.pri)."""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "msix" / "Assets"
SCALES = (100, 125, 150, 200, 400)

# nombre: (ancho, alto a escala 100 %, fracción del alto que ocupa el logo)
TILES = {
    "Square44x44Logo": (44, 44, 1.0),
    "StoreLogo": (50, 50, 1.0),
    "SmallTile": (71, 71, 0.70),
    "Square150x150Logo": (150, 150, 0.56),
    "Wide310x150Logo": (310, 150, 0.56),
    "LargeTile": (310, 310, 0.50),
}
TARGET_SIZES = (16, 20, 24, 30, 32, 36, 40, 48, 60, 64, 72, 80, 96, 256)   # iconos exactos de la barra de tareas


def render(renderer: QSvgRenderer, w: int, h: int, frac: float, path: Path) -> None:
    img = QImage(w, h, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    side = h * frac
    renderer.render(p, QRectF((w - side) / 2, (h - side) / 2, side, side))
    p.end()
    img.convertToFormat(QImage.Format_ARGB32).save(str(path), "PNG")


def main() -> None:
    app = QGuiApplication.instance() or QGuiApplication(sys.argv)  # noqa: F841
    renderer = QSvgRenderer(str(ROOT / "provecto_logo.svg"))
    if not renderer.isValid():
        raise SystemExit("No se puede leer provecto_logo.svg")
    OUT.mkdir(parents=True, exist_ok=True)
    for old in OUT.glob("*.png"):
        old.unlink()
    n = 0
    for name, (w, h, frac) in TILES.items():
        for sc in SCALES:
            render(renderer, round(w * sc / 100), round(h * sc / 100), frac, OUT / f"{name}.scale-{sc}.png")
            n += 1
    for t in TARGET_SIZES:
        for suffix in ("", "_altform-unplated", "_altform-lightunplated"):
            render(renderer, t, t, 1.0, OUT / f"Square44x44Logo.targetsize-{t}{suffix}.png")
            n += 1
    print(f"{n} imágenes en {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
