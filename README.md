# PDF Manager by Provecto

Aplicación de escritorio para trabajar con PDF sin subir nada a internet: unir, dividir,
organizar, editar, comparar, comprimir, proteger, marca de agua, numerar páginas, OCR,
conversión desde/hacia PDF, verificación de firmas y más. Interfaz en español, inglés y portugués,
con modo claro y oscuro.

Más información: <https://provecto.app>

## Ejecutar desde el código

Requiere Python 3.12 o superior.

```bash
pip install PySide6 PyMuPDF pillow numpy opencv-python-headless rapidocr onnxruntime \
            pdf2docx python-docx openpyxl pyhanko fonttools pypdf requests
python PDF.py
```

## Crear el ejecutable de Windows

```bash
pip install pyinstaller
pyinstaller PDF.spec --noconfirm
```

El resultado queda en `dist/PDFManager/`.

Para el instalador de Windows (Inno Setup), ver [`installer.iss`](installer.iss). Para publicar en la
**Microsoft Store** (paquete MSIX), ver [`msix/README.md`](msix/README.md).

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
