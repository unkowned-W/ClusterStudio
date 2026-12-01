param(
    [string]$CsdApiHome
)

# Usage: .\activate_csd.ps1 -CsdApiHome 'D:\path\to\csd-python-api'
# Or set $env:CSD_API_HOME before running the script.
if (-not $CsdApiHome) { $CsdApiHome = $env:CSD_API_HOME }
if (-not $CsdApiHome) {
    $CsdApiHome = Read-Host 'csd-python-api installation directory (the folder containing miniconda)'
}
if (-not $CsdApiHome) {
    throw 'CSD_API_HOME was not provided.'
}
$homePath = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($CsdApiHome)
$prefix = Join-Path $homePath 'miniconda'
$python = Join-Path $prefix 'python.exe'
$activation = Join-Path $prefix 'Scripts\activate.bat'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw "Python not found: $python"
}
if (-not (Test-Path -LiteralPath $activation -PathType Leaf)) {
    throw "Activation script not found: $activation"
}

# This bundled CSD environment has activate.bat but no Activate.ps1. Match the
# bundled activation's PATH entries directly so they persist in this PowerShell.
$env:CSD_API_HOME = $homePath
$env:CONDA_PREFIX = $prefix
$entries = @($prefix, (Join-Path $prefix 'Library\mingw-w64\bin'),
    (Join-Path $prefix 'Library\usr\bin'), (Join-Path $prefix 'Library\bin'),
    (Join-Path $prefix 'Scripts'))
$existing = @($env:PATH -split ';' | Where-Object { $_ -and ($entries -notcontains $_) })
$env:PATH = ($entries + $existing) -join ';'
Set-Location -LiteralPath $PSScriptRoot
Write-Host 'CSD Python environment ready. Python executable:'
python -c 'import sys; print(sys.executable)'
if ($LASTEXITCODE -ne 0) { throw 'CSD Python could not be started.' }


