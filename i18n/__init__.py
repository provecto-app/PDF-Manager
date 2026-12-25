# -*- coding: utf-8 -*-
"""Traducción de los textos que ve el usuario (no del código). El español es el idioma
base: las claves de TR son el texto español tal cual aparece en la interfaz."""
import theme   # reutiliza la misma ruta de configuración que la paleta de colores

from . import en, pt

LANGS = ["es", "en", "pt"]
LANG_NAMES = {"es": "Español", "en": "English", "pt": "Português"}


def load_lang() -> str:
    lang = theme.read_config().get("lang")
    return lang if lang in LANGS else "es"


def save_lang(lang: str) -> None:
    if lang in LANGS:
        theme.update_config(lang=lang)


def next_lang(current: str) -> str:
    return LANGS[(LANGS.index(current) + 1) % len(LANGS)]


TR = {"en": en.TEXTS, "pt": pt.TEXTS}


LANG = load_lang()


def tr(key: str, **kwargs) -> str:
    template = TR.get(LANG, {}).get(key, key)
    return template.format(**kwargs) if kwargs else template
