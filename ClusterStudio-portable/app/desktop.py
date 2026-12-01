"""One-click Windows desktop shell for the existing local workbench.

Uses the selected CSD Python for the server and an installed Edge/Chrome app-mode
window. It does not bundle the licensed CSD installation or user data.
"""
from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

from csd_environment import configured_home, validate, worker_environment
from download_browser import detect

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "app"


def browser_executable(browser: str) -> Path | None:
    name = "msedge.exe" if browser == "msedge" else "chrome.exe"
    found = shutil.which(name)
    if found:
        return Path(found)
    relative = (Path("Microsoft/Edge/Application/msedge.exe") if browser == "msedge"
                else Path("Google/Chrome/Application/chrome.exe"))
    for key in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        base = os.environ.get(key)
        if base and (Path(base) / relative).is_file():
            return Path(base) / relative
    if sys.platform == "win32":
        try:
            import winreg
            for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                try:
                    with winreg.OpenKey(hive, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{name}") as key:
                        path = Path(winreg.QueryValue(key, ""))
                        if path.is_file():
                            return path
                except OSError:
                    continue
        except ImportError:
            pass
    return None


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def wait_for_server(url: str, process: subprocess.Popen, timeout: float = 20) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"工作台服务提前退出（状态码 {process.returncode}）。")
        try:
            with urllib.request.urlopen(url + "/api/snapshot", timeout=0.6) as response:
                if response.status == 200:
                    return
        except (OSError, ValueError):
            time.sleep(0.2)
    raise TimeoutError("等待工作台服务启动超时。")


def alert(message: str) -> None:
    try:
        from tkinter import Tk, messagebox
        root = Tk()
        root.withdraw()
        messagebox.showerror("Cluster Studio", message, parent=root)
        root.destroy()
    except Exception:
        print(message, file=sys.stderr)


def run() -> int:
    home = validate(configured_home())
    selected = detect()["browser"]
    # Browser detection may use the default-browser registry. Resolve its executable
    # explicitly; a registered but missing installation must not launch a dead window.
    options = [selected, "msedge", "chrome"]
    executable = next((path for kind in dict.fromkeys(options) if kind
                       for path in [browser_executable(kind)] if path), None)
    if not executable:
        raise FileNotFoundError("未找到 Microsoft Edge 或 Google Chrome。请先安装支持的浏览器。")

    env = os.environ.copy()
    env.update(worker_environment(home))
    env["CSD_HOME"] = str(home.parent.parent)
    log_dir = ROOT / "data" / "log" / "desktop"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / f"startup-{datetime.now():%Y%m%d-%H%M%S}.log"
    port = free_port()
    url = f"http://127.0.0.1:{port}"
    server = browser = None
    with log_path.open("w", encoding="utf-8") as log:
        try:
            server = subprocess.Popen([sys.executable, str(APP / "server.py"),
                                       "--port", str(port)], cwd=ROOT, env=env,
                                      stdout=log, stderr=subprocess.STDOUT)
            wait_for_server(url, server)
            profile = Path(os.environ.get("LOCALAPPDATA", str(ROOT / "data"))) / "ClusterStudio" / "browser-profile"
            profile.mkdir(parents=True, exist_ok=True)
            browser = subprocess.Popen([str(executable), f"--app={url}", f"--user-data-dir={profile}",
                                        "--no-first-run"], cwd=ROOT)
            print(f"工作台已打开。启动日志：{log_path}", flush=True)
            while browser.poll() is None:
                if server.poll() is not None:
                    raise RuntimeError(f"工作台服务意外退出。请查看 {log_path}")
                time.sleep(0.5)
            return 0
        finally:
            if browser and browser.poll() is None:
                browser.terminate()
            if server and server.poll() is None:
                server.terminate()
                try:
                    server.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    server.kill()


def main() -> int:
    try:
        return run()
    except (OSError, ValueError, RuntimeError, TimeoutError) as exc:
        alert(f"启动失败：{exc}\n\n请检查 CSD 环境、浏览器和 data/log/desktop 下的启动日志。")
        return 1
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
