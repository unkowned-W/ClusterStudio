#!/usr/bin/env python3
"""Enrich the provenance ledger with searchable, compound-level card fields.

Reads the project card corpus and creates provenance plus compound-level rows.
Re-running rebuilds the index atomically without modifying source cards.
"""
import argparse
import csv
import json
import os
import re
import tempfile
import sys
from collections import Counter, defaultdict
from pathlib import Path
try:
    from scripts.merge_structures import _excluded
except ImportError:  # Direct script invocation
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from scripts.merge_structures import _excluded

try:
    from .review_decisions import load as load_decisions, review_id
except ImportError:  # Direct script invocation
    from review_decisions import load as load_decisions, review_id

PROJECT = Path(__file__).resolve().parents[2]
ROOT = PROJECT / 'rare_earth_cluster_skill'
PROCESS = PROJECT / 'data/list/ledger_review'
LEDGER = ROOT / 'reference' / 'cluster_ledger.csv'
DOI_LINKS = PROCESS / 'doi_cif_card_links.csv'
AMBIGUITIES = ROOT / 'reference' / 'compound_structure_review.csv'
REVIEW_CANDIDATES = PROCESS / 'compound_structure_review.csv'
REVIEW = PROCESS / 'ledger_review.csv'
KNOWN_EXCEPTIONS = PROCESS / 'reviewed_no_csd_entry.csv'
OVERRIDES = PROCESS / 'compound_structure_overrides.csv'
REVIEW_FIELDS = ['compound_key', 'doi', 'compound_label', 'reason', 'identifier', 'ccdc_number', 'refcode', 'candidate_cif_cards']
AUDIT_FIELDS = ['review_id', 'human_decision', 'human_note', 'review_status', 'reason', 'doi', 'compound_key', 'compound_label', 'ccdc_number', 'refcode',
                'cif_card', 'candidate_cif_cards', 'details', 'suggested_action']
BASE = ['record_type','source_doi','review_doi','card_id','compound_label','nuclearity','ccdc_number','refcode','source_path','sample_path','match_basis','status','notes']
EXTRA = [
    'local_card_path','compound_index','compound_key','linked_compound_keys','match_cardinality','candidate_cif_cards','candidate_compound_keys',
    'structure_availability','structure_gap_reason','human_review_decisions','human_review_notes',
    'title','formula','metal_composition','rare_earth_elements','other_metal_elements','all_metal_elements',
    'dimensionality','structural_family','structure_description','structure_terms',
    'reagent_names','reagent_formulas','ligand_reagent_names','ligand_basis','solvents','temperature','time','ph',
    'vessel_or_method','synthesis_procedure','workup_and_crystallization','yield',
    'synthesis_in_main_text','si_used','property_types','property_summary',
    'linked_structure_refcodes','linked_structure_ccdc_numbers','linked_structure_statuses',
    'crystal_system','space_group_hm','formula_moiety','atom_sites_available','bond_table_available',
    'metal_framework_topology','metal_framework_shape','geometry_basis','candidate_motif_status',
    'candidate_motif_nuclearity_basis','candidate_modules','candidate_module_compositions','interpretation_limit',
    'review_category','review_claim','review_scope','review_conditions','review_caveats','review_basis',
]
FIELDS = BASE + EXTRA
STRUCT_TERMS = ('wheel','ring','cage','barrel','tube','tubular','sphere','spherical','shell','core–shell',
                'core-shell','cube','cubane','disc','disk','triangle','tetrahedron','dumbbell','star-of-david',
                'nanocapsule','polyhedron','icosahedron','prism','keplerate','chain','framework')


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':')) if value is not None else ''


def text(value):
    if value is None:
        return ''
    if isinstance(value, bool):
        return str(value).lower()
    return str(value)


def unique(values):
    return list(dict.fromkeys(str(v) for v in values if v is not None and str(v).strip()))


def terms(value):
    s = (value or '').casefold()
    return [t for t in STRUCT_TERMS if re.search(r'(?<![a-z])' + re.escape(t) + r'(?![a-z])', s)]


def ligand_names(reagents):
    # This is a source role tag, not a chemical entity recognizer.
    selected = [r.get('name') for r in reagents if isinstance(r, dict) and
                'ligand' in str(r.get('role') or '').casefold()]
    return unique(selected)


def read_cards(dirname, excluded_names=()):
    excluded = _excluded(PROJECT / 'data/list/excluded_dois.csv')
    for path in sorted((ROOT / dirname).glob('*.json')):
        if dirname == 'cif_card' and path.name in excluded_names:
            continue
        card = json.loads(path.read_text(encoding='utf-8'))
        if dirname == 'document_card' and str(card.get('doi') or '').strip().casefold() in excluded:
            continue
        if dirname == 'cif_card':
            dois = {str(d).strip().casefold() for d in [card.get('doi'), *(card.get('dois') or [])] if str(d or '').strip()}
            if dois and dois <= excluded:
                continue
        yield path, card


def read_doi_links():
    by_card = {}
    audit = []
    if not DOI_LINKS.is_file():
        audit.append(dict(reason='doi_link_table_missing', details=f'Missing {DOI_LINKS}; sync DOI links first'))
        return by_card, audit
    with DOI_LINKS.open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream)
        if not {'doi', 'cif_card'} <= set(reader.fieldnames or ()):
            audit.append(dict(reason='invalid_doi_link_table', details='DOI link table requires doi,cif_card columns'))
            return by_card, audit
        for row in reader:
            doi, name = (row['doi'] or '').strip().casefold(), (row['cif_card'] or '').strip()
            if not name or Path(name).name != name:
                audit.append(dict(reason='invalid_doi_link', doi=doi, cif_card=name, details='Invalid CIF card filename'))
                continue
            if not doi.startswith('10.'):
                audit.append(dict(reason='invalid_doi_link', doi=doi, cif_card=name, details='Missing or invalid DOI'))
                continue
            if name in by_card:
                audit.append(dict(reason='duplicate_doi_link', doi=doi, cif_card=name, details=f'Previous DOI: {by_card[name]}; neither trusted'))
                by_card[name] = ''
                continue
            by_card[name] = doi
    return by_card, audit


def read_overrides(valid_keys, doi_links, audit):
    """Explicit human-reviewed compound-to-CIF choices; repeated keys allow variants."""
    selected = defaultdict(list)
    if not OVERRIDES.is_file():
        return selected
    with OVERRIDES.open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream)
        if not {'compound_key', 'cif_card', 'decision'} <= set(reader.fieldnames or ()):
            raise ValueError('Override table requires compound_key,cif_card,decision')
        seen = set()
        for row in reader:
            cid, name, decision = (row[col].strip() for col in ('compound_key', 'cif_card', 'decision'))
            pair = (cid, name)
            if (not cid or cid not in valid_keys or not decision or pair in seen or
                    Path(name).name != name or not doi_links.get(name) or
                    doi_links[name] != valid_keys[cid].casefold()):
                audit.append(dict(reason='invalid_compound_override', compound_key=cid,
                                  cif_card=name, details=f'Invalid, duplicate, unresolved or cross-DOI override: {row}'))
                continue
            seen.add(pair)
            selected[cid].append(name)
    return selected


def read_known_exceptions():
    if not KNOWN_EXCEPTIONS.is_file():
        return set()
    with KNOWN_EXCEPTIONS.open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream)
        if not {'compound_key', 'ccdc_number'} <= set(reader.fieldnames or ()):
            raise ValueError('Reviewed exceptions require compound_key,ccdc_number columns')
        return {(row['compound_key'].strip(), row['ccdc_number'].strip()) for row in reader}


def audit_action(reason):
    return {
        'reported_ccdc_without_local_cif': 'Check article/SI identifier and local CIF; if CSD has no entry, record the exact reviewed exception.',
        'reported_refcode_without_local_cif': 'Check article/SI refcode and local CIF; correct source or record a reviewed exception.',
        'cif_card_without_doi_link': 'Reconcile CIF card with article DOI in the file-level linkage, then sync DOI links.',
        'cif_doi_without_article_card': 'Confirm article eligibility and whether its synthesis card should exist; otherwise remove the extraneous CIF card.',
        'cif_card_doi_disagrees_with_link': 'Compare CIF deposition DOI against article and file-level mapping; correct the source mapping.',
        'cif_card_without_compound_match': 'Compare CCDC/refcode with article compound labels; fix the card or document an intentional exception.',
        'multiple_cif_cards_for_identifier': 'Check refcodes and variants; make a reviewed compound-to-CIF override if appropriate.',
        'multiple_compounds_for_cif_card': 'Check whether structures are shared or identifiers are conflated; record reviewed overrides.',
    }.get(reason, 'Repair source card, DOI mapping, or override and rebuild the ledger.')


def local(path):
    return path.relative_to(ROOT).as_posix()


def key(doi, index):
    return f'{doi}#compound[{index}]'


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--check', action='store_true', help='Validate relationships and print coverage without writing')
    ap.add_argument('--review-only', action='store_true', help='Write anomaly reports without publishing the ledger (default)')
    ap.add_argument('--require-reviewed', action='store_true', help='Refuse publication while anomalies lack final human decisions')
    ap.add_argument('--allow-unreviewed', action='store_true', help='Legacy explicit override: publish even with unresolved anomalies')
    args = ap.parse_args()
    if sum((args.review_only, args.require_reviewed, args.allow_unreviewed)) > 1:
        ap.error('Choose only one review/publication mode')
    decisions = load_decisions(REVIEW.parent / 'ledger_review_decisions.csv')
    excluded_dois = _excluded(PROJECT / 'data/list/excluded_dois.csv')
    all_doi_links, link_audit = read_doi_links()
    excluded_names = {name for name, doi in all_doi_links.items() if doi in excluded_dois}
    doi_links = {name: doi for name, doi in all_doi_links.items() if name not in excluded_names}
    audit = [row for row in link_audit if row.get('doi') not in excluded_dois]
    preserved = []
    for kind, dirname in [('synthesis_card', 'document_card'),
                          ('structure_card', 'cif_card'),
                          ('review_card', 'review_card')]:
        for path, card in read_cards(dirname, excluded_names):
            row = {k: '' for k in FIELDS}
            row.update(record_type=kind, local_card_path=local(path),
                       source_path=local(path), status='indexed')
            if kind == 'synthesis_card':
                row['source_doi'] = text(card.get('doi'))
            elif kind == 'structure_card':
                row['ccdc_number'] = text(card.get('ccdc_number'))
                row['refcode'] = text(card.get('refcode'))
                dois = unique(card.get('dois') or [])
                row['source_doi'] = text(card.get('doi')) or (dois[0] if len(dois) == 1 else '')
            else:
                row['card_id'] = path.stem
                row['review_doi'] = text(card.get('doi'))
            preserved.append(row)
    original_count = len(preserved)
    synth_cards = list(read_cards('document_card'))
    synth_by_doi = {card['doi']: path for path, card in synth_cards}
    if len(synth_by_doi) != len(synth_cards):
        raise ValueError('Duplicate DOI across synthesis cards; compound keys would collide')
    structures = list(read_cards('cif_card', excluded_names))
    actual = {path.name for path, _ in structures}
    for name in sorted(actual - set(doi_links)):
        audit.append(dict(reason='cif_card_without_doi_link', cif_card=f'cif_card/{name}', details='CIF card absent from DOI mapping'))
        doi_links[name] = ''
    for name in sorted(set(doi_links) - actual):
        audit.append(dict(reason='doi_link_without_cif_card', doi=doi_links[name], cif_card=f'cif_card/{name}', details='DOI mapping refers to missing CIF card'))
    article_dois = {card['doi'].casefold() for _, card in synth_cards}
    valid_keys = {key(card['doi'], i): card['doi'] for _, card in synth_cards
                  for i, _ in enumerate(card.get('list_of_rare_earth_compounds') or [])}
    overrides = read_overrides(valid_keys, doi_links, audit)
    known_exceptions = read_known_exceptions()
    by_ccdc, by_refcode = defaultdict(list), defaultdict(list)
    for path, card in structures:
        primary_doi = doi_links[path.name]
        if not primary_doi:
            continue
        # DOI ???????????????? CIF card ?????? DOI?
        # ?? DOI ???????? CCDC/refcode ????????? DOI ??????
        stated_dois = {doi.strip().casefold() for doi in card.get('dois') or []
                       if isinstance(doi, str) and doi.strip().casefold().startswith('10.')}
        for doi in ({primary_doi} | stated_dois) & article_dois:
            if card.get('ccdc_number'):
                by_ccdc[(doi, str(card['ccdc_number']).casefold())].append((path, card))
            if card.get('refcode'):
                by_refcode[(doi, str(card['refcode']).casefold())].append((path, card))
    review = []
    for path, card in structures:
        doi = doi_links[path.name]
        if doi and doi not in article_dois:
            audit.append(dict(reason='cif_doi_without_article_card', doi=doi, cif_card=local(path), ccdc_number=text(card.get('ccdc_number')), refcode=text(card.get('refcode')), details='DOI has no local article card; review assignment/eligibility'))
        stated = unique([card.get('doi')] + (card.get('dois') or []))
        stated = [value.casefold() for value in stated if value.startswith('10.')]
        if doi and stated and doi not in stated:
            audit.append(dict(reason='cif_card_doi_disagrees_with_link', doi=doi, cif_card=local(path), details=f'CIF card DOI(s): {compact(stated)}'))
    structures_by_path = {local(path): card for path, card in structures}
    structure_files = {path.name: (path, card) for path, card in structures}
    candidates_by_key = {}
    card_to_compounds = defaultdict(set)
    compound_rows = []
    by_key = {}
    for path, card in synth_cards:
        for i, compound in enumerate(card.get('list_of_rare_earth_compounds') or []):
            material = compound.get('material_class') or {}
            synth = compound.get('synthesis') or {}
            reagents = [v for v in synth.get('reagents') or [] if isinstance(v, dict)]
            props = compound.get('properties') or {}
            cid = key(card['doi'], i)
            ccdc = unique(compound.get('ccdc_numbers') or [])
            refcodes = unique(compound.get('ccdc_refcodes') or [])
            matched = {}
            candidate_paths = set()
            if cid in overrides:
                for name in overrides[cid]:
                    sp, sc = structure_files[name]
                    matched[local(sp)] = (sp, sc)
            else:
                for kind, identifiers, lookup in [('ccdc', ccdc, by_ccdc), ('refcode', refcodes, by_refcode)]:
                    for x in identifiers:
                        candidates = lookup.get((card['doi'].casefold(), x.casefold()), [])
                        if len(candidates) > 1:
                            # A companion exact identifier may distinguish same-number CIF variants.
                            narrowed = [(sp, sc) for sp, sc in candidates if
                                        (str(sc.get('refcode') or '').casefold() in {v.casefold() for v in refcodes}
                                         if kind == 'ccdc' else
                                         str(sc.get('ccdc_number') or '').casefold() in {v.casefold() for v in ccdc})]
                            if len(narrowed) == 1:
                                candidates = narrowed
                        if len(candidates) > 1:
                            candidate = dict(compound_key=cid, doi=card['doi'], compound_label=text(compound.get('compound_label')),
                                             reason='multiple_cif_cards_for_identifier', identifier=f'{kind}:{x}',
                                             ccdc_number=compact(ccdc), refcode=compact(refcodes),
                                             candidate_cif_cards='|'.join(sorted(local(sp) for sp, _ in candidates)))
                            candidate_paths.update(local(sp) for sp, _ in candidates)
                            prior = decisions.get(review_id(candidate))
                            if prior and prior['decision'] in {'keep_as_is', 'accepted_shared_link'} and prior['note'].strip():
                                for sp, sc in candidates:
                                    matched[local(sp)] = (sp, sc)
                            review.append(candidate)
                            continue
                        for sp, sc in candidates:
                            matched[local(sp)] = (sp, sc)
            candidates_by_key[cid] = matched
            candidate_paths.update(matched)
            for path_key in matched:
                card_to_compounds[path_key].add(cid)
            re = unique(material.get('rare_earth_elements') or [])
            other = unique(material.get('other_metal_elements') or [])
            family = text(material.get('structural_family'))
            desc = text(compound.get('structure_description'))
            row = {k: '' for k in FIELDS}
            row.update(record_type='compound_card', source_doi=card['doi'], compound_label=text(compound.get('compound_label')),
                       nuclearity=text(material.get('nuclearity')), ccdc_number=compact(ccdc), refcode=compact(refcodes),
                       source_path='', sample_path=local(path), local_card_path=local(path),
                       match_basis='compound index in synthesis card', status='indexed',
                       structure_availability='matched_local_cif_card' if matched else 'no_local_cif_match',
                       structure_gap_reason='' if matched else ('No DOI-scoped exact local structure-card match; external CIF availability not assessed.' if ccdc or refcodes else 'No reported CCDC number/refcode; local CIF match not attempted.'),
                       compound_index=str(i), compound_key=cid, title=text(card.get('title')),
                       formula=text(compound.get('formula')), metal_composition=text(material.get('metal_composition')),
                       rare_earth_elements=compact(re), other_metal_elements=compact(other),
                       all_metal_elements=compact(unique(re+other)), dimensionality=text(material.get('dimensionality')),
                       structural_family=family, structure_description=desc,
                       structure_terms=compact(unique(terms(family+' '+desc))),
                       reagent_names=compact(unique(r.get('name') for r in reagents)),
                       reagent_formulas=compact(unique(r.get('formula') for r in reagents)),
                       ligand_reagent_names=compact(ligand_names(reagents)),
                       ligand_basis='reagent role contains ligand; empty is not evidence of absence',
                       solvents=compact(unique(synth.get('solvents') or [])),
                       temperature=text(synth.get('temperature')), time=text(synth.get('time')),
                       ph=text(synth.get('ph')), vessel_or_method=text(synth.get('vessel_or_method')),
                       synthesis_procedure=text(synth.get('procedure')),
                       workup_and_crystallization=text(synth.get('workup_and_crystallization')),
                       **{'yield': text(synth.get('yield'))},
                       synthesis_in_main_text=text(synth.get('main_text_has_explicit_synthesis')),
                       si_used=text(synth.get('si_used')),
                       property_types=compact(unique([props.get('property_type')] +
                           [x.get('property_type') for x in props.get('measurements') or [] if isinstance(x, dict)])),
                       property_summary=text(props.get('summary')),
                       linked_structure_refcodes=compact(sorted(str(sc.get('refcode')) for _, sc in matched.values() if sc.get('refcode'))),
                       linked_structure_ccdc_numbers=compact(unique(v[1].get('ccdc_number') for v in matched.values())),
                       linked_structure_statuses=compact(unique((v[1].get('candidate_structural_motifs') or {}).get('status') for v in matched.values())),
                       candidate_module_compositions=compact([m.get('metal_composition') for _,sc in matched.values()
                           for m in ((sc.get('candidate_structural_motifs') or {}).get('modules') or []) if isinstance(m,dict) and m.get('metal_composition')]))
            if cid in overrides:
                row['match_basis'] = 'manual compound_structure_overrides.csv within DOI'
                conflicts = []
                for _, sc in matched.values():
                    sc_number, sc_ref = str(sc.get('ccdc_number') or ''), str(sc.get('refcode') or '')
                    if ccdc and sc_number and sc_number not in ccdc:
                        conflicts.append(f'CCDC card {ccdc} vs CIF {sc_number}/{sc_ref}')
                    if refcodes and sc_ref and sc_ref.casefold() not in {v.casefold() for v in refcodes}:
                        conflicts.append(f'refcode card {refcodes} vs CIF {sc_ref}')
                if conflicts:
                    row['notes'] = 'Manual link retained; source identifiers disagree: ' + '; '.join(unique(conflicts))
            compound_rows.append(row)
            by_key[cid] = row
            for number in ccdc:
                if not by_ccdc.get((card['doi'].casefold(), number.casefold())):
                    confirmed = (cid, number) in known_exceptions
                    audit.append(dict(review_status='known_exception' if confirmed else 'needs_review',
                                      reason='reported_ccdc_without_local_cif', doi=card['doi'],
                                      compound_key=cid, compound_label=row['compound_label'],
                                      ccdc_number=number, refcode=compact(refcodes),
                                      details='No exact DOI-scoped CIF card for this CCDC number; external CSD not checked by script'))
                    if confirmed and not candidate_paths:
                        row['structure_gap_reason'] = 'Reported CCDC number reviewed by project owner: no CSD entry (not independently verified by script).'
            if not ccdc and refcodes and not candidate_paths:
                audit.append(dict(reason='reported_refcode_without_local_cif', doi=card['doi'],
                                  compound_key=cid, compound_label=row['compound_label'],
                                  refcode=compact(refcodes), details='No DOI-scoped CIF card for reported refcode(s)'))

    # A decision may have been recorded against a previous review-only run.
    # Promote accepted candidate links before calculating ambiguity so the
    # decision affects the ledger, not only the audit report.
    accepted_review_ids = set()
    for item in review:
        prior = decisions.get(review_id(item))
        if not (prior and prior['decision'] in {'keep_as_is', 'accepted_shared_link'} and prior['note'].strip()):
            continue
        accepted_review_ids.add(review_id(item))
        cid = item['compound_key']
        for candidate_path in item.get('candidate_cif_cards', '').split('|'):
            if not candidate_path:
                continue
            pair = structure_files.get(Path(candidate_path).name)
            if not pair:
                continue
            path, structure = pair
            path_key = local(path)
            candidates_by_key[cid][path_key] = (path, structure)
            card_to_compounds[path_key].add(cid)

    # Sharing a CIF is valid only when every involved compound was explicitly
    # reviewed. Otherwise leave unresolved assignments in the review queue.
    for path_key, keys in sorted(card_to_compounds.items()):
        if len(keys) > 1 and not all(cid in overrides for cid in keys):
            structure = structures_by_path[path_key]
            declared = {doi.strip().casefold() for doi in structure.get('dois') or []
                        if isinstance(doi, str)}
            shared_dois = [by_key[cid]['source_doi'].casefold() for cid in keys]
            number = str(structure.get('ccdc_number') or '').casefold()
            ref = str(structure.get('refcode') or '').strip().casefold()
            # ?? DOI ??????card ?????? DOI????????
            # ????????? refcode ????????????????????
            # ? DOI ?????????????? DOI ????????
            if (len(set(shared_dois)) == len(keys) and set(shared_dois) <= declared and
                    all((number and number in {v.casefold() for v in json.loads(by_key[cid]['ccdc_number'])}) or
                        (ref and ref in {v.strip().casefold() for v in json.loads(by_key[cid]['refcode'])})
                        for cid in keys)):
                continue
            cif_refcode = str(structure.get('refcode') or '').casefold()
            explicit = {cid for cid in keys if cif_refcode and cif_refcode in
                        {v.casefold() for v in json.loads(by_key[cid]['refcode'])}}
            # An explicit refcode distinguishes a specific variant from a
            # competing CCDC-only claim; the latter still needs review.
            ambiguous = (set(keys) - explicit) if len(explicit) == 1 else set(keys)
            for cid in sorted(ambiguous):
                if cid in overrides:
                    continue
                row = by_key[cid]
                candidate = dict(compound_key=cid, doi=row['source_doi'], compound_label=row['compound_label'],
                                 reason='multiple_compounds_for_cif_card', identifier=path_key,
                                 ccdc_number=row['ccdc_number'], refcode=row['refcode'],
                                 candidate_cif_cards=path_key)
                prior = decisions.get(review_id(candidate))
                if not (prior and prior['decision'] in {'keep_as_is', 'accepted_shared_link'} and prior['note'].strip()):
                    review.append(candidate)
    # The shared-CIF pass can add a candidate after the initial matching pass.
    # Apply the same accepted-link rule here before marking compounds ambiguous.
    for item in review:
        prior = decisions.get(review_id(item))
        if not (prior and prior['decision'] in {'keep_as_is', 'accepted_shared_link'} and prior['note'].strip()):
            continue
        accepted_review_ids.add(review_id(item))
        cid = item['compound_key']
        for candidate_path in item.get('candidate_cif_cards', '').split('|'):
            pair = structure_files.get(Path(candidate_path).name)
            if not pair:
                continue
            path, structure = pair
            path_key = local(path)
            candidates_by_key[cid][path_key] = (path, structure)
            card_to_compounds[path_key].add(cid)
    ambiguous_keys = {item['compound_key'] for item in review if review_id(item) not in accepted_review_ids}
    for cid in ambiguous_keys:
        row = by_key[cid]
        candidates = set(candidates_by_key[cid])
        for item in review:
            if item['compound_key'] == cid:
                candidates.update(item['candidate_cif_cards'].split('|'))
        row['candidate_cif_cards'] = compact(sorted(candidates))
        # Keep match_cardinality for confirmed links only; candidates stay separate.
        for field in ('linked_structure_refcodes', 'linked_structure_ccdc_numbers', 'linked_structure_statuses',
                      'candidate_module_compositions'):
            row[field] = '[]'
        row['structure_availability'] = 'ambiguous_local_cif_match'
        row['structure_gap_reason'] = 'Manual review required; see compound_structure_review.csv.'
    for item in review:
        source = by_key[item['compound_key']]
        audit.append(dict(reason=item['reason'], doi=item['doi'], compound_key=item['compound_key'], compound_label=item['compound_label'], ccdc_number=source['ccdc_number'], refcode=source['refcode'], candidate_cif_cards=item['candidate_cif_cards'], details=f"Identifier: {item['identifier']}; candidates provisional"))
    # Exact identifiers within the main-flow DOI-scoped mapping, never a DOI-only compound link.
    compounds_by_doi = defaultdict(list)
    for item in compound_rows: compounds_by_doi[item['source_doi']].append(item['compound_key'])
    reverse = defaultdict(set)
    for row in compound_rows:
        if row['compound_key'] in ambiguous_keys:
            continue
        for path_key in candidates_by_key[row['compound_key']]:
            reverse[path_key].add(row['compound_key'])
    for row in preserved:
        rt = row['record_type']
        if rt == 'synthesis_card':
            path = synth_by_doi.get(row['source_doi'])
            if path:
                row['local_card_path'] = local(path)
                row['linked_compound_keys'] = compact(compounds_by_doi[row['source_doi']])
        elif rt == 'structure_card':
            path = ROOT / row['local_card_path']
            card = dict(structures_by_path[row['local_card_path']])
            row['local_card_path'] = local(path)
            row['structure_availability'] = 'matched_local_cif_card'
            links = sorted(reverse.get(local(path), []))
            row['linked_compound_keys'] = compact(links)
            row['match_cardinality'] = str(len(links))
            provisional = sorted(cid for cid in ambiguous_keys if local(path) in json.loads(by_key[cid]['candidate_cif_cards']))
            if provisional:
                row['candidate_compound_keys'] = compact(provisional)
                row['notes'] = 'Provisional compound candidates; manual review required'
            if not doi_links[path.name]:
                row['structure_availability'] = 'unassigned_doi'
            elif not links and not provisional and doi_links[path.name] in article_dois:
                audit.append(dict(reason='cif_card_without_compound_match', doi=doi_links[path.name], cif_card=local(path), ccdc_number=row['ccdc_number'], refcode=row['refcode'], details='DOI-scoped CIF card has no compound match'))
            row['formula_moiety'] = text(card.get('formula_moiety'))
            row['crystal_system'] = text(card.get('crystal_system'))
            row['space_group_hm'] = text(card.get('space_group_hm'))
            row['atom_sites_available'] = text(card.get('atom_sites_available'))
            row['bond_table_available'] = text(card.get('bond_table_available'))
            framework = card.get('metal_framework') or {}
            row['metal_framework_topology'] = text(framework.get('topology'))
            row['metal_framework_shape'] = text(framework.get('approximate_shape'))
            row['geometry_basis'] = text(framework.get('geometry_basis'))
            motif = card.get('candidate_structural_motifs') or {}
            row['candidate_motif_status'] = text(motif.get('status'))
            row['candidate_motif_nuclearity_basis'] = text(motif.get('nuclearity_basis'))
            row['candidate_modules'] = compact(motif.get('modules')) if motif.get('modules') is not None else ''
            row['candidate_module_compositions'] = compact([m.get('metal_composition') for m in motif.get('modules') or []
                if isinstance(m,dict) and m.get('metal_composition')])
            row['interpretation_limit'] = text(card.get('interpretation_limit'))
            row['structure_terms'] = compact(unique(terms(text(card.get('description'))+' '+text(framework.get('approximate_shape')))))
            if len(links) == 1:
                src = by_key[links[0]]
                for field in ['compound_index','compound_key','formula','metal_composition','rare_earth_elements',
                              'other_metal_elements','all_metal_elements','structural_family','structure_description']:
                    row[field] = src[field]
            elif len(links) > 1:
                marker = ('Multiple compounds share this CIF across card-declared DOIs'
                          if len({by_key[k]['source_doi'] for k in links}) == len(links) and
                             {by_key[k]['source_doi'].casefold() for k in links} <=
                             {doi.casefold() for doi in card.get('dois') or [] if isinstance(doi, str)}
                          else 'Multiple manually confirmed compounds share this CIF'
                          if all(k in overrides for k in links) else
                          'Multiple compound candidates share exact identifier; no unique compound assignment')
                if marker not in row['notes']:
                    row['notes'] = (row['notes'] + '; ' if row['notes'] else '') + marker
        elif rt == 'review_card':
            path = ROOT / 'review_card' / (row['card_id']+'.json')
            if not path.exists():
                continue
            c = json.loads(path.read_text(encoding='utf-8'))
            row['local_card_path'] = local(path)
            row['title'] = text(c.get('title'))
            for field, source in [('review_category','category'),('review_claim','claim'),('review_scope','scope'),
                                  ('review_conditions','conditions'),('review_caveats','caveats'),('review_basis','basis')]:
                row[field] = text(c.get(source))

    for row in preserved:
        if row['record_type'] == 'structure_card':
            row['source_doi'] = doi_links[Path(row['local_card_path']).name]
    rows = preserved + compound_rows
    if len(by_key) != len(compound_rows):
        raise ValueError('Duplicate compound keys')
    for item in audit:
        item.setdefault('review_status', 'needs_review')
        item['suggested_action'] = audit_action(item['reason'])
    active_ids = set()
    annotations = defaultdict(list)
    for item in audit:
        rid = review_id(item)
        item['review_id'] = rid
        active_ids.add(rid)
        prior = decisions.get(rid)
        item['human_decision'] = prior['decision'] if prior else ''
        item['human_note'] = prior['note'] if prior else ''
        if prior and prior['decision'] == 'keep_as_is' and prior['note'].strip():
            item['review_status'] = 'reviewed_exception'
        if prior and (prior['decision'] or prior['note']):
            if item.get('compound_key'):
                annotations[('compound', item['compound_key'])].append(prior)
            if item.get('cif_card'):
                annotations[('structure', item['cif_card'])].append(prior)
    for row in rows:
        linked = []
        if row['record_type'] == 'compound_card':
            linked = annotations.get(('compound', row['compound_key']), [])
        elif row['record_type'] == 'structure_card':
            linked = annotations.get(('structure', row['local_card_path']), [])
        row['human_review_decisions'] = compact([{'review_id': d['review_id'], 'decision': d['decision']} for d in linked]) if linked else ''
        row['human_review_notes'] = compact([{'review_id': d['review_id'], 'note': d['note']} for d in linked if d['note']]) if linked else ''
    # Keep reviewed exceptions in the audit report and ledger annotations.
    stale_decisions = sorted(set(decisions) - active_ids)
    final_decisions = {'keep_as_is', 'no_csd_entry', 'excluded_article',
                       'accepted_shared_link', 'other_exception'}
    unresolved = [item for item in audit if item['review_status'] == 'needs_review' and
                  (item['human_decision'] not in final_decisions or
                   item['human_decision'] == 'keep_as_is' and not item['human_note'].strip())]
    summary = {'original_rows': original_count, 'compound_rows': len(compound_rows), 'total_rows': len(rows),
               'compounds_with_structure': sum(bool(json.loads(x['linked_structure_refcodes'])) for x in compound_rows),
               'no_local_cif_match': sum(x['structure_availability']=='no_local_cif_match' for x in compound_rows),
               'compounds_with_role_tagged_ligand': sum(bool(json.loads(x['ligand_reagent_names'])) for x in compound_rows),
               'ambiguous_compound_rows': len(ambiguous_keys), 'manual_review_entries': len(review),
                'manual_override_compounds': len(overrides), 'manual_override_links': sum(map(len, overrides.values())),
               'reported_ccdc_no_database_entry': sum(x['structure_availability']=='reported_ccdc_no_database_entry' for x in compound_rows),
               'review_rows': len(audit), 'active_human_decisions': len(set(decisions) & active_ids),
               'unresolved_for_publication': len(unresolved),
               'stale_human_decisions': len(stale_decisions), 'needs_review': sum(x['review_status']=='needs_review' for x in audit),
               'known_exceptions': sum(x['review_status']=='known_exception' for x in audit),
               'reviewed_exceptions': sum(x['review_status']=='reviewed_exception' for x in audit),
               'review_reasons': dict(sorted(Counter(x['reason'] for x in audit if x['review_status']=='needs_review').items()))}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if args.check:
        return
    if args.require_reviewed and unresolved:
        ap.error(f'{len(unresolved)} active anomalies lack final decisions; use --review-only first')
    if args.require_reviewed or args.allow_unreviewed:
        fd, tmp = tempfile.mkstemp(prefix='.cluster_ledger.', suffix='.csv', dir=LEDGER.parent)
        try:
            with os.fdopen(fd, 'w', encoding='utf-8', newline='') as f:
                writer = csv.DictWriter(f, fieldnames=FIELDS, lineterminator='\n')
                writer.writeheader()
                writer.writerows(rows)
            os.replace(tmp, LEDGER)
        finally:
            if os.path.exists(tmp): os.unlink(tmp)
    candidate_target = AMBIGUITIES if args.require_reviewed or args.allow_unreviewed else REVIEW_CANDIDATES
    candidate_target.parent.mkdir(parents=True, exist_ok=True)
    fd2, tmp2 = tempfile.mkstemp(prefix='.compound_structure_review.', suffix='.csv', dir=candidate_target.parent)
    try:
        with os.fdopen(fd2, 'w', encoding='utf-8', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=REVIEW_FIELDS, lineterminator='\n')
            writer.writeheader()
            writer.writerows(sorted(review, key=lambda x: (x['doi'], x['compound_key'], x['reason'], x['identifier'])))
        os.replace(tmp2, candidate_target)
    finally:
        if os.path.exists(tmp2): os.unlink(tmp2)
    REVIEW.parent.mkdir(parents=True, exist_ok=True)
    fd3, tmp3 = tempfile.mkstemp(prefix='.ledger_review.', suffix='.csv', dir=REVIEW.parent)
    try:
        with os.fdopen(fd3, 'w', encoding='utf-8', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=AUDIT_FIELDS, lineterminator='\n')
            writer.writeheader()
            writer.writerows({field: item.get(field, '') for field in AUDIT_FIELDS} for item in sorted(audit, key=lambda x: (x.get('review_status') == 'known_exception', x.get('reason',''), x.get('doi',''), x.get('compound_key',''), x.get('cif_card',''))))
        os.replace(tmp3, REVIEW)
    finally:
        if os.path.exists(tmp3): os.unlink(tmp3)


if __name__ == '__main__':
    main()



