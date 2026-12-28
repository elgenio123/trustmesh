"""Independent verifier: a separate parser, Decimal calculation and pairwise matching.

Do not call invoices.extract/calculate here: this is the reference implementation
that checks both agent extraction and the analyst's calculations against sources.
"""
from decimal import Decimal
import re
from .schemas import Invoice, Report

def reference_report(documents: list[dict]) -> dict:
    invoices, seen_refs = [], set()
    for source in documents:
        ref = source['ref']
        if ref in seen_refs:
            raise ValueError('Repeated source reference')
        seen_refs.add(ref)
        pairs = [re.fullmatch(r'([A-Za-z_ ]+):\s*(.*?)\s*', line) for line in source['text'].splitlines()]
        if not all(pairs):
            raise ValueError(f'{ref}: invalid field line')
        data = {p[1].strip().lower().replace(' ', '_'): p[2] for p in pairs}
        if len(data) != len(pairs) or set(data) != {'invoice', 'supplier', 'category', 'quantity', 'unit_price', 'currency'}:
            raise ValueError(f'{ref}: ambiguous invoice fields')
        if not data['quantity'].isdigit() or not re.fullmatch(r'\d+(?:\.\d{1,2})?', data['unit_price']):
            raise ValueError(f'{ref}: invalid quantity or price')
        row = Invoice(source=ref, invoice=data['invoice'], supplier=data['supplier'], category=data['category'],
                      quantity=int(data['quantity']), unit_cents=int(Decimal(data['unit_price']) * Decimal(100)),
                      currency=data['currency']).model_dump()
        invoices.append(row)
    conflicts, conflicting = [], set()
    for i, row in enumerate(invoices):
        peers = [other for other in invoices if (other['supplier'], other['invoice']) == (row['supplier'], row['invoice'])]
        if any(tuple(x[k] for k in ('category', 'quantity', 'unit_cents', 'currency')) !=
               tuple(row[k] for k in ('category', 'quantity', 'unit_cents', 'currency')) for x in peers):
            key = (row['supplier'], row['invoice'])
            if key not in conflicting:
                conflicting.add(key)
                conflicts.append({'supplier': row['supplier'], 'invoice': row['invoice'],
                                  'sources': [x['source'] for x in peers],
                                  'reason': 'Same invoice identifier has conflicting business fields'})
    kept, duplicates, categories = [], [], {}
    gross = Decimal(0)
    for row in invoices:
        amount = Decimal(row['quantity']) * Decimal(row['unit_cents'])
        gross += amount
        if (row['supplier'], row['invoice']) in conflicting:
            continue
        match = next((old for old in kept if all(old[k] == row[k] for k in row if k != 'source')), None)
        if match:
            duplicates.append({'source': row['source'], 'duplicate_of': match['source'],
                               'invoice': row['invoice'], 'amount_cents': int(amount)})
        else:
            kept.append({**row, 'amount_cents': int(amount)})
            categories[row['category']] = categories.get(row['category'], 0) + int(amount)
    return Report(document_count=len(invoices), unique_count=len(kept), gross_cents=int(gross),
                  excluded_cents=sum(x['amount_cents'] for x in duplicates), total_cents=sum(categories.values()),
                  categories=categories, items=kept, duplicates=duplicates, conflicts=conflicts).model_dump()

def compare(proposed: dict, reference: dict) -> list[dict]:
    differences = []
    for field, expected in reference.items():
        actual = proposed.get(field)
        # Items, duplicates and conflicts retain source order in both implementations.
        if actual != expected:
            differences.append({'field': field, 'proposed': actual, 'verified': expected})
    return differences
