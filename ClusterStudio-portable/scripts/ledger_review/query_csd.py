#!/usr/bin/env python3
"""Read CSD entries in a separate process so native API crashes cannot kill Jupyter."""
import argparse
import json


def entry_row(entry, query):
    publication = getattr(entry, 'publication', None)
    return {
        'query': query,
        'refcode': str(getattr(entry, 'identifier', '') or ''),
        'ccdc_number': str(getattr(entry, 'ccdc_number', '') or ''),
        'formula': str(getattr(entry, 'formula', '') or ''),
        'chemical_name': str(getattr(entry, 'chemical_name', '') or ''),
        'doi': str(getattr(publication, 'doi', '') or ''),
    }


def query_csd(tokens, reader, search):
    rows = []
    for token in tokens:
        if token.isdigit():
            lookup = search.TextNumericSearch()
            lookup.add_ccdc_number(int(token))
            rows.extend(entry_row(hit.entry, token) for hit in lookup.search())
        else:
            entry = reader.entry(token.upper())
            if entry is not None:
                rows.append(entry_row(entry, token))
    unique = {(row['query'], row['refcode']): row for row in rows}
    return list(unique.values())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('tokens', nargs='+', help='CSD refcodes or numeric CCDC deposit numbers')
    args = parser.parse_args()
    from ccdc import io, search  # Import the native API only inside this short-lived child.
    rows = query_csd(args.tokens, io.EntryReader('CSD'), search)
    print(json.dumps(rows, ensure_ascii=False))


if __name__ == '__main__':
    main()
