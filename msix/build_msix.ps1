# Empaqueta PDF Manager como MSIX para la Microsoft Store.
#
#   .\msix\build_msix.ps1              -> dist\PDFManager-<versión>-x64.msix, SIN firmar: es el que se sube a la
#                                         Store (Microsoft lo firma al publicarlo).
#   .\msix\build_msix.ps1 -TestSign    -> el mismo paquete firmado con un certificado de pruebas autofirmado, para
#                                         instalarlo en tu PC antes de enviarlo. NO lo subas a la Store.
#   .\msix\build_msix.ps1 -Build       -> antes, vuelve a crear dist\PDFManager con PyInstaller.
#
# Necesita: Windows 10/11, el Windows SDK (MakeAppx, MakePri y SignTool) y, con -Build, PyInstaller.
# Los datos de identidad (msix\store_identity.json) los da Partner Center: ver msix\README.md.

param(
    [switch]$Build,
    [switch]$TestSign,
    [string]$Identity = (Join-Path $PSScriptRoot "store_identity.json")
)
$ErrorActionPreference = "Stop"
$Root = Split-Path $PSScriptRoot -Parent

function Find-SdkTool([string]$name) {
    $kits = Join-Path ${env:ProgramFiles(x86)} "Windows Kits\10\bin"
    $tool = Get-ChildItem -Path $kits -Directory -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -match '^\d+\.\d+\.\d+\.\d+$' -and (Test-Path (Join-Path $_.FullName "x64\$name")) } |
        Sort-Object { [version]$_.Name } -Descending | Select-Object -First 1
    if (-not $tool) {
        throw "No encuentro $name. Instala el Windows SDK: https://developer.microsoft.com/windows/downloads/windows-sdk/"
    }
    return (Join-Path $tool.FullName "x64\$name")
}

function Invoke-Tool([string]$exe, [string[]]$arguments) {
    & $exe @arguments
    if ($LASTEXITCODE -ne 0) { throw "$(Split-Path $exe -Leaf) terminó con error ($LASTEXITCODE)." }
}

# ── Versión: la de appinfo.py, con un 0 al final (la Store exige que el cuarto número sea 0) ──
$m = Select-String -Path (Join-Path $Root "appinfo.py") -Pattern 'APP_VERSION\s*=\s*"(\d+)\.(\d+)\.(\d+)"'
if (-not $m) { throw "No encuentro APP_VERSION en appinfo.py" }
$g = $m.Matches[0].Groups
$Version = "$($g[1].Value).$($g[2].Value).$($g[3].Value).0"

# ── Identidad del paquete ──
$id = Get-Content $Identity -Raw -Encoding UTF8 | ConvertFrom-Json
$placeholder = ($id.IdentityName -match 'PEGA-AQUI') -or ($id.Publisher -match 'PEGA-AQUI') -or ($id.PublisherDisplayName -match 'PEGA-AQUI')
if ($placeholder) {
    if (-not $TestSign) {
        throw "Rellena msix\store_identity.json con los datos de Partner Center (ver msix\README.md). Para una prueba local sin ellos: -TestSign."
    }
    Write-Warning "store_identity.json sin rellenar: se usa una identidad de pruebas (este paquete no vale para la Store)."
    $id = [pscustomobject]@{ IdentityName = "Provecto.PDFManager.Pruebas"; Publisher = "CN=Provecto Pruebas"; PublisherDisplayName = "Provecto" }
}

$makeappx = Find-SdkTool "makeappx.exe"
$makepri = Find-SdkTool "makepri.exe"

# ── 1. La aplicación (PyInstaller) ──
$app = Join-Path $Root "dist\PDFManager"
if ($Build -or -not (Test-Path (Join-Path $app "PDFManager.exe"))) {
    Push-Location $Root
    try { Invoke-Tool "pyinstaller" @("PDF.spec", "--noconfirm") } finally { Pop-Location }
}

# ── 2. Carpeta del paquete: la app + imágenes + manifiesto ──
$work = Join-Path $Root "build\msix"
$stage = Join-Path $work "paquete"
if (Test-Path $work) { Remove-Item $work -Recurse -Force }
New-Item -ItemType Directory -Path $stage | Out-Null
Copy-Item (Join-Path $app "*") $stage -Recurse
Copy-Item (Join-Path $PSScriptRoot "Assets") (Join-Path $stage "Assets") -Recurse

# «[Content_Types].xml» es un nombre reservado dentro de un MSIX (MakeAppx falla con 0x8007007b).
# python-docx lo trae en templates\default-docx-template, que solo sirve para generar default.docx:
# en ejecución usa default.docx y los .xml sueltos, así que esa carpeta se quita del paquete.
Get-ChildItem $stage -Recurse -Force -Filter "default-docx-template" -Directory |
    Remove-Item -Recurse -Force
$reservado = Get-ChildItem $stage -Recurse -Force -File | Where-Object { $_.Name -eq "[Content_Types].xml" }
if ($reservado) { throw "Nombre reservado en MSIX: $($reservado.FullName -join ', ')" }

$esc = { param($s) [Security.SecurityElement]::Escape([string]$s) }
$manifest = Get-Content (Join-Path $PSScriptRoot "AppxManifest.template.xml") -Raw -Encoding UTF8
$manifest = $manifest.Replace("{{IDENTITY_NAME}}", (& $esc $id.IdentityName))
$manifest = $manifest.Replace("{{PUBLISHER}}", (& $esc $id.Publisher))
$manifest = $manifest.Replace("{{PUBLISHER_DISPLAY_NAME}}", (& $esc $id.PublisherDisplayName))
$manifest = $manifest.Replace("{{VERSION}}", $Version)
[IO.File]::WriteAllText((Join-Path $stage "AppxManifest.xml"), $manifest, (New-Object Text.UTF8Encoding $false))

# ── 3. Índice de recursos (para que Windows elija la imagen de cada escala y tamaño) ──
$priconfig = Join-Path $work "priconfig.xml"
Invoke-Tool $makepri @("createconfig", "/cf", $priconfig, "/dq", "es-ES", "/pv", "10.0.0", "/o")
Invoke-Tool $makepri @("new", "/pr", $stage, "/cf", $priconfig, "/of", (Join-Path $stage "resources.pri"), "/o")

# ── 4. Paquete ──
# La versión de pruebas lleva otro nombre para no pisar el paquete de la Store
$sufijo = if ($TestSign) { "-pruebas" } else { "" }
$out = Join-Path $Root "dist\PDFManager-$Version-x64$sufijo.msix"
Invoke-Tool $makeappx @("pack", "/d", $stage, "/p", $out, "/o")

# ── 5. (Opcional) Firma de pruebas para instalarlo en este PC ──
if ($TestSign) {
    $signtool = Find-SdkTool "signtool.exe"
    $cert = Get-ChildItem Cert:\CurrentUser\My |
        Where-Object { $_.Subject -eq $id.Publisher -and $_.HasPrivateKey } | Select-Object -First 1
    if (-not $cert) {
        # El «Subject» del certificado tiene que ser idéntico al Publisher del manifiesto
        $cert = New-SelfSignedCertificate -Type Custom -Subject $id.Publisher -KeyUsage DigitalSignature `
            -FriendlyName "PDF Manager (pruebas MSIX)" -CertStoreLocation "Cert:\CurrentUser\My" `
            -TextExtension @("2.5.29.37={text}1.3.6.1.5.5.7.3.3", "2.5.29.19={text}")
    }
    Invoke-Tool $signtool @("sign", "/fd", "SHA256", "/sha1", $cert.Thumbprint, $out)
    $cer = Join-Path $Root "dist\PDFManager-pruebas.cer"
    Export-Certificate -Cert $cert -FilePath $cer | Out-Null
    Write-Host ""
    Write-Host "Paquete de PRUEBAS firmado: $out" -ForegroundColor Yellow
    Write-Host "Para instalarlo, una sola vez, en PowerShell como administrador:"
    Write-Host "  Import-Certificate -FilePath `"$cer`" -CertStoreLocation Cert:\LocalMachine\TrustedPeople"
    Write-Host "Después, doble clic en el .msix. No subas este paquete a la Store."
} else {
    Write-Host ""
    Write-Host "Paquete para la Store (sin firmar; Microsoft lo firma al publicarlo): $out" -ForegroundColor Green
}
