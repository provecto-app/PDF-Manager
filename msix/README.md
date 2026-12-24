# Publicar PDF Manager en la Microsoft Store

En la Store **no hace falta comprar un certificado**: se sube el paquete MSIX sin firmar y Microsoft lo firma al
publicarlo. Así, quien instala desde la Store no ve el aviso de SmartScreen («Windows protegió su PC»), y las
actualizaciones le llegan solas.

```
Partner Center (1–2)  →  store_identity.json (3)  →  build_msix.ps1 -TestSign  →  probar en tu PC (4)
                                                  →  build_msix.ps1           →  subir el .msix (5)
```

## 1. Cuenta de desarrollador

Entra en <https://partner.microsoft.com/dashboard> con tu cuenta Microsoft y date de alta en el programa de
desarrolladores de Windows/Store. Puedes hacerlo como **particular** o como **empresa**. Microsoft verifica la
identidad, y con una empresa puede tardar unos días. El precio y las condiciones los da Partner Center en el
momento del alta.

## 2. Reservar el nombre

*Apps y juegos → Nueva aplicación.* Reserva el nombre con el que saldrá en la tienda. Si «PDF Manager» ya está
cogido, prueba con «PDF Manager by Provecto». El nombre queda reservado durante unos meses mientras preparas el envío.

El nombre reservado es **«PDF Manager | Provecto»**. El `DisplayName` de
[`AppxManifest.template.xml`](AppxManifest.template.xml) tiene que coincidir exactamente con él: si cambias el
nombre en Partner Center, cámbialo también ahí. En los mosaicos del menú Inicio sale el nombre corto, «PDF Manager».

## 3. Identidad del producto

*Tu app → Administración del producto → Identidad del producto.* Copia estos tres valores en
[`store_identity.json`](store_identity.json):

| En Partner Center | En `store_identity.json` |
|---|---|
| `Package/Identity/Name` | `IdentityName` |
| `Package/Identity/Publisher` (empieza por `CN=`) | `Publisher` |
| `Package/Properties/PublisherDisplayName` | `PublisherDisplayName` |

No son secretos: van dentro del paquete y cualquiera puede verlos.

## 4. Crear el paquete y probarlo en tu PC

Necesitas Windows 10 u 11 con:

- **Windows SDK** (incluye MakeAppx, MakePri y SignTool): <https://developer.microsoft.com/windows/downloads/windows-sdk/>
- Python con las dependencias del [README principal](../README.md) y `pyinstaller`.

En PowerShell, desde la carpeta del proyecto:

```powershell
.\msix\build_msix.ps1 -Build -TestSign
```

Esto crea `dist\PDFManager-<versión>-x64.msix` firmado con un **certificado de pruebas** autofirmado. Sigue las dos
líneas que imprime al terminar: importar el certificado (una sola vez, como administrador) y doble clic en el
`.msix`. Si PowerShell no deja ejecutar scripts, ejecútalo así:
`powershell -ExecutionPolicy Bypass -File .\msix\build_msix.ps1 -Build -TestSign`.

Comprueba con calma:

- Que abre, que el icono sale bien en el menú Inicio y en la barra de tareas, y que la «P» de Provecto se ve.
- Unir, dividir, OCR (y descargar un idioma), el editor, convertir a PDF y desde PDF.
- Cambiar de idioma y de modo claro/oscuro (la app se reinicia).
- Abrir un PDF con fuentes que faltan.

Opcional: el **Windows App Certification Kit** (viene con el SDK) hace las mismas pruebas automáticas que la Store.

## 5. Enviar a la Store

```powershell
.\msix\build_msix.ps1
```

Crea el paquete **sin firmar**, que es el que se sube. En Partner Center, *Envíos → Nuevo envío*:

- **Paquetes**: sube `dist\PDFManager-<versión>-x64.msix`.
- **Precios y disponibilidad**: gratis, mercados y visibilidad.
- **Propiedades**: categoría (Productividad) y, si lo pide, la URL de la política de privacidad.
- **Clasificación por edades**: un cuestionario corto.
- **Descripción de la tienda** (en español, inglés y portugués si quieres): descripción, capturas de pantalla
  (al menos una; 1920×1080 o 1366×768) y palabras clave.
- **Capacidad restringida `runFullTrust`**: Partner Center pide justificarla. Explica que PDF Manager es una app de
  escritorio clásica (Python + Qt) que trabaja con los archivos del usuario en su equipo.

La revisión suele tardar entre unas horas y unos días.

### Cada versión nueva

1. Sube `APP_VERSION` en `appinfo.py` (y en `installer.iss`). La Store exige que cada versión sea mayor que la anterior.
2. `.\msix\build_msix.ps1 -Build`, o descarga el `.msix` que crea GitHub Actions (*Artifacts* → `microsoft-store`), sin instalar nada en tu PC.
3. Nuevo envío en Partner Center con el `.msix` nuevo.

## Qué cambia en la versión de la Store

Windows ejecuta las apps de la Store en un entorno aislado. La app lo detecta (`appinfo.is_store_package()`) y:

| | Versión de GitHub (instalador) | Versión de la Store |
|---|---|---|
| Actualizaciones | Aviso en la app → descarga manual | Automáticas, por la Store (sin aviso en la app) |
| Fuentes que faltan | En la app o «también en Windows» | Solo en la app (Windows aísla el registro: las demás apps no las verían) |
| LibreOffice | La app descarga el instalador, comprueba la firma y lo abre | Se abre la página oficial en el navegador (la Store no permite que una app descargue y ejecute instaladores) |
| Ajustes, firmas, workflows | `%APPDATA%\PDFManager` | La carpeta privada del paquete. No se comparten con la versión de GitHub y se borran al desinstalar |

## Las imágenes del paquete

`Assets/` se genera desde `provecto_logo.svg`. Si cambia el logo:

```bash
python tools/make_msix_assets.py
python tools/make_icon.py      # y el .ico del instalador
```
