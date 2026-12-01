# 总账审核脚本

在项目根目录运行命令；交互流程参见 `ledger_review.ipynb`。不要直接 Run All，也不要把重新生成的审核报告当成人工决定的备份。

## 常规顺序

1. 完成 card、CIF 和本地关联核对后，运行 `python scripts/build_local_linkage_reconciled.py`，生成 `data/list/local_linkage_reconciled/local_linkage.csv`。
2. 运行 `python scripts/ledger_review/prepare_ledger_review.py`，同步 DOI-CIF 映射并重建审核报告；此时**不发布**产品总账。
3. 运行 `python scripts/ledger_review/review_ledger_web.py`，在其输出的本地地址审核异常和候选关联，保存人工意见。亦可按 Notebook 的单元逐项处理异常。
4. 修改 card/CIF 或处理异常后，重新生成本地关联和审核报告，确认未解决的活跃异常，再运行 `python scripts/ledger_review/prepare_ledger_review.py --publish`。发布前应备份人工表和 card；未完成人工审核的活跃异常会阻止发布。

只核验现有映射和总账而不写文件，可运行 `python scripts/ledger_review/prepare_ledger_review.py --check`；它要求本地关联报告已经存在。`--report` 可指定其他本地关联报告。`--prune-missing` 只适用于有意删除的 CIF card，不能用来跳过尚未核实的关联。

## 模块与数据

- `sync_doi_links.py` 根据本地关联报告更新 `data/list/ledger_review/doi_cif_card_links.csv`；`build_ledger.py` 生成审核异常和候选关联，发布时更新 `rare_earth_cluster_skill/reference/cluster_ledger.csv` 及 `compound_structure_review.csv`。通常由 `prepare_ledger_review.py` 串联调用。
- `data/list/ledger_review/ledger_review.csv` 和 `compound_structure_review.csv` 是可重建的审核报告；`ledger_review_decisions.csv` 是 `review_decisions.py` 和网页维护的人工意见，**不可作为临时文件清理**。`compound_structure_overrides.csv`、`reviewed_no_csd_entry.csv` 等人工维护的输入也应保留并备份。
- `resolve_anomalies.py` 提供 CSD 查询、按核对结果导出缺失 CIF、回填或删除 card 中的 CCDC 号、补 DOI 和隔离异常等独立操作。查询结果保存在 `data/list/ledger_review/resolution_runs/<时间>/`；查询本身不等于修改 card 或导出 CIF，后续执行操作需分别确认。`query_csd.py` 用于手动输入标识查询。
- `complete_article_refcodes.py` 和 `backfill_unlinked_cif_dois.py` 是辅助补全工具；前者的运行记录在 `data/list/ledger_review/refcode_runs/`。调用这些工具前先核对输入和执行参数。

局部测试：`python -m unittest discover -s scripts/ledger_review -p test_*.py`。测试不替代真实 CSD 和完整 Notebook 流程验证。
