"""外部 CIF 的候选关系、人工确认与总账 override 同步（不修改 card/CIF）。"""
from __future__ import annotations
import csv
import hashlib
import json
import shutil
from datetime import datetime
from pathlib import Path
from .extract_cif_structures import flexible_identity

ROOT = Path(__file__).resolve().parents[1]
FIELDS = ['cif_path', 'cif_sha256', 'doi', 'compound_key', 'compound_label', 'compound_sha256',
          'ccdc_number', 'refcode', 'cif_card', 'review_status', 'evidence', 'note']


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _compound_sha(item):
    # 同一标签下化合物内容改变也要重新审核。
    return hashlib.sha256(json.dumps(item, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()


def _cards(card_dir):
    cards = {}
    for path in Path(card_dir).glob('*.json'):
        card = json.loads(path.read_text(encoding='utf-8'))
        doi = str(card.get('doi') or '').casefold()
        if doi:
            cards[doi] = card.get('list_of_rare_earth_compounds') or []
    return cards


def create_candidates(cif_dir: Path, table: Path, card_dir: Path):
    """只建议精确标识匹配；新 CIF 增量追加，人工旧行不重写。"""
    table = Path(table)
    existing = []
    if table.exists():
        with table.open(encoding='utf-8-sig', newline='') as handle:
            reader = csv.DictReader(handle)
            if not set(FIELDS) <= set(reader.fieldnames or []):
                raise ValueError('旧人工表缺少证据指纹列，请先备份并人工迁移，未覆盖原表')
            existing = list(reader)
    known = {row['cif_path'] for row in existing}
    cards, rows = _cards(card_dir), []
    for path in sorted(Path(cif_dir).glob('*')):
        if not path.is_file() or path.suffix.lower() != '.cif':
            continue
        identity = (path.resolve().relative_to(ROOT.resolve()).as_posix()
                    if path.resolve().is_relative_to(ROOT.resolve()) else str(path.resolve()))
        if identity in known:
            continue
        try:
            code, number, _, _ = flexible_identity(path)
        except (ValueError, OSError) as exc:
            print(f'待核多数据块/身份：{path.name}: {exc}')
            continue
        candidates = []
        for doi, compounds in cards.items():
            for index, item in enumerate(compounds):
                refs = {str(x).upper() for x in item.get('ccdc_refcodes') or []}
                nums = {str(x).strip() for x in item.get('ccdc_numbers') or []}
                if (code in refs and not code.startswith('LOCAL_')) or (number and number in nums):
                    candidates.append((doi, index, item))
        for doi, index, item in (candidates or [('', -1, {})]):
            rows.append(dict(cif_path=identity, cif_sha256=_sha(path),
                             doi=doi, compound_key=f'{doi}#compound[{index}]' if doi else '',
                             compound_label=str(item.get('compound_label') or ''),
                             compound_sha256=_compound_sha(item) if doi else '',
                             ccdc_number=number or '', refcode=code,
                             cif_card=f'{code}.json', review_status='pending',
                             evidence='', note='请核对原文/SI/CIF；候选不能自动视为已确认'))
    if not rows:
        return []
    table.parent.mkdir(parents=True, exist_ok=True)
    # 增量追加，不重写人工编辑的旧行。
    with table.open('a' if table.exists() else 'x', encoding='utf-8' if table.exists() else 'utf-8-sig', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        if handle.tell() == 0:
            writer.writeheader()
        writer.writerows(rows)
    return rows


def stamp_pending_links(table: Path, card_dir: Path, *, execute=False):
    """填写手工候选的 DOI/compound_key/标签后，预览或补齐其内容指纹；不改 confirmed 行。"""
    table = Path(table)
    cards = _cards(card_dir)
    with table.open(encoding='utf-8-sig', newline='') as handle:
        reader = csv.DictReader(handle)
        if not set(FIELDS) <= set(reader.fieldnames or []):
            raise ValueError('人工关系表缺列')
        rows = list(reader)
    changed = 0
    for row in rows:
        if row['review_status'] != 'pending' or not row['doi']:
            continue
        doi = row['doi'].casefold()
        try:
            index = int(row['compound_key'].removeprefix(doi + '#compound[').removesuffix(']'))
        except ValueError as exc:
            raise ValueError(f'候选 compound_key 无效：{row["compound_key"]}') from exc
        if row['compound_key'] != f'{doi}#compound[{index}]' or index < 0 or index >= len(cards.get(doi, [])):
            raise ValueError(f'候选化合物不在文献 card 中：{row["compound_key"]}')
        item = cards[doi][index]
        if row['compound_label'] != str(item.get('compound_label') or ''):
            raise ValueError(f'候选标签不一致：{row["compound_key"]}')
        source = Path(row['cif_path'])
        source = source if source.is_absolute() else ROOT / source
        if not source.is_file():
            raise FileNotFoundError(source)
        cif_hash, compound_hash = _sha(source), _compound_sha(item)
        if row['cif_sha256'] != cif_hash or row['compound_sha256'] != compound_hash:
            row['cif_sha256'], row['compound_sha256'] = cif_hash, compound_hash
            changed += 1
    print('拟补齐 pending 指纹：', changed)
    if execute and changed:
        backup = table.with_name(table.stem + '_before_stamp_' + datetime.now().strftime('%Y%m%d_%H%M%S_%f') + '.csv')
        shutil.copy2(table, backup)
        tmp = table.with_suffix('.csv.tmp')
        with tmp.open('w', encoding='utf-8-sig', newline='') as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS)
            writer.writeheader(); writer.writerows(rows)
        tmp.replace(table)
        print('原表备份：', backup)
    return changed


def confirmed(table: Path, card_dir: Path):
    """检查化合物索引/标签，避免整卡重提后旧索引指向其他化合物。"""
    cards = _cards(card_dir)
    with Path(table).open(encoding='utf-8-sig', newline='') as handle:
        reader = csv.DictReader(handle)
        if not set(FIELDS) <= set(reader.fieldnames or []):
            raise ValueError('人工关系表缺少列')
        rows = list(reader)
    valid = []
    for row in rows:
        if row['review_status'] != 'confirmed':
            continue
        doi, key = row['doi'].casefold(), row['compound_key']
        if not row['evidence'].strip() or not key.startswith(doi + '#compound[') or not key.endswith(']'):
            raise ValueError(f'人工确认缺少依据或 compound_key 无效：{row}')
        try:
            index = int(key.rsplit('[', 1)[1][:-1])
        except ValueError as exc:
            raise ValueError(f'化合物索引非法：{key}') from exc
        compounds = cards.get(doi, [])
        if index >= len(compounds) or index < 0 or str(compounds[index].get('compound_label') or '') != row['compound_label']:
            raise ValueError(f'文献 card 化合物顺序/标签变化，请重新核验：{key}')
        source = Path(row['cif_path'])
        source = source if source.is_absolute() else ROOT / source
        if (not source.is_file() or not row['cif_sha256'] or _sha(source) != row['cif_sha256']
                or not row['compound_sha256'] or _compound_sha(compounds[index]) != row['compound_sha256']):
            raise ValueError(f'CIF 或化合物内容改变，确认已失效：{key} / {source}')
        valid.append(row)
    return valid


def sync_overrides(table: Path, card_dir: Path, doi_links: Path, overrides: Path, *, execute=False):
    """只追加确认且已生成结构 card、DOI 映射已就绪的关系；保留既有审核行。"""
    valid = confirmed(table, card_dir)
    with Path(doi_links).open(encoding='utf-8-sig', newline='') as handle:
        links = {r['cif_card']: r['doi'].casefold() for r in csv.DictReader(handle)}
    additions = []
    for row in valid:
        name = row['cif_card']
        if Path(name).name != name or not (ROOT / 'rare_earth_cluster_skill/cif_card' / name).is_file() or links.get(name) != row['doi'].casefold():
            raise ValueError(f'CIF card 缺失或 DOI 链接不一致：{name} / {row["doi"]}')
        additions.append({'compound_key': row['compound_key'], 'cif_card': name,
                          'decision': 'confirmed: ' + row['evidence'].strip()})
    existing = []
    overrides = Path(overrides)
    if overrides.exists():
        with overrides.open(encoding='utf-8-sig', newline='') as handle:
            reader = csv.DictReader(handle)
            if not {'compound_key', 'cif_card', 'decision'} <= set(reader.fieldnames or []):
                raise ValueError('现有 override 表列不符')
            existing = list(reader)
    pairs = {(r['compound_key'], r['cif_card']) for r in existing}
    new = []
    for row in additions:
        pair = (row['compound_key'], row['cif_card'])
        if pair not in pairs:
            new.append(row)
            pairs.add(pair)
    print(f'确认关系 {len(valid)}；现有 {len(existing)}；拟追加 {len(new)}')
    if execute and new:
        overrides.parent.mkdir(parents=True, exist_ok=True)
        if overrides.exists():
            backup = overrides.with_name(overrides.stem + '_before_sync_' + datetime.now().strftime('%Y%m%d_%H%M%S_%f') + '.csv')
            shutil.copy2(overrides, backup)
            print('旧人工映射备份：', backup)
        tmp = overrides.with_suffix('.csv.tmp')
        fields = list(dict.fromkeys(['compound_key', 'cif_card', 'decision'] + list(existing[0]) if existing else ['compound_key', 'cif_card', 'decision']))
        with tmp.open('w', encoding='utf-8-sig', newline='') as handle:
            writer = csv.DictWriter(handle, fieldnames=fields, extrasaction='ignore')
            writer.writeheader(); writer.writerows(existing + new)
        tmp.replace(overrides)
    return new


def stage_confirmed_cifs(table: Path, card_dir: Path, destination: Path, *, execute=False):
    """将已核对 CIF 安全复制至标准 cifs/；相同文件跳过，不覆盖不同内容。"""
    planned = {}
    for row in confirmed(table, card_dir):
        source = Path(row['cif_path'])
        source = source if source.is_absolute() else ROOT / source
        if not source.is_file() or source.suffix.lower() != '.cif':
            raise FileNotFoundError(source)
        target = Path(destination) / source.name
        if target in planned and planned[target] != source.resolve():
            raise ValueError(f'同名 CIF 来源冲突：{target}')
        planned[target] = source.resolve()
    for target, source in sorted(planned.items()):
        if target.exists():
            if hashlib.sha256(source.read_bytes()).digest() != hashlib.sha256(target.read_bytes()).digest():
                raise FileExistsError(f'标准目录同名不同内容，未覆盖：{target}')
            print('已有相同 CIF：', target)
        elif execute:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            print('复制已确认 CIF：', source, '->', target)
        else:
            print('拟复制：', source, '->', target)
    return len(planned)
