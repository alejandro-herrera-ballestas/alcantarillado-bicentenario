param(
    [string]$Python = ".venv/Scripts/python.exe",
    [string]$Output = "dist-windows",
    [string]$ViewerBuild = "visualizacion_3d/unity/Build"
)

$ErrorActionPreference = "Stop"
Push-Location (Join-Path $PSScriptRoot "..")
try {
    $pythonExe = (Resolve-Path -LiteralPath $Python).Path
    $data = (Resolve-Path -LiteralPath "data").Path
    $outputPath = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Output)
    $viewer = (Resolve-Path -LiteralPath $ViewerBuild).Path
    if (!(Test-Path -LiteralPath (Join-Path $viewer "Bicentenario.exe") -PathType Leaf)) {
        throw "Primero compila el visor desde Bicentenario → Compilar visor Windows en Unity."
    }

    & $pythonExe -m PyInstaller --noconfirm --onedir --windowed --noupx `
        --name CiudadBicentenario --paths src --paths . --add-data "${data}:data" `
        --collect-data qtawesome --collect-data reportlab `
        --distpath $outputPath --workpath (Join-Path $outputPath "work") `
        --specpath (Join-Path $outputPath "work") main.py
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller no pudo generar el ejecutable." }

    $distribution = Join-Path $outputPath "CiudadBicentenario"
    $viewerDestination = Join-Path $distribution "visor3d"
    New-Item -ItemType Directory -Path $viewerDestination -Force | Out-Null
    Get-ChildItem -LiteralPath $viewer -Force | ForEach-Object {
        Copy-Item -LiteralPath $_.FullName -Destination $viewerDestination -Recurse -Force
    }
    Get-Item -LiteralPath (Join-Path $distribution "CiudadBicentenario.exe")
} finally {
    Pop-Location
}
