# -*- coding: utf-8 -*-
"""Las pruebas no tocan ni la configuración ni la carpeta Descargas de quien las ejecuta."""
import os
import sys
import tempfile
from pathlib import Path

import pytest

_HOME = tempfile.mkdtemp(prefix="pdfm_tests_")
os.environ["APPDATA"] = os.environ["XDG_CONFIG_HOME"] = _HOME
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@pytest.fixture(autouse=True)
def out(tmp_path, monkeypatch):
    """Carpeta de resultados de cada prueba."""
    import backend
    import pdf_tools
    folder = tmp_path / "Descargas"
    folder.mkdir()
    monkeypatch.setattr(backend, "DOWNLOADS", folder)
    monkeypatch.setattr(backend.common, "DOWNLOADS", folder)
    monkeypatch.setattr(pdf_tools.common, "DOWNLOADS", folder)
    return folder
