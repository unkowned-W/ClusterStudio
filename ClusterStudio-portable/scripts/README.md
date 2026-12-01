# 脚本说明

由项目根目录启动 Notebook 或运行脚本。`start.ipynb` 是主流程；`flexible_extraction.ipynb`、`si_review.ipynb`、`ledger_review.ipynb` 分别负责补提、SI 审核与总账发布。不要 Run All。多数模块由 Notebook 传入路径和预览/执行开关；单独调用前先查看各脚本的参数和副作用。

- CSD：`filter_gcd.py`、`export_metadata.py`、`export_cifs.py`；需授权的 `ccdc` 环境。
- 下载及解析：`download_batches.py`、`download_si_batches.py`、`mineru_pdf_parser.py`；需要对应浏览器/网络/API 配置。
- 卡片及核对：`extract_cif_structures.py`、`audit_integrity.py`、`audit_local_links.py`、`audit_cif_alignment.py`、`audit_card_ccdc.py`、`check_markdown_quality.py`；报告路径以调用参数或脚本默认值为准。
- 关联与 CIF：`merge_structures.py` 生成批次范围，`split_cif_blocks.py` 拆分多 block CIF，`build_local_linkage_reconciled.py` 生成项目级本地关联报告。
- 灵活流程：`flexible_download.py`、`flexible_cif_links.py`、`extract_md_folder.py`、`reextract_review_cards.py`；支持按 DOI 与人工缺陷提示整卡重提。补充正文、SI 和 CIF 分别放入正式 `documents/main text/`、`documents/si/` 与 `cifs/`；执行前核对文件名、批次范围及现有同名文件。
- 审核发布：`si_review.py` 和 [`ledger_review/README.md`](ledger_review/README.md)；人工决定存于 `data/list/`，发布索引在 `rare_earth_cluster_skill/reference/`。这类决定不能当临时日志清理。

默认路径和输入输出目录详见根目录 README。`requirements.txt` 不是完整环境锁文件。现有局部测试可用：

`python -m unittest discover -s scripts/ledger_review -p "test_*.py"`

需要先备份人工表及 card，再执行覆盖、重建或发布操作；测试通过不代表真实 CSD/MinerU/Codex 端到端流程已验证。

批次目录约定：`data/runs/<RUN_ID>/list/` 保存该批 GCD、metadata 快照、DOI 清单与任务队列；`data/runs/<RUN_ID>/log/` 保存下载、转换及模型运行日志。跨批次累计表、人工排除和审核决定仍在 `data/list/`，非批次工具可沿用 `data/log/`。例如项目级 `extract_md_folder.py` 默认使用 `data/list/md_folder_queue.csv`、`folder_md_results.csv`、`folder_md_report.csv` 和 `data/log/extraction_logs/`，不写入批次 RUN_DIR。主流程和灵活流程不要共用同一 RUN_ID。
