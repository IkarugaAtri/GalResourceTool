param([string]$Python = 'python')
$ErrorActionPreference = 'Stop'
$venvPython = Join-Path $PSScriptRoot '.packaging-env\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $venvPython)) {
    & $Python -m venv (Join-Path $PSScriptRoot '.packaging-env')
    if ($LASTEXITCODE -ne 0) { throw 'Failed to create isolated build environment.' }
}
& $venvPython -m pip install -r (Join-Path $PSScriptRoot 'requirements-build.txt')
if ($LASTEXITCODE -ne 0) { throw 'Failed to install build requirements.' }
Push-Location $PSScriptRoot
try {
    & $venvPython -m unittest discover -v
    if ($LASTEXITCODE -ne 0) { throw 'Tests failed. Packaging aborted.' }
    & $venvPython -m PyInstaller --noconfirm --clean --onefile --windowed --name XP3ResourceTool --distpath (Join-Path $PSScriptRoot 'dist') --workpath (Join-Path $PSScriptRoot 'build') --specpath $PSScriptRoot (Join-Path $PSScriptRoot 'xp3_gui.py')
    if ($LASTEXITCODE -ne 0) { throw 'PyInstaller build failed.' }
    $exe = Join-Path $PSScriptRoot 'dist\XP3ResourceTool.exe'
    $hash = (Get-FileHash -Algorithm SHA256 -LiteralPath $exe).Hash.ToLowerInvariant()
    "$hash  XP3ResourceTool.exe" | Set-Content -Encoding ascii -LiteralPath (Join-Path $PSScriptRoot 'dist\XP3ResourceTool.exe.sha256')
    Write-Host "Build complete: $exe"
} finally {
    Pop-Location
}
