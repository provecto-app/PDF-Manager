# PDF Manager by Provecto

Aplicación de escritorio para trabajar con PDF sin subir nada a internet: unir, dividir,
organizar, editar, comparar, comprimir, proteger, marca de agua, numerar páginas, OCR,
conversión desde/hacia PDF, verificación de firmas y más. Interfaz en español, inglés y portugués,
con modo claro y oscuro.

Más información: <https://provecto.app>

## Ejecutar desde el código

Requiere Python 3.12 o superior.

```bash
pip install -r requirements.txt
python PDF.py
```

## Crear el ejecutable de Windows

```bash
pip install pyinstaller
pyinstaller PDF.spec --noconfirm
```

El resultado queda en `dist/PDFManager/`. Para comprobar que el ejecutable trae todo lo que necesita (OCR, PDF a
Word, verificación de firmas…): `dist/PDFManager/PDFManager --selftest informe.txt`.

Para el instalador de Windows (Inno Setup), ver [`installer.iss`](installer.iss). Para publicar en la
**Microsoft Store** (paquete MSIX), ver [`msix/README.md`](msix/README.md).

## Linux y macOS

El mismo `PDF.spec` sirve para Linux y macOS, pero cada versión se crea en su propio sistema. Lo hace GitHub
Actions ([`.github/workflows/build.yml`](.github/workflows/build.yml)), gratis en un repositorio público:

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

**Linux:** dar permiso de ejecución al AppImage (`chmod +x PDFManager-*.AppImage`) y abrirlo.

**macOS** (14 o posterior): la app no está firmada por Apple (eso requiere una cuenta de pago), así que la primera vez macOS no la
deja abrir. Se arrastra a *Aplicaciones*, se intenta abrir una vez y, en *Ajustes del Sistema → Privacidad y
seguridad*, se pulsa **«Abrir igualmente»**. Después ya se abre normalmente.

En los tres sistemas la configuración, las firmas y los idiomas de OCR descargados se guardan en la carpeta del
usuario: `%APPDATA%\PDFManager` (Windows), `~/Library/Application Support/PDFManager` (macOS) y
`~/.config/PDFManager` (Linux).

## Conexiones a internet

Tus PDF no salen nunca del ordenador. La aplicación solo se conecta a internet para lo que pidas tú, y siempre
a través de un único módulo, [`net.py`](net.py), que solo usa HTTPS con el certificado comprobado, revisa cada
redirección, limita el tamaño de lo que descarga y solo deja ir a estos servidores:

| Para qué | Servidores |
|---|---|
| Avisar de una versión nueva (como mucho una vez al día) | `api.github.com` |
| Idiomas del OCR | `raw.githubusercontent.com` (repositorios oficiales de Tesseract) |
| Fuentes que faltan al editar un PDF | `fonts.google.com`, `fonts.gstatic.com` |
| Instalador de LibreOffice | `download.documentfoundation.org` y sus espejos. Antes de abrirlo se comprueba que lo firma The Document Foundation |
| Un enlace a un PDF que pegues | El de ese enlace (solo `https`, hasta 200 MB, y tiene que ser un PDF) |

No se envía ningún dato personal: solo `PDFManager/<versión>` como identificación. Con el **modo sin conexión**
(el globo de la barra lateral) la aplicación no se conecta a nada.

## Licencia

Copyright (C) 2026 Provecto.

Este programa es software libre: puedes redistribuirlo y/o modificarlo bajo los términos de la
**GNU Affero General Public License v3.0** (ver [LICENSE](LICENSE)). Se distribuye sin ninguna
garantía. El código fuente de la versión distribuida está disponible en este repositorio:
<https://github.com/provecto-app/PDF-Manager>.

Los componentes de terceros y sus licencias están en [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
