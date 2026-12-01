# Cluster Studio 前端原型

这是项目桌面软件的第一版**本地工作台预览**。当前用 Python 标准库在 `127.0.0.1` 提供本地页面，方便先验证布局和真实数据展示；尚未封装成独立桌面窗口或安装包。目前 CSD / CCDC 的 refcode 筛选、结构信息查询、正文 PDF 下载和 PDF 转 Markdown 可执行；正文/综述/CIF 卡片提取、SI 补充提取、审核与总账发布已接入；仍需在本机配置各项环境。

在项目根目录可使用已选择的 CSD Python 启动本地工作台（默认 8790）：

```powershell
python app/launch.py --port 8790
```

首次没有配置时使用默认安装目录或 `CSD_API_HOME`；也可以直接使用本项目的 CSD Python 运行：

```powershell
& "D:\CCDC\ccdc-software\csd-python-api\miniconda\python.exe" app/server.py
```

如果 CSD Python 安装在别处，请将命令中的解释器路径替换为你的实际位置。默认打开 `http://127.0.0.1:8788/`；若该端口被别的预览服务占用，可加 `--port 8790`，再打开 `http://127.0.0.1:8790/`。结束服务按 Ctrl+C。仅浏览页面可使用 Python 3.11+；执行筛选还需要本机能够读取 CSD SQLite 数据库（可用 `CSD_DATA_DIR` 指定其目录）。

- 首页：真实 card 数量及总账异常数量。
- CSD / CCDC：选择或拖入 .gcd 文件，设置与现有脚本相同的常用条件，调用本机 CSD SQLite 数据筛选。每次运行写入新的 `data/runs/<RUN_ID>/list/`，保存输入副本、filtered.gcd、筛选报告、`structures_snapshot.csv`（metadata）及 `snapshot_gcd.sha256`。筛选结果下方自动选中本批，也可从已有筛选批次 list 文件夹选择 filtered.gcd 或 structures_snapshot.csv（界面会在按钮旁提示文件名），预览总表原有行数、拟新增的全部结构、排除记录和下游范围；核对后勾选确认，才调用原有 `merge_structures.apply`：合并新增 refcode 至项目级 `data/list/structures.csv`，更新本批 `structures_scope.csv`，并在写入总表前保存备份至本批 `list/backups/`。冲突或预览后的输入文件变化会阻止合并，需重新核对。筛选本身不更新累计表，也不生成正式下游 scope；人工排除 DOI 仍维护在 `data/list/excluded_dois.csv`。结构查询与已选结构的 CIF 导出已接入。
- 结构查询：默认按 refcode，也可按数字 CCDC 编号。使用本地 CSD SQLite（不依赖 CCDC Python 原生 API 许可证）返回全部候选、DOI 对比及本地 CIF 状态。总账缺 CIF 和文献 card 缺 refcode 的待查队列来自现有报告/card；选定候选只写入新批次 `selected_structure.json`，不自动导出 CIF。仅对于文献 card 缺 refcode 的记录，另有显式确认的回填操作，回填前备份原 card 并拒绝重复操作。回填后仍需重建审核报告。当前若报告无待查记录，列表为空。导出 CIF 前在导出区“CSD Python API 环境”选择本机的 `csd-python-api` 目录（其中包含 `miniconda/python.exe` 和 `miniconda/Scripts/activate.bat`）并保存；也可手动输入。配置保存在不提交版本库的 `app/local_config.json`。工作台会使用所选解释器和与 `activate_csd.ps1/.bat` 对应的环境变量/PATH 启动 CIF 导出子进程；结构查询和筛选会从同一 CCDC 安装根目录定位 `ccdc-data/csd` SQLite，数据库在其他位置时可设置 `CSD_DATA_DIR`。保存路径不会替换已经启动的 Web 服务解释器；若要使整个服务也由新选择的 CSD Python 运行，请重启 `app/launch.py`；不做单独的许可证检查，假定用户已自行完成 CCDC 授权。导出 CIF 需先在查询页明确选定候选，再进入导出页勾选并确认；每条按精确 refcode 导出到 `cifs/<CCDC编号>_<refcode>.cif`，已有文件跳过、不覆盖。另有从筛选结果批量导出入口：先核对合并以生成 `data/runs/<筛选批次>/list/structures_scope.csv`，再在导出区通过本机文件窗口选择此 CSV、预览唯一 refcode 数并确认；按原脚本的 refcode 路径逐条导出，已有 CIF 跳过、不覆盖。每次导出在 `data/runs/<导出批次>/log/export_log.csv` 留下逐项状态；导出时页面每约 0.8 秒读取日志，显示已处理数、当前 refcode 和成功/跳过/失败数。若实际导出出错，结果和日志会记录错误。
- 文献与卡片：正文 PDF 下载已接入原有 `scripts/download_batches.py`，支持粘贴空白分隔 DOI、读取本地 `doi.txt`，或选取已核对合并的上一筛选批次 `structures_scope.csv`。下载前预览唯一 DOI 数、本次处理篇数、本地已有有效 PDF 数和待下载数；可设定处理前 N 篇（默认 50）和浏览器挑战超时（默认 120 秒、范围 30–600 秒）；CSV 来源必须存在、包含 doi 列且通过排除清单校验。确认后保存本次 `data/runs/<RUN_ID>/list/download_dois.csv`，确认快照存在，再逐条调用原下载器；有效 PDF 跳过、不覆盖，失败清单和逐项日志留在本批目录。执行依赖本机 Node.js、`skills/html-page-saver/scripts` 和可用浏览器/网络；遇到验证码或版权限制可能需要人工处理。SI 下载和三类 card 提取已接入；综述材料通过拖入 PDF/MD 导入，不提供自动下载。
- PDF → Markdown：支持扫描 `documents/main text/` 顶层未转换的 PDF，或选择、拖入单个及多个 PDF 导入后逐一转换。按同名 `md/<stem>.md` 判定，已有 MD（包括空文件）跳过且不覆盖。沿用 `scripts/mineru_pdf_parser.py` 和项目 `.env` 中的 `MINERU_API_KEY`；转换会向 MinerU 上传 PDF。每批日志在 `data/runs/<RUN_ID>/log/mineru_conversion_log.csv`，页面显示逐项进度和失败信息。
- 审核与发布：可以生成并查看本地盘点与异常列表，记录人工决定、审核 SI 缺项，并在复核后发布总账。

刷新按钮重新读取磁盘数据。前端通过 `/api/snapshot` 和 `/api/card/<类型>/<文件名>` 获取只读数据；`POST /api/filter-gcd`、`POST /api/query-csd`、`POST /api/query-csd/import` 和 `POST /api/query-csd/backfill`、`POST /api/export-cifs`、`POST /api/export-cifs/batch-preview`、`POST /api/export-cifs/batch`、`POST /api/batch-file/browse`、`POST /api/csd-env/save`、`POST /api/csd-env/browse` 和 `POST /api/csd-env/check` 仅允许本机同源请求并限制输入大小，写入独立批次结果。不建议将这个开发预览服务暴露到网络中。












批次选择：结构合并、批量 CIF 和正文下载均支持一键选择最近符合条件的筛选批次；手动文件选择窗口优先打开最近符合条件批次的 list 目录，避免与查询/CIF 日志混淆。各功能在 `data/runs/` 下创建带功能后缀的独立批次；清单与日志分别放 `list/` 和 `log/`。详细输入输出见 [工作台文件路径表](../docs/workflow_paths.md)。


MinerU 密钥：在 PDF → Markdown 区域输入并保存 MINERU_API_KEY。密钥写入项目根目录的 .env，保留原有其他配置，立即用于当前服务的转换；页面只显示配置状态，保存后清空输入框，不会回显。请勿将 .env 提交版本库或将本地开发服务暴露到网络。


## 可切换的卡片提取模型

在“文献与卡片 → 卡片提取模型”保存配置：默认 Codex CLI；或选择兼容 Chat Completions 的 API，填写 HTTPS 服务地址（本机允许 HTTP）、模型名称及可选 API Key。地址可填服务的 `/v1` 基址，也可填完整 `/v1/chat/completions`。先点“测试 API 连接”，再用少量 Markdown 实测正文、综述、SI card。连接成功仅表示返回了 JSON，并不保证提取质量或符合 card schema。配置保存在未纳入版本控制的 `app/model_settings.json`，Key 写入项目 `.env` 的 `CARD_MODEL_API_KEY`，页面和日志不回显 Key；请勿共享这些本地配置文件。

API 模式由本程序将完整 Markdown、规则和输出 schema 发给所填服务，不运行 Codex CLI。每个源文件上限 1.5 MB，超限会报错而非截断；不支持直接读取 PDF、图片及本地文件路径。正文与综述先转 Markdown，SI 也需至少有一个 Markdown/TXT 文件。不同服务的 JSON/上下文能力不同，且切换模型可能改变提取效果；结果继续使用原有校验器，之后仍需人工审核。CIF card 与 MinerU PDF 转换不受此设置影响。

文献下载会在预览时检测本机默认的 Chrome/Edge（若可用），否则优先已安装的 Edge、再 Chrome；找不到时提示安装并阻止启动。正文 PDF 直链、落地页和 SI 下载使用同一检测结果。此检查只确认浏览器安装，Node.js / Playwright CLI 及出版社访问条件仍需具备。


- SI DOCX → Markdown：SI 转换支持拖入或按待补 SI 名单扫描 `.docx`，仅在本地提取段落与表格到 `documents/si/md/`，不调用 MinerU；图片位置仅标记，复杂排版与公式请人工对照原件。旧版 `.doc` 暂不支持。同名 MD 不覆盖。
- Markdown 大小检测：文献与卡片页扫描 `documents/` 下的全部 `.md`，按用户设定的字节阈值列出低于阈值的文件，可点击查看前 16000 字节；检测只读，不自动判定内容完整性。

- 分块并行：文献下载、Markdown 转换及三类 card 提取采用独立任务锁，互不相关的分块可同时运行；相同下载/转换任务仍串行，转换与对应类型的 card 提取、SI 补充与正文 card 提取互斥，避免读写同一文件。页面关闭或服务重启不会自动恢复正在运行的任务。

- 提取进度：正文与综述 card 分别显示已处理数、总数和当前 DOI；SI 补充提取也显示独立进度。执行时保持工作台页面打开；刷新页面不会自动恢复原请求界面。
