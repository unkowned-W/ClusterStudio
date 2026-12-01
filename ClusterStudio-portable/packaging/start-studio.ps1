$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$config = Join-Path $root 'app\local_config.json'
$default = if ($env:CSD_API_HOME) { $env:CSD_API_HOME } else { 'D:\CCDC\ccdc-software\csd-python-api' }
$csdApiHome = $default
if (Test-Path -LiteralPath $config) {
    try {
        $saved = Get-Content -LiteralPath $config -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($saved.csd_api_home) { $csdApiHome = [string]$saved.csd_api_home }
    } catch { Write-Warning 'Existing CSD path setting could not be read; select it again.' }
}
function Test-CsdHome([string]$path) {
    return (Test-Path -LiteralPath (Join-Path $path 'miniconda\python.exe') -PathType Leaf) -and
           (Test-Path -LiteralPath (Join-Path $path 'miniconda\Scripts\activate.bat') -PathType Leaf)
}
if (-not (Test-CsdHome $csdApiHome)) {
    Add-Type -AssemblyName System.Windows.Forms
    $dialog = New-Object System.Windows.Forms.FolderBrowserDialog
    $dialog.Description = '选择 csd-python-api 安装目录（包含 miniconda）'
    if (Test-Path -LiteralPath $csdApiHome -PathType Container) { $dialog.SelectedPath = $csdApiHome }
    do {
        if ($dialog.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK) { exit 0 }
        $csdApiHome = $dialog.SelectedPath
        if (-not (Test-CsdHome $csdApiHome)) {
            [System.Windows.Forms.MessageBox]::Show('目录中未找到 miniconda\python.exe 和 Scripts\activate.bat。', 'Cluster Studio') | Out-Null
        }
    } until (Test-CsdHome $csdApiHome)
}
$csdApiHome = (Resolve-Path -LiteralPath $csdApiHome).Path
# Use BOM-less UTF-8: Python reads this configuration with encoding="utf-8".
$json = @{ csd_api_home = $csdApiHome } | ConvertTo-Json -Compress
[System.IO.File]::WriteAllText($config, $json, (New-Object System.Text.UTF8Encoding($false)))
$env:CSD_API_HOME = $csdApiHome
$python = Join-Path $csdApiHome 'miniconda\python.exe'
& $python -c 'import requests'
if ($LASTEXITCODE -ne 0) {
    Add-Type -AssemblyName System.Windows.Forms
    $answer = [System.Windows.Forms.MessageBox]::Show(
        "所选 CSD Python 缺少 requests，MinerU 转换等功能无法运行。`n`n是否现在安装？此操作会修改所选的 CSD Python 环境，并需要连接网络。",
        'Cluster Studio - Python 依赖',
        [System.Windows.Forms.MessageBoxButtons]::YesNo,
        [System.Windows.Forms.MessageBoxIcon]::Question
    )
    if ($answer -ne [System.Windows.Forms.DialogResult]::Yes) {
        throw '未安装 requests。请运行所选 CSD Python 的 python.exe -m pip install -r requirements.txt 后再启动。'
    }
    & $python -m pip install -r (Join-Path $root 'requirements.txt')
    if ($LASTEXITCODE -ne 0) { throw 'requests 安装失败。请检查网络、pip 和所选环境的写入权限。' }
    & $python -c 'import requests'
    if ($LASTEXITCODE -ne 0) { throw '安装后仍无法导入 requests；请检查所选 CSD Python 环境。' }
}
& $python (Join-Path $root 'app\desktop.py')
exit $LASTEXITCODE