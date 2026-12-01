# Cluster Studio — Windows 便携程序包

## 启动与环境

双击便携目录中的 `Start Cluster Studio.cmd`。首次运行时，选择本机已安装的 `csd-python-api` 文件夹（其中必须有 `miniconda/python.exe` 和 `miniconda/Scripts/activate.bat`）。工作台及 CSD 子进程使用**同一个用户安装的 CSD Python**；便携包**不包含 Python 环境**，也不是独立 EXE/安装包。

启动器会检查该 Python 是否能导入 `requests`。如果没有，会先询问是否运行 `python.exe -m pip install -r requirements.txt` 安装到**所选 CSD Python 环境**；拒绝则不会修改环境，并停止启动。安装需要 pip、网络和该环境的写入权限；无法自动安装时，请手工在同一解释器中安装。已有的 `requests` 不会被更改，也不会未经确认偷偷安装依赖。

程序以 Edge/Chrome 的应用窗口模式打开；关闭窗口会停止本地服务。启动日志位于 `data/log/desktop/`。工作台左侧“使用说明”会渲染本地 `docs/manual_web.md`；修改说明后点击“重新读取”即可看到更新。

## 由用户自行准备的组件

便携包不含 CSD Python 解释器、CSD 数据库及许可证、浏览器、Node.js、Codex CLI、MinerU/模型凭据，也不含论文、CIF、卡片和审核决定。CSD 授权需用户自行配置；文献下载需要 Node.js 和 Edge/Chrome；卡片提取需要 Codex CLI 及相应模型凭据；MinerU 转换需要其 API Key。

## 构建、数据与备份

开发目录可用 `python packaging/build_portable.py path/to/new/staging-folder` 构建新的空白便携目录；构建器不会覆盖已有目标，且排除用户数据、密钥、notebook、缓存和测试。发布前请在构建出的目录中实际测试。这是依赖用户已安装 CSD 环境的便携代码包，**不是包含 Python 的完全离线包**。

运行中的数据保存在程序旁的 `data/`、`documents/`、`cifs/`、`rare_earth_cluster_skill/`。替换或删除安装目录前，请同时备份这些目录以及 `.env`、`app/local_config.json`、`app/model_settings.json`。空白便携包不是研究数据备份。具体流程见 `docs/manual_web.md`。

---

﻿# Cluster Studio — Windows portable program package

Double-click `Start Cluster Studio.cmd`. On first launch select the user's
`csd-python-api` installation folder containing `miniconda/python.exe` and
`miniconda/Scripts/activate.bat`. The workbench and CSD subprocesses use this
**same** CSD Python. No Python runtime is included in the package.

The launcher checks whether that interpreter can import `requests`. If it
cannot, it asks for permission before running `python.exe -m pip install -r
requirements.txt` **in the user's selected CSD Python environment**. Declining
leaves the environment unchanged and stops startup. An existing `requests`
installation is not modified. Installing requires pip, network access and
write permission; if these are unavailable, install requests manually into
that same interpreter before launching. No dependency is installed silently.

The app opens an Edge/Chrome app-mode window and stops its local server when
the window closes. Startup logs: `data/log/desktop/`.

This package does **not** contain the CSD Python interpreter, CSD database or
license, browser, Node.js, Codex CLI, MinerU/model credentials, PDFs, CIFs,
cards or review decisions. CSD licensing remains the user's responsibility.
Downloads need Node.js and Edge/Chrome; card extraction needs Codex CLI and
relevant model credentials; MinerU conversion needs its API key.

To build a clean directory from the development checkout, run
`python packaging/build_portable.py path/to/new/staging-folder`. The builder
refuses to overwrite an existing destination and excludes user data, secrets,
notebooks, caches and tests. Test the staged copy before distributing. This is
a portable code package depending on the user's installed CSD environment,
**not** a standalone EXE/installer or a package with bundled Python.

Working data is written beside the program under `data/`, `documents/`, `cifs/`
and `rare_earth_cluster_skill/`. Back these up, along with `.env`,
`app/local_config.json` and `app/model_settings.json`, before replacing or
removing an installation. A clean package is not a backup of research data.
See `docs/manual_web.md` for workflow instructions.
