# -*- mode: python ; coding: utf-8 -*-
# PDF Manager by Provecto
# Ejecutar con:  pyinstaller PDF.spec --noconfirm
# Sirve para Windows, macOS y Linux, pero cada uno se crea en su propio sistema (PyInstaller no hace compilación
# cruzada): Windows -> dist/PDFManager/PDFManager.exe; Linux -> dist/PDFManager/PDFManager;
# macOS -> además dist/PDF Manager.app. Para Linux y macOS lo hace GitHub Actions: .github/workflows/build.yml.

import re
import sys
from pathlib import Path
from PyInstaller.utils.hooks import collect_all

APP_VERSION = re.search(r'APP_VERSION\s*=\s*"([^"]+)"', Path("appinfo.py").read_text(encoding="utf-8")).group(1)

datas = [
    ("tessdata", "tessdata"),                 # idiomas de OCR (pdf_tools.tessdata_dirs busca en _MEIPASS/tessdata)
    ("provecto_icon.ico", "."),
    ("provecto_logo.svg", "."),
    ("click_icons.svg", "."),
    ("LICENSE", "."),                         # AGPL-3.0: se distribuye junto al programa
    ("THIRD_PARTY_NOTICES.md", "."),
]
binaries = []
hiddenimports = [
    "i18n", "appinfo", "theme", "backend", "pdf_tools", "layout_tools", "numfix", "photo_fix",
    "workflows", "draft", "click_icons", "stamp_tool", "signature_pad", "form_tools",
    "fontmanager", "winfonts", "userdirs", "annot_tools", "icons", "flow_layout", "net", "updates",
    "ui.home", "ui.tools", "ui.edit_page", "ui.editor_view", "ui.editor_parts", "ui.ocr",
    "ui.organize", "ui.split", "ui.metadata", "ui.size_nup", "ui.compare", "ui.feedback", "ui.pick",
    "ui.ajuste", "ui.workflows_ui", "ui.widgets", "ui.common", "ui.tour",
]

# Paquetes con datos/modelos/imports dinámicos: se recogen enteros (si falta alguno, se avisa y se sigue).
for pkg in ("rapidocr", "onnxruntime", "pdf2docx", "pyhanko", "pyhanko_certvalidator",
            "fitz", "pymupdf", "docx", "openpyxl", "fontTools", "certifi"):
    try:
        d, b, h = collect_all(pkg)
        datas += d
        binaries += b
        hiddenimports += h
    except Exception as e:
        print(f"[spec] aviso: no se pudo recoger {pkg}: {e}")

a = Analysis(
    ["PDF.py"],
    pathex=["."],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter", "matplotlib", "pandas", "scipy", "IPython", "pytest", "flet",
        "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
        "PySide6.QtPdf", "PySide6.QtPdfWidgets", "PySide6.QtQml", "PySide6.QtQuick",
        "PySide6.QtQuickWidgets", "PySide6.Qt3DCore", "PySide6.QtMultimedia",
        "PySide6.QtMultimediaWidgets", "PySide6.QtCharts", "PySide6.QtDataVisualization",
        "PySide6.QtBluetooth", "PySide6.QtSensors", "PySide6.QtNetworkAuth",
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="PDFManager",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,                # UPX rompe DLLs de Qt y dispara antivirus
    console=False,            # sin ventana de terminal
    disable_windowed_traceback=False,
    icon="provecto_icon.ico",   # en macOS PyInstaller lo convierte a .icns (con Pillow); en Linux no se usa
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="PDFManager",        # carpeta dist/PDFManager/
)

if sys.platform == "darwin":
    # Aplicación de macOS: dist/PDF Manager.app (sin firma de Apple: PyInstaller le pone una firma «ad hoc»)
    app = BUNDLE(
        coll,
        name="PDF Manager.app",
        icon="provecto_icon.ico",
        bundle_identifier="app.provecto.pdfmanager",
        version=APP_VERSION,
        info_plist={
            "CFBundleDisplayName": "PDF Manager",
            "CFBundleShortVersionString": APP_VERSION,
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "14.0",   # lo que exigen Qt y OpenCV
            "CFBundleDocumentTypes": [{
                "CFBundleTypeName": "PDF",
                "CFBundleTypeRole": "Editor",
                "LSHandlerRank": "Alternate",
                "LSItemContentTypes": ["com.adobe.pdf"],
            }],
        },
    )
