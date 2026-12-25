# Desarrollo de PDF Manager

## Ejecutar desde el código

Requiere Python 3.12 o superior.

```bash
pip install -r requirements.txt
python PDF.py
```

## Pruebas y tipos

```bash
pip install pytest mypy types-requests
python -m pytest -q tests
mypy .
```

`mypy.ini` es permisivo: indica, archivo por archivo, qué avisos quedan pendientes. Las capturas del README se rehacen
con `python tools/make_screenshots.py`.

## Crear el ejecutable de Windows

```bash
pip install pyinstaller
pyinstaller PDF.spec --noconfirm
```

El resultado queda en `dist/PDFManager/`. Para comprobar que el ejecutable trae todo lo que necesita (OCR, PDF a
Word, verificación de firmas…): `dist/PDFManager/PDFManager --selftest informe.txt`.

Para el instalador de Windows (Inno Setup), ver [`installer.iss`](../installer.iss). Para publicar en la
**Microsoft Store** (paquete MSIX), ver [`msix/README.md`](../msix/README.md).

## Linux y macOS

El mismo `PDF.spec` sirve para Linux y macOS, pero cada versión se crea en su propio sistema. Lo hace GitHub
Actions ([`.github/workflows/build.yml`](../.github/workflows/build.yml)), gratis en un repositorio público:

- **A mano:** pestaña *Actions* → *Instaladores* → *Run workflow*. Los archivos quedan en *Artifacts*.
- **Al publicar una versión:** `git tag v1.1.1 && git push origin v1.1.1` crea la *Release* con los archivos, incluido el instalador de Windows. Las notas salen de `packaging/notas/<versión>.md`. El número de versión se cambia en `appinfo.py` y en `installer.iss`.
- **Microsoft Store:** el mismo trabajo deja en *Artifacts* → `microsoft-store` el `.msix` sin firmar que se sube a Partner Center.

Enlaces que apuntan siempre a la última versión, bajo `https://github.com/provecto-app/PDF-Manager/releases/latest/download/`:
`PDFManager-Windows.exe`, `PDFManager-macOS-AppleSilicon.dmg`, `PDFManager-macOS-Intel.dmg` y `PDFManager-Linux.AppImage`.

Se generan:

| Sistema | Archivo |
|---|---|
| Linux x86_64 | `PDFManager-<versión>-x86_64.AppImage` (y un `.tar.gz` con la carpeta) |
| macOS Apple Silicon | `PDFManager-<versión>-macos-arm64.dmg` |
| macOS Intel | `PDFManager-<versión>-macos-x86_64.dmg` |

En los tres sistemas la configuración, las firmas y los idiomas de OCR descargados se guardan en la carpeta del
usuario: `%APPDATA%\PDFManager` (Windows), `~/Library/Application Support/PDFManager` (macOS) y
`~/.config/PDFManager` (Linux).
