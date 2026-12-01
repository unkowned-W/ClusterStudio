"""Build a DOI-centered local inventory; never modify source files."""
from __future__ import annotations
import csv
import json
import re
from collections import defaultdict, Counter
from pathlib import Path

try:
    from .merge_structures import _excluded
except ImportError:
    from merge_structures import _excluded

ROOT = Path(__file__).resolve().parent.parent
DOI_FIELDS = ['doi','ledger_rows','pdf','md','article_card','card_ccdc','cif','cif_card','cif_without_card','card_number_without_cif','cif_without_structure_card','status','notes']
UNLINKED_FIELDS = ['file_type','path','identifier','reason','candidates']


def norm(doi):
    return re.sub(r'[^a-z0-9.\-]+','_',str(doi).strip().lower()).strip('._')


def num(value):
    value = str(value or '').strip()
    return value[:-2] if value.endswith('.0') else value


def read_csv(path):
    if not path or not Path(path).is_file(): return []
    with Path(path).open(encoding='utf-8-sig',newline='') as f: return list(csv.DictReader(f))


def inventory(ledger, pdf_dirs, md_dirs, article_dirs, cif_dirs, structure_dirs, bridge_csvs=(), excluded_csv=None):
    """Return per-DOI rows and unresolved files. Only direct or unambiguous links are accepted."""
    excluded = _excluded(Path(excluded_csv)) if excluded_csv else set()
    rows = read_csv(ledger)
    if rows and not {'doi','ccdc_number','refcode'} <= set(rows[0]):
        raise ValueError('Ledger must include doi, ccdc_number, refcode')
    ledger_by_num, ledger_by_ref = defaultdict(set), defaultdict(set)
    data = defaultdict(lambda: {'pdf':set(),'md':set(),'article_card':set(),'card_ccdc':set(),
                                'cif':set(),'cif_card':set(),'ledger_rows':0,'notes':set()})
    for row in rows:
        doi=str(row.get('doi') or '').strip().lower(); n=num(row.get('ccdc_number')); ref=str(row.get('refcode') or '').strip().upper()
        if not doi or doi in excluded: continue
        data[doi]['ledger_rows']+=1
        if n: ledger_by_num[n].add(doi)
        if ref: ledger_by_ref[ref].add(doi)
    unresolved=[]
    def orphan(kind,path,identifier,reason,candidates=()):
        unresolved.append(dict(file_type=kind,path=str(path),identifier=identifier,reason=reason,candidates='|'.join(sorted(candidates))))
    article_by_num, article_by_ref = defaultdict(set), defaultdict(set)
    for folder in article_dirs:
        for path in sorted(Path(folder).glob('*.json')):
            try:
                card=json.loads(path.read_text(encoding='utf-8-sig'));doi=str(card['doi']).strip().lower()
                if not doi.startswith('10.'): raise ValueError('missing DOI')
            except (ValueError,KeyError,TypeError) as exc:
                orphan('article_card',path,'','invalid_json_or_doi: '+str(exc));continue
            if doi in excluded: continue
            data[doi]['article_card'].add(str(path))
            for c in card.get('list_of_rare_earth_compounds') or []:
                if not isinstance(c,dict):continue
                for x in c.get('ccdc_numbers') or []:
                    n=num(x)
                    if n:article_by_num[n].add(doi);data[doi]['card_ccdc'].add(n)
                for ref in c.get('ccdc_refcodes') or []:
                    if ref:article_by_ref[str(ref).upper()].add(doi)
    # External mapping tables are additional evidence, not a reason to rewrite cards or ledger.
    bridge_by_path=defaultdict(set)
    for table in bridge_csvs:
        for row in read_csv(table):
            doi=str(row.get('doi') or '').strip().lower()
            if not doi or doi in excluded:continue
            n=num(row.get('ccdc_number'));ref=str(row.get('refcode') or '').strip().upper()
            if n: ledger_by_num[n].add(doi)
            if ref: ledger_by_ref[ref].add(doi)
            if row.get('cif_path'):bridge_by_path[Path(row['cif_path']).name.lower()].add(doi)
    # Exact filename stem only: SI files do not count as main-text MD/PDF.
    doi_by_stem=defaultdict(set)
    for doi in data:doi_by_stem[norm(doi)].add(doi)
    excluded_stems = {norm(doi) for doi in excluded}
    for kind, folders, ext in [('pdf',pdf_dirs,'.pdf'),('md',md_dirs,'.md')]:
        for folder in folders:
            for path in sorted(Path(folder).glob('*'+ext)):
                if not path.stat().st_size:continue
                if path.stem.lower() in excluded_stems:continue
                matches=doi_by_stem.get(path.stem.lower(),set())
                if len(matches)==1:data[next(iter(matches))][kind].add(str(path))
                else:orphan(kind,path,path.stem,'no_exact_doi_match' if not matches else 'ambiguous_doi',matches)
    cif_by_num=defaultdict(set); cif_files={}
    for folder in cif_dirs:
        for path in sorted(Path(folder).glob('*.cif')):
            if not path.stat().st_size:orphan('cif',path,'','empty_file');continue
            key=str(path);cif_files.setdefault(path.name.lower(),set()).add(key)
            match=re.match(r'^(\d{5,8})(?:_|$)',path.stem)
            number=match[1] if match else ''
            if not number:
                text=path.read_text(encoding='utf-8-sig',errors='replace')
                found=set(re.findall(r'(?im)^\s*_database_code_depnum_ccdc(?:_archive)?\s+(?:[\'\"]?CCDC\s*)?(\d{5,8})\b',text))
                if len(found)==1:number=next(iter(found))
            if number:cif_by_num[number].add(key)
            refs=set(re.findall(r'(?im)^\s*data_([A-Z]{6}\d{0,2})\s*$',path.read_text(encoding='utf-8-sig',errors='replace')))
            candidates=(ledger_by_num[number]|article_by_num[number]) if number else set()
            if len(candidates)>1 and len(refs)==1:
                ref=next(iter(refs));by_ref=ledger_by_ref[ref]|article_by_ref[ref]
                if len(candidates & by_ref)==1:candidates &= by_ref
            if not candidates and len(refs)==1:
                ref=next(iter(refs));candidates=ledger_by_ref[ref]|article_by_ref[ref]
            if not candidates:candidates=bridge_by_path.get(path.name.lower(),set())
            if not candidates:
                stem=path.stem.lower();matched={doi for key,dois in doi_by_stem.items() if stem==key or stem.startswith(key+'_') or stem.startswith(key+'-') for doi in dois}
                candidates=matched
            if len(candidates)==1:data[next(iter(candidates))]['cif'].add(key)
            else:orphan('cif',path,number or path.stem,'no_reliable_doi' if not candidates else 'ambiguous_doi',candidates)
    for folder in structure_dirs:
        for path in sorted(Path(folder).glob('*.json')):
            try:card=json.loads(path.read_text(encoding='utf-8-sig'))
            except ValueError as exc:orphan('cif_card',path,'','invalid_json: '+str(exc));continue
            if not isinstance(card,dict):orphan('cif_card',path,'','invalid_json_root');continue
            number=num(card.get('ccdc_number'));ref=str(card.get('refcode') or '').upper()
            declared={str(d).strip().lower() for d in card.get('dois') or [] if str(d).strip()}
            declared -= excluded
            if card.get('dois') and not declared:continue
            candidates=declared or ledger_by_num[number] or article_by_num[number] or ledger_by_ref[ref] or article_by_ref[ref]
            if len(candidates)!=1:orphan('cif_card',path,number or ref,'no_reliable_doi' if not candidates else 'ambiguous_doi',candidates);continue
            doi=next(iter(candidates));data[doi]['cif_card'].add(str(path))
            source=Path(str(card.get('source_cif') or '')).name.lower()
            source_matches=cif_files.get(source,set()) if source else set()
            if source_matches:
                data[doi]['cif'].update(source_matches)
            elif number and cif_by_num[number]:
                data[doi]['cif'].update(cif_by_num[number])
            elif source:
                data[doi]['notes'].add('cif_card_source_file_missing')
    result=[]
    for doi,record in sorted(data.items()):
        numbered=record['card_ccdc'];missing_nums=sorted(n for n in numbered if not cif_by_num[n])
        # This reports gaps only when there is direct evidence; no CIF is not mandatory for all papers.
        flags=[]
        if not record['article_card']:flags.append('missing_article_card')
        if not record['pdf']:flags.append('missing_pdf')
        if not record['md']:flags.append('missing_md')
        if missing_nums:flags.append('card_number_without_cif')
        if record['cif'] and not record['cif_card']:flags.append('cif_without_structure_card')
        if record['cif_card'] and not record['cif']:flags.append('structure_card_without_cif')
        result.append(dict(doi=doi,ledger_rows=record['ledger_rows'],pdf='|'.join(sorted(record['pdf'])),md='|'.join(sorted(record['md'])),
                           article_card='|'.join(sorted(record['article_card'])),card_ccdc='|'.join(sorted(numbered)),
                           cif='|'.join(sorted(record['cif'])),cif_card='|'.join(sorted(record['cif_card'])),
                           cif_without_card='yes' if record['cif'] and not record['article_card'] else '',
                           card_number_without_cif='|'.join(missing_nums),
                           cif_without_structure_card='yes' if record['cif'] and not record['cif_card'] else '',
                           status='|'.join(flags) or 'linked',notes='|'.join(sorted(record['notes']))))
    return result,unresolved


def write_reports(rows,unresolved,out):
    out=Path(out);out.mkdir(parents=True,exist_ok=True)
    for name,items,fields in [('local_linkage.csv',rows,DOI_FIELDS),('unlinked_local_files.csv',unresolved,UNLINKED_FIELDS)]:
        with (out/name).open('w',encoding='utf-8-sig',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=fields);writer.writeheader();writer.writerows(items)
    return out/'local_linkage.csv',out/'unlinked_local_files.csv'
