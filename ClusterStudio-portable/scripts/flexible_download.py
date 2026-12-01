"""按 DOI 文本清单预览/下载正文或 SI；不依赖 CSD metadata。"""
from __future__ import annotations

import csv
import re
from pathlib import Path

from .ccdc_data import doi_filename, normalize_doi
from .download_batches import _valid_pdf, run as download_articles
from .download_si_batches import existing_si, run as download_si
from .merge_structures import _excluded
from .si_review import excluded_dois as si_review_excluded

ROOT = Path(__file__).resolve().parents[1]
DOI_PATTERN = re.compile(r'^10\.\d{4,9}/\S+$', re.I)


def read_doi_txt(path: Path, excluded_csv: Path | None = None) -> tuple[list[str], list[str]]:
    """保持清单顺序，拒绝误填的文本；排除原因由持久清单管理。"""
    path = Path(path)
    excluded = _excluded(excluded_csv or ROOT / 'data/list/excluded_dois.csv')
    wanted, skipped, seen = [], [], set()
    for line_no, line in enumerate(path.read_text(encoding='utf-8-sig').splitlines(), 1):
        value = line.split('#', 1)[0].strip()
        if not value:
            continue
        doi = normalize_doi(value).lower()
        if not DOI_PATTERN.fullmatch(doi):
            raise ValueError(f'{path}:{line_no}: 无效 DOI：{value}')
        if doi in seen:
            continue
        seen.add(doi)
        (skipped if doi in excluded else wanted).append(doi)
    return wanted, skipped


def _snapshot(path: Path, dois: list[str], execute: bool) -> Path:
    """同一 RUN_ID 不允许暗中换清单，以免 batch_index 指向不同 DOI。"""
    target = path / 'list' / 'doi_snapshot.csv'
    if target.exists():
        with target.open(encoding='utf-8-sig', newline='') as handle:
            old = [row['doi'] for row in csv.DictReader(handle)]
        if old != dois:
            raise ValueError(f'本批 DOI 清单已变化：{target}；请换 RUN_ID，勿覆盖历史快照')
    elif execute:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open('w', encoding='utf-8-sig', newline='') as handle:
            writer = csv.writer(handle)
            writer.writerow(['doi'])
            writer.writerows((doi,) for doi in dois)
    return target


def run(doi_txt: Path, run_dir: Path, kind: str, *, batch_size: int = 10,
        batch_index: int = 0, execute: bool = False, headed: bool = True,
        pdf_dir: Path | None = None, si_dir: Path | None = None, md_si_dir: Path | None = None):
    """预览不联网不写文件；执行复用已有正文/SI 下载器。"""
    if kind not in {'article', 'si'} or batch_size < 1 or batch_index < 0:
        raise ValueError('kind 须为 article/si，且批大小为正、批次序号非负')
    run_dir = Path(run_dir)
    pdf_dir = Path(pdf_dir or ROOT / 'documents/main text')
    si_dir = Path(si_dir or ROOT / 'documents/si')
    md_si_dir = Path(md_si_dir or ROOT / 'documents/si/md')
    dois, excluded = read_doi_txt(Path(doi_txt))
    snapshot = _snapshot(run_dir, dois, execute)
    batch = dois[batch_index * batch_size:(batch_index + 1) * batch_size]
    print(f'{kind}: 有效 DOI {len(dois)}；已排除 {len(excluded)}；本批 {len(batch)}；快照 {snapshot}')
    for doi in batch:
        files = ([pdf_dir / doi_filename(doi)] if kind == 'article' else existing_si(doi, si_dir, md_si_dir))
        present = _valid_pdf(files[0]) if kind == 'article' else bool(files)
        print(doi, '已有有效文件，跳过' if present else '待下载')
    if not execute or not batch:
        return []
    if kind == 'article':
        return download_articles(snapshot, pdf_dir=pdf_dir, batch_size=batch_size,
                                 batch_index=batch_index, failed_csv=run_dir / 'list' / 'article_failed.csv',
                                 log_csv=run_dir / 'log' / 'article_download_log.csv', headed=headed)
    # SI 审核为终局意见的 DOI 不重复抓取；非本批主流程 DOI 可直接使用清单。
    eligible = [doi for doi in batch if doi not in si_review_excluded()]
    if len(eligible) != len(batch):
        print('SI 审核已排除', len(batch) - len(eligible), '篇；不会重新下载')
    return download_si(scope_csv=snapshot, ledger_csv=run_dir / 'list' / 'unused_si_ledger.csv',
                       si_dir=si_dir, md_si_dir=md_si_dir, log_csv=run_dir / 'log' / 'si_download_log.csv',
                       batch_size=len(eligible) or 1, batch_index=0, execute=True,
                       headed=headed, explicit_dois=eligible)
