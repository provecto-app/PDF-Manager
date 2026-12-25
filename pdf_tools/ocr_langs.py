# -*- coding: utf-8 -*-
"""Idiomas del OCR: incluidos, descargados y descarga."""
import os
import shutil
import sys
import tempfile
from pathlib import Path

import userdirs

from .common import ToolError

# Idiomas que vienen incluidos con el programa (carpeta «tessdata» junto al .exe); el resto se descarga a demanda.
DEFAULT_LANGS = ("spa", "por", "eng")
LANG_NAMES = {
    "spa": "Español", "por": "Portugués", "eng": "Inglés", "fra": "Francés", "deu": "Alemán", "ita": "Italiano",
    "cat": "Catalán", "glg": "Gallego", "eus": "Euskera", "nld": "Neerlandés", "dan": "Danés", "nor": "Noruego",
    "swe": "Sueco", "fin": "Finés", "pol": "Polaco", "ces": "Checo", "slk": "Eslovaco", "slv": "Esloveno",
    "hun": "Húngaro", "ron": "Rumano", "bul": "Búlgaro", "hrv": "Croata", "srp": "Serbio", "ell": "Griego",
    "tur": "Turco", "rus": "Ruso", "ukr": "Ucraniano", "heb": "Hebreo", "ara": "Árabe", "hin": "Hindi",
    "chi_sim": "Chino simplificado", "chi_tra": "Chino tradicional", "jpn": "Japonés", "kor": "Coreano",
    "tha": "Tailandés", "vie": "Vietnamita", "ind": "Indonesio", "lat": "Latín",
}
TESSDATA_FAST_URL = "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/main/{lang}.traineddata"


def user_tessdata_dir() -> Path:
    return userdirs.data_dir() / "tessdata"


def best_tessdata_dir() -> Path:
    """Datos de idioma de alta precisión (tessdata_best): más lentos, pero leen mejor el texto borroso."""
    return userdirs.data_dir() / "tessdata_best"


def best_available(lang: str) -> bool:
    return (best_tessdata_dir() / f"{lang}.traineddata").is_file()


def tessdata_dirs() -> list:
    """Carpetas donde buscar idiomas, por orden: junto al programa (instalador), carpeta del usuario, Tesseract
    instalado, TESSDATA_PREFIX."""
    dirs = []
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    dirs += [base / "tessdata", Path(sys.executable).parent / "tessdata", user_tessdata_dir()]
    for p in (r"C:\Program Files\Tesseract-OCR\tessdata", r"C:\Program Files (x86)\Tesseract-OCR\tessdata",
              "/opt/homebrew/share/tessdata", "/usr/local/share/tessdata", "/usr/share/tessdata",
              "/usr/share/tesseract-ocr/5/tessdata", "/usr/share/tesseract-ocr/4.00/tessdata",
              os.environ.get("TESSDATA_PREFIX") or ""):
        if p:
            dirs.append(Path(p))
    return [d for d in dirs if d.is_dir()]


def available_languages() -> dict:
    """{código: carpeta} de los idiomas con datos disponibles (osd no es un idioma)."""
    found = {}
    for d in tessdata_dirs():
        for f in d.glob("*.traineddata"):
            if f.stem != "osd":
                found.setdefault(f.stem, str(d))
    return found


def _ascii_tessdata(languages: list, avail: dict, precise: bool = False) -> str:
    """Tesseract en Windows no abre archivos cuyo camino tenga tildes, ñ u otros caracteres no ASCII (por ejemplo
    una carpeta de usuario con tilde). Se copian los idiomas pedidos a una carpeta de ruta sencilla y se usa esa.
    Con `precise`, cada idioma usa sus datos de alta precisión si están descargados (y si no, los normales)."""
    sub = "tessdata_hq" if precise else "tessdata"
    cands = [Path(tempfile.gettempdir()) / ("pdfm_" + sub)]
    if os.name == "nt":
        cands += [Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "PDFManager" / sub,
                  Path(r"C:\Users\Public\PDFManager") / sub]
    for d in cands:
        if not str(d).isascii():
            continue
        try:
            d.mkdir(parents=True, exist_ok=True)
            for lang in languages:
                src = Path(avail[lang]) / f"{lang}.traineddata"
                if precise and best_available(lang):
                    src = best_tessdata_dir() / f"{lang}.traineddata"
                dst = d / f"{lang}.traineddata"
                if not dst.exists() or dst.stat().st_size != src.stat().st_size:
                    shutil.copy2(src, dst)
            return str(d)
        except OSError:
            continue
    if all(str(Path(avail[l])).isascii() for l in languages) and len({avail[l] for l in languages}) == 1:
        return avail[languages[0]]
    raise ToolError("No encuentro una carpeta con ruta sencilla (sin tildes) donde preparar el idioma del OCR.")


TESSDATA_BEST_URL = "https://raw.githubusercontent.com/tesseract-ocr/tessdata_best/main/{lang}.traineddata"


def download_language(lang: str, timeout: int = 60, dest_dir: Path | None = None, best: bool = False) -> Path:
    """Descarga los datos de un idioma (tessdata_fast, o tessdata_best con `best`, de los autores de Tesseract) a la
    carpeta del usuario."""
    if lang not in LANG_NAMES:
        raise ToolError("Idioma no válido.")
    dest_dir = Path(dest_dir) if dest_dir else (best_tessdata_dir() if best else user_tessdata_dir())
    dest_dir.mkdir(parents=True, exist_ok=True)
    import net
    try:
        data = net.get_bytes((TESSDATA_BEST_URL if best else TESSDATA_FAST_URL).format(lang=lang), "github",
                             max_bytes=80 * 1024 * 1024, timeout=max(timeout, 180 if best else 0))
    except net.NetError as e:
        raise ToolError("No se pudo descargar el idioma: {e}", e=e) from e
    if len(data) < 50_000:
        raise ToolError("El archivo descargado no parece un idioma válido.")
    target = dest_dir / f"{lang}.traineddata"
    part = target.with_name(target.name + ".part")             # si se corta a medias, no queda un idioma roto
    part.write_bytes(data)
    part.replace(target)
    return target
