# Construye dist\evaluar-schema-faq.exe (un solo archivo con ventana, no necesita Python para usarlo).
# Uso: powershell -ExecutionPolicy Bypass -File construir-exe.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
.venv\Scripts\python -m pip install -q pyinstaller -r requirements.txt
# El vocabulario de schema.org se mete dentro del .exe para que funcione sin descargarlo.
# Si el .exe anterior está abierto, Windows no deja sustituirlo.
if (Get-Process evaluar-schema-faq -ErrorAction SilentlyContinue) {
    Write-Host "El programa evaluar-schema-faq está abierto. Ciérralo y vuelve a ejecutar este script." -ForegroundColor Red
    exit 1
}
if (-not (Test-Path cache\schemaorg-current-https.jsonld)) {
    .venv\Scripts\python -c "from schemafaq.vocabulario import Vocabulario; Vocabulario()"
}
.venv\Scripts\python -m PyInstaller --noconfirm --onefile --windowed --name evaluar-schema-faq `
    --distpath dist --workpath build --specpath build `
    --icon "../recursos/icono.ico" --add-data "../recursos/icono.ico;recursos" --add-data "../reglas.yaml;." --add-data "../cache/schemaorg-current-https.jsonld;cache" `
    --collect-all extruct --collect-all rdflib --collect-all pyRdfa --collect-all mf2py `
    --collect-all html_text --collect-all w3lib --collect-submodules schemafaq `
    --collect-submodules keyring --copy-metadata keyring --collect-submodules anthropic `
    evaluar.py
if ($LASTEXITCODE -ne 0) {
    Write-Host "No se ha podido construir el .exe (mira el error de arriba). Si dice 'Acceso denegado', cierra el programa o el antivirus lo tiene bloqueado." -ForegroundColor Red
    exit 1
}
Write-Host "Listo: dist\evaluar-schema-faq.exe"
