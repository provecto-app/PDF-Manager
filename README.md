# PDF Manager

**Todo lo que necesitas hacer con un PDF, en tu ordenador y sin subirlo a internet.** Gratis y de código abierto,
en español, inglés y portugués.

### ⬇️ [Descargar en Microsoft Store](https://apps.microsoft.com/detail/9PJ523QDN0TP) (Windows 10 y 11)

Sin la Store: [Windows](https://github.com/provecto-app/PDF-Manager/releases/latest/download/PDFManager-Windows.exe) ·
[Mac con Apple Silicon](https://github.com/provecto-app/PDF-Manager/releases/latest/download/PDFManager-macOS-AppleSilicon.dmg) ·
[Mac con Intel](https://github.com/provecto-app/PDF-Manager/releases/latest/download/PDFManager-macOS-Intel.dmg) ·
[Linux](https://github.com/provecto-app/PDF-Manager/releases/latest/download/PDFManager-Linux.AppImage)
([cómo abrirlo en Mac y Linux](#mac-y-linux))

> **Censurar:** la versión 1.1.1 corrige un fallo importante en documentos escaneados. Ya está en la Microsoft Store.
> En las descargas directas hay que comprobar que la versión sea la 1.1.1 o posterior
> ([versiones publicadas](https://github.com/provecto-app/PDF-Manager/releases)).

![Pantalla de inicio con tres documentos cargados y el menú de herramientas](docs/img/inicio.png)

## Qué hace

- **Unir, dividir y organizar:** junta archivos, sepáralos, y ordena, gira o elimina páginas arrastrándolas.
- **Editar:** haz clic sobre un texto y cámbialo en la propia página. También firmas, sellos, notas, imágenes y formularios.
- **Censurar:** elimina el texto y la imagen de debajo de la barra negra, no solo los tapa.
- **Reconocer texto (OCR):** convierte escaneos y fotos en PDF en los que se puede buscar y copiar.
- **Convertir:** de imágenes, texto, HTML y Office a PDF, y de PDF a Word, imágenes, texto o HTML. Para Office hace falta LibreOffice.
- **Comparar:** muestra qué ha cambiado entre dos versiones de un documento.
- **Proteger y comprobar:** contraseñas, permisos, metadatos y verificación de firmas digitales.
- **Dar formato:** comprimir, marca de agua, numeración, márgenes, varias páginas por hoja y modo oscuro.
- **Flujos de trabajo:** guarda una serie de pasos y repítela con un clic.

| Editar sobre la página | Comparar dos versiones |
|---|---|
| ![Editor visual con una factura inventada](docs/img/editar.png) | ![Comparación de dos facturas inventadas con las diferencias marcadas](docs/img/comparar.png) |

![Marca de agua con vista previa](docs/img/herramientas.png)

*Los documentos de las capturas son inventados.*

## In English

PDF Manager is a free, open-source desktop app to merge, split, edit, redact, OCR, compare, convert and protect PDF
files. Everything runs on your computer: your documents are never uploaded. The interface is available in English,
Spanish and Portuguese. [Get it from the Microsoft Store](https://apps.microsoft.com/detail/9PJ523QDN0TP) or download it from the
[releases page](https://github.com/provecto-app/PDF-Manager/releases/latest).

## Mac y Linux

**Linux:** dar permiso de ejecución al AppImage (`chmod +x PDFManager-*.AppImage`) y abrirlo.

**macOS** (14 o posterior): la app no está firmada por Apple (eso requiere una cuenta de pago), así que la primera vez macOS no la
deja abrir. Se arrastra a *Aplicaciones*, se intenta abrir una vez y, en *Ajustes del Sistema → Privacidad y
seguridad*, se pulsa **«Abrir igualmente»**. Después ya se abre normalmente.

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

## Desarrollo

[![Pruebas](https://github.com/provecto-app/PDF-Manager/actions/workflows/ci.yml/badge.svg)](https://github.com/provecto-app/PDF-Manager/actions/workflows/ci.yml)

Python 3.12 o superior y PySide6. En cada cambio se pasan las pruebas en Windows y Linux y la revisión de tipos con `mypy`.

```bash
pip install -r requirements.txt
python PDF.py
```

| Carpeta | Contenido |
|---|---|
| `backend/` | Editor, censura, organización de páginas, tamaños y metadatos |
| `pdf_tools/` | Herramientas de archivo completo: OCR, conversión, seguridad, marca de agua, comparación |
| `ui/` y `pdf_qt.py` | Interfaz |
| `i18n/` | Textos en inglés y portugués |
| `tests/` | Pruebas |

Cómo crear los instaladores y publicar una versión: [docs/DESARROLLO.md](docs/DESARROLLO.md).

## Licencia

Copyright (C) 2026 [Provecto](https://provecto.app).

Este programa es software libre: puedes redistribuirlo y/o modificarlo bajo los términos de la
**GNU Affero General Public License v3.0** (ver [LICENSE](LICENSE)). Se distribuye sin ninguna
garantía. El código fuente de la versión distribuida está disponible en este repositorio:
<https://github.com/provecto-app/PDF-Manager>.

Los componentes de terceros y sus licencias están en [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
