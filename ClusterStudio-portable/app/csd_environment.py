"""Local CSD Python API installation configuration for the desktop preview."""
from __future__ import annotations

import json
import os
from pathlib import Path

APP = Path(__file__).resolve().parent
CONFIG = APP / 'local_config.json'
DEFAULT = Path(os.environ.get('CSD_API_HOME', 'D:/CCDC/ccdc-software/csd-python-api'))


def configured_home() -> Path:
    try:
        data = json.loads(CONFIG.read_text(encoding='utf-8'))
        if isinstance(data.get('csd_api_home'), str) and data['csd_api_home']:
            return Path(data['csd_api_home'])
    except (OSError, ValueError, TypeError):
        pass
    return DEFAULT


def validate(home: str | Path) -> Path:
    if not isinstance(home, (str, Path)) or not str(home).strip():
        raise ValueError('请选择 csd-python-api 安装目录')
    path = Path(home).expanduser().resolve()
    if not path.is_dir() or not (path / 'miniconda' / 'python.exe').is_file():
        raise ValueError('目录中未找到 miniconda/python.exe；请选择 csd-python-api 安装目录')
    if not (path / 'miniconda' / 'Scripts' / 'activate.bat').is_file():
        raise ValueError('目录中未找到 miniconda/Scripts/activate.bat')
    return path


def save(home: str) -> dict:
    path = validate(home)
    temp = CONFIG.with_suffix('.json.tmp')
    temp.write_text(json.dumps({'csd_api_home': str(path)}, ensure_ascii=False), encoding='utf-8')
    temp.replace(CONFIG)
    os.environ['CSD_API_HOME'] = str(path)
    os.environ['CSD_HOME'] = str(path.parent.parent)
    return status()


def status() -> dict:
    path = configured_home()
    try:
        validate(path)
        valid = True
        message = 'CSD Python 环境路径有效，可用于导出子进程。'
    except ValueError as exc:
        valid, message = False, str(exc)
    data_dir = Path(os.environ.get('CSD_DATA_DIR') or path.parent.parent / 'ccdc-data' / 'csd')
    databases = list(data_dir.glob('*.sqlite')) if data_dir.is_dir() else []
    if valid and not databases:
        message += ' 未在预期位置找到 CSD SQLite；数据库在其他位置时请设置 CSD_DATA_DIR。'
    return {'home': str(path), 'python': str(path / 'miniconda' / 'python.exe'),
            'valid': valid, 'configured': CONFIG.is_file(), 'message': message,
            'csd_data_dir': str(data_dir), 'database_count': len(databases)}


def worker_environment(home: Path) -> dict[str, str]:
    prefix = home / 'miniconda'
    entries = [prefix, prefix / 'Library' / 'mingw-w64' / 'bin',
               prefix / 'Library' / 'usr' / 'bin', prefix / 'Library' / 'bin', prefix / 'Scripts']
    return {'CSD_API_HOME': str(home), 'CSD_PYTHON': str(prefix / 'python.exe'),
            'CONDA_PREFIX': str(prefix),
            'PATH': os.pathsep.join([*(str(entry) for entry in entries), os.environ.get('PATH', '')])}


def browse() -> str:
    """Use the native Windows folder dialog without requiring tkinter in embedded Python."""
    if os.name == 'nt':
        import subprocess
        script = (
            'Add-Type -AssemblyName System.Windows.Forms; '
            '$dialog = New-Object System.Windows.Forms.FolderBrowserDialog; '
            "$dialog.Description = '选择 csd-python-api 安装目录'; "
            'if ($dialog.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) '
            '{ [Console]::OutputEncoding = [System.Text.Encoding]::UTF8; Write-Output $dialog.SelectedPath }'
        )
        result = subprocess.run(['powershell.exe', '-NoProfile', '-STA', '-Command', script],
                                capture_output=True, text=True, encoding='utf-8', timeout=120)
        if result.returncode:
            raise OSError(result.stderr.strip() or '无法打开文件夹选择窗口')
        return result.stdout.strip()
    import tkinter as tk
    from tkinter import filedialog
    root = tk.Tk()
    root.withdraw()
    try:
        return filedialog.askdirectory(parent=root, title='选择 csd-python-api 安装目录') or ''
    finally:
        root.destroy()