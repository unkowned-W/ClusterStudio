"""Find an installed browser supported by the download scripts."""
from __future__ import annotations
import os
import shutil
import sys
from pathlib import Path

BROWSERS = {"chrome": "Google Chrome", "msedge": "Microsoft Edge"}

def _windows_default() -> str | None:
    if sys.platform != "win32":
        return None
    try:
        import winreg
        key = r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as handle:
            prog_id = str(winreg.QueryValueEx(handle, "ProgId")[0]).lower()
        if prog_id.startswith("chromehtml"):
            return "chrome"
        if prog_id.startswith("msedgehtm"):
            return "msedge"
    except (OSError, ImportError):
        pass
    return None

def _installed(browser: str) -> bool:
    executable = {"chrome": "chrome", "msedge": "msedge"}[browser]
    if shutil.which(executable):
        return True
    if sys.platform == "win32":
        relative = (r"Google\Chrome\Application\chrome.exe" if browser == "chrome"
                    else r"Microsoft\Edge\Application\msedge.exe")
        for base in (os.environ.get("PROGRAMFILES"), os.environ.get("PROGRAMFILES(X86)"), os.environ.get("LOCALAPPDATA")):
            if base and (Path(base) / relative).is_file():
                return True
        try:
            import winreg
            for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                try:
                    with winreg.OpenKey(hive, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{executable}.exe") as key:
                        if Path(winreg.QueryValue(key, "")).is_file():
                            return True
                except OSError:
                    continue
        except ImportError:
            pass
    elif sys.platform == "darwin":
        name = "Google Chrome" if browser == "chrome" else "Microsoft Edge"
        return any((Path(folder) / f"{name}.app/Contents/MacOS/{name}").is_file()
                   for folder in ("/Applications", str(Path.home() / "Applications")))
    return False

def detect() -> dict[str, str | None]:
    default = _windows_default()
    for browser in dict.fromkeys([default, "msedge", "chrome"]):
        if browser and _installed(browser):
            return {"browser": browser, "label": BROWSERS[browser]}
    return {"browser": None, "label": None}

def require_browser() -> str:
    result = detect()
    if not result["browser"]:
        raise FileNotFoundError("未检测到支持的浏览器。请安装 Microsoft Edge 或 Google Chrome，然后重新检查并下载。")
    return result["browser"]
