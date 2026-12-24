# -*- coding: utf-8 -*-
"""El número de versión está en dos sitios: tienen que coincidir, y cada versión lleva sus notas."""
import re
from pathlib import Path

import appinfo

ROOT = Path(__file__).resolve().parents[1]


def test_installer_has_the_same_version():
    text = (ROOT / "installer.iss").read_text(encoding="utf-8")
    assert re.search(r'#define AppVersion "([^"]+)"', text).group(1) == appinfo.APP_VERSION


def test_release_notes_exist():
    assert (ROOT / "packaging" / "notas" / f"{appinfo.APP_VERSION}.md").is_file()
