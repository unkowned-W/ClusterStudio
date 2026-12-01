"""Review-only formula hints and explicit DOI-scoped CIF-to-compound choices."""
import csv
import json
import os
import re
import tempfile
from collections import Counter
from pathlib import Path

from scripts.ledger_review.review_decisions import review_id

ROOT = Path(__file__).resolve().parent.parent
REPORT = ROOT / 'data/list/ledger_review/ledger_review.csv'
CARDS = ROOT / 'rare_earth_cluster_skill'
LINKS = ROOT / 'data/list/ledger_review/doi_cif_card_links.csv'
OVERRIDES = ROOT / 'data/list/ledger_review/compound_structure_overrides.csv'
RARE = set('Sc Y La Ce Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu'.split())
METALS = RARE | set('Li Na K Rb Cs Fr Be Mg Ca Sr Ba Ra Al Ga In Tl Sn Pb Bi Zn Cd Hg Cu Ag Au Fe Co Ni Mn Cr V Ti Zr Hf Nb Ta Mo W Ru Rh Pd Os Ir Pt Re Tc'.split())
TOKENS = re.compile(r'([A-Z][a-z]?)(\d*(?:\.\d+)?)')


def read(path):
    if not path.is_file():
        return []
    with path.open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream))


def formula_metals(formula):
    """Count explicit element tokens only; uncertain formula text never forces a link."""
    result = Counter()
    for element, number in TOKENS.findall(str(formula or '')):
        if element in METALS:
            result[element] += float(number) if number else 1.0
    return dict(result)


def identity(review):
    current = next((r for r in read(REPORT) if r.get('review_id') == review and
                    review_id(r) == review and r.get('reason') == 'cif_card_without_compound_match'), None)
    if current is None:
        raise ValueError('待匹配记录已变化，请重新生成异常列表')
    name = Path(current['cif_card']).name
    if current['cif_card'] != 'cif_card/' + name or not name.endswith('.json'):
        raise ValueError('CIF card 路径无效')
    links = [r for r in read(LINKS) if r.get('cif_card') == name]
    if len(links) != 1 or links[0].get('doi', '').casefold() != current['doi'].casefold():
        raise ValueError('DOI 映射已变化，请重新生成异常列表')
    cif = json.loads((CARDS / 'cif_card' / name).read_text(encoding='utf-8-sig'))
    return current, name, cif


def options(review):
    row, name, cif = identity(review)
    doi = row['doi']
    article_paths = [p for p in (CARDS / 'document_card').glob('*.json')
                     if p.is_file()]
    articles = [json.loads(p.read_text(encoding='utf-8-sig')) for p in article_paths]
    articles = [a for a in articles if str(a.get('doi') or '').casefold() == doi.casefold()]
    if len(articles) != 1:
        raise ValueError('该 DOI 没有唯一的正文 card')
    article = articles[0]
    linked = [(r['cif_card'], r['doi'].casefold()) for r in read(LINKS)]
    cards = []
    for filename, mapped_doi in linked:
        if mapped_doi != doi.casefold() or Path(filename).name != filename:
            continue
        p = CARDS / 'cif_card' / filename
        if p.is_file():
            cards.append((filename, json.loads(p.read_text(encoding='utf-8-sig'))))
    overrides = read(OVERRIDES)
    used = {r.get('compound_key') for r in overrides if r.get('cif_card') == name}
    cif_metal = formula_metals(cif.get('formula_moiety'))
    compounds = []
    for i, compound in enumerate(article.get('list_of_rare_earth_compounds') or []):
        key = f'{doi}#compound[{i}]'
        nums = {str(x).casefold() for x in compound.get('ccdc_numbers') or []}
        refs = {str(x).casefold() for x in compound.get('ccdc_refcodes') or []}
        exact = any((str(c.get('ccdc_number') or '').casefold() in nums and nums) or
                    (str(c.get('refcode') or '').casefold() in refs and refs)
                    for filename, c in cards if filename != name)
        assigned = any(r.get('compound_key') == key for r in overrides)
        if (exact or assigned) and key not in used:
            continue
        metals = formula_metals(compound.get('formula'))
        if cif_metal and metals and cif_metal == metals:
            rank, hint = 2, '金属元素及数量一致（仅供核对）'
        elif cif_metal and metals and set(cif_metal) == set(metals):
            rank, hint = 1, '金属元素一致、数量不同（需核对化学式）'
        else:
            rank, hint = 0, '无法据化学式推荐'
        compounds.append({'compound_key': key, 'compound_label': compound.get('compound_label') or '',
                          'compound_name': compound.get('compound_name') or '', 'formula': compound.get('formula') or '',
                          'metals': metals, 'rank': rank, 'hint': hint, 'selected': key in used})
    compounds.sort(key=lambda c: (-c['rank'], c['compound_label'], c['compound_key']))
    return {'review_id': review, 'doi': doi, 'cif_card': name,
            'cif': {'formula_moiety': cif.get('formula_moiety') or '',
                    'ccdc_number': cif.get('ccdc_number') or row.get('ccdc_number') or '',
                    'refcode': cif.get('refcode') or row.get('refcode') or '', 'metals': cif_metal},
            'compounds': compounds}


def choose(payload):
    if not isinstance(payload, dict):
        raise ValueError('请选择一条待匹配记录')
    data = options(str(payload.get('review_id') or ''))
    key = payload.get('compound_key')
    if not isinstance(key, str) or key not in {c['compound_key'] for c in data['compounds']}:
        raise ValueError('所选化合物不在当前未匹配列表中，请刷新后重试')
    if not payload.get('confirmed') is True:
        raise ValueError('请人工核对化学式并确认匹配')
    name = data['cif_card']
    rows = read(OVERRIDES)
    if any(r.get('cif_card') == name and r.get('compound_key') != key for r in rows):
        raise ValueError('此 CIF card 已有其他人工匹配；共享结构请单独审核')
    if any(r.get('compound_key') == key and r.get('cif_card') == name for r in rows):
        return {'saved': True, 'already_exists': True}
    rows.append({'compound_key': key, 'cif_card': name, 'decision': 'manual_formula_review'})
    OVERRIDES.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile('w', encoding='utf-8-sig', newline='', dir=OVERRIDES.parent, delete=False) as stream:
            temporary = Path(stream.name)
            writer = csv.DictWriter(stream, fieldnames=['compound_key', 'cif_card', 'decision'])
            writer.writeheader()
            writer.writerows(rows)
        os.replace(temporary, OVERRIDES)
    finally:
        if temporary and temporary.exists():
            temporary.unlink()
    return {'saved': True, 'compound_key': key, 'cif_card': name,
            'message': '人工匹配已保存；请重新生成异常列表以应用到总账'}