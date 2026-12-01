$ErrorActionPreference = 'Stop'
$connectorDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Push-Location $connectorDir
try {
    python -m pip install --upgrade pyinstaller
    python -m PyInstaller --clean --noconfirm KairosConnector.spec
    $iscc = Get-Command ISCC.exe -ErrorAction SilentlyContinue
    if ($iscc) {
        & $iscc.Source 'KairosConnector.iss'
        if ($LASTEXITCODE -ne 0) { throw 'Inno Setup packaging failed.' }
    } else {
        Write-Host 'KairosConnector.exe is ready in dist/. Install Inno Setup to also build KairosConnectorSetup.exe.'
    }
} finally {
    Pop-Location
}
