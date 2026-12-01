# 总账异常处理建议（人工补充稿）

此文件在项目内维护，不属于发布用 skill。审核网页的“处理建议”直接读取本文件；编辑并保存后刷新网页即可看到更新。以下是核对方向，不是自动结论。每条人工决定在网页备注中填写原文、SI、CSD 或本地文件的具体依据。

## 多 CIF 对同一标识（multiple_cif_cards_for_identifier）

- 不要仅因多于一张就删除 CIF。先核对 CCDC 号、refcode、晶型、溶剂化/脱溶剂状态、温度和来源 DOI；可能确实是同一化合物的多个结构变体。
- 若多个结构都对应同一化合物，在项目侧 compound_structure_overrides.csv 中按同一 compound_key 写多行，分别指定 cif_card，并写明 decision；重建后多个链接会进入总账。
- 若只应保留其中一部分，则仅指定已确认的对应。错误的来源 card 或 DOI 映射需要在源头修正；不要为了消除异常而删掉真实结构。
- 我的补充：

## 多化合物对同一 CIF（multiple_compounds_for_cif_card）

- 核对原文是否确实共用同一结构，还是化合物标签/编号被混淆。真实共享时不必改写正确的 card；需明确关联时，对各 compound_key 分别指定同一 cif_card 的人工映射。
- 若属于提取错误，修改来源正文 card 的编号/标签或错误的 CIF card，再重建；不要凭 DOI 相同推定共享。
- 我的补充：

## 正文 CCDC 无本地 CIF（reported_ccdc_without_local_cif）

- 对照正文、SI、CSD 及本地导出结果；缺本地文件不等于 CSD 无记录。确实无数据库记录时写明人工检索依据；若有记录则补齐并重建。
- 我的补充：

## 正文 refcode 无本地 CIF（reported_refcode_without_local_cif）

- 核对 refcode、DOI、导出范围和大小写/变体，修正来源或补充结构，再重建。
- 我的补充：

## CIF 未关联 DOI（cif_card_without_doi_link）

- 回到项目文件级 DOI-CIF 对账，确认归属后同步映射；不可仅依 CIF card 自述自动推断。
- 我的补充：

## CIF DOI 无正文 card（cif_doi_without_article_card）

- 核对文献是否应纳入及正文 card 是否漏提。确实不属于范围时先确认数据去留及来源映射，不要直接删除。
- 我的补充：

## CIF 自述 DOI 与映射不一致（cif_card_doi_disagrees_with_link）

- 对照原始沉积记录和文件级对账，确定哪一侧需修正；保留核验依据。
- 我的补充：

## CIF 未匹配化合物（cif_card_without_compound_match）

- 检查化合物编号、CCDC/refcode、晶体变体和标签。确实对应时维护人工映射；本来不应对应时在审核意见中说明原因。
- 我的补充：

## 映射或覆盖表错误（其他 reason）

- 包括 doi_link_without_cif_card、invalid_doi_link、duplicate_doi_link、invalid_compound_override 等。核对项目侧文件级 DOI 映射、源报告与人工覆盖表，修正后重建。不要用“保持原状”掩盖无效输入。
- 我的补充：

## 审核如何反馈总账

1. 在异常审核页选结论并写依据，点击“保存审核意见”。“核实后保持原状”要求非空备注；它不删除 card，也不自动断言具体 CIF 对应。
2. 若需改变具体化合物-CIF 链接，在项目侧 data/list/ledger_review/compound_structure_overrides.csv 填写 compound_key,cif_card,decision（cif_card 为文件名）；若需修正来源则改来源 card/文件级映射。先运行 prepare_ledger_review.py --check，再运行 prepare_ledger_review.py 更新待审报表。
3. 重建时匹配的“保持原状”条目保留在异常审计表，状态为 reviewed_exception，默认待审网页隐藏，可切换“全部”查看；总账相关行写入 human_review_decisions 和 human_review_notes。最后运行 prepare_ledger_review.py --publish，只有未解决的待审异常都处理后才发布总账。
4. 关键标识或候选集合改变后旧审核键失效，应重新核实；不要把旧审核意见直接挪到新记录。候选 CIF 页面只是工作清单，已确认的对应以重建后的总账和覆盖表为准。

## 候选 CIF 关联页的人工结论（待你补充实例与依据）

在 `/candidates` 按原因、处理状态或 DOI 筛选，逐条选择结论并填写核查依据，点击“保存人工意见”。建议记录原文/SI/CSD 的具体证据、晶型或溶剂状态、CCDC/refcode，以及是否需要修订源 card。

- **保持现状：候选 CIF 全部保留**：核实同一化合物确实有两个结构记录（例如 `XXX`/`XXX01`、有/无溶剂版本）时使用；必须写明依据。下次重建总账会正式关联当前候选集，保留审核历史，不再作为待审异常。
- **确认共享结构**：核实多个化合物共用一份 CIF（例如不同聚集态的命名关系）时使用；逐条审核有关化合物并写明依据，不必为了消除告警而改写真实 card。
- **需要删除多余 CIF 后重建**：只记录待执行动作，网页不会删除文件；人工修正后重新生成 DOI–CIF 映射并重建。如果同样的候选仍存在，继续作为待审异常，不能发布。
- **需要修改 card/映射后重建**：人工核对并修改源 card 或映射，再重建；仅保存此结论不会消除异常。
- **继续核查**：证据不足时使用，不视为最终审核。

我的补充（具体实例、判断标准与来源）：
