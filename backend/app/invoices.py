"""Extractor and analyst tools. No totals or partner IDs are baked into the rules."""
import re
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from .schemas import Invoice, Source

FIELDS = {'invoice', 'supplier', 'category', 'quantity', 'unit_price', 'currency'}

class InvoiceError(ValueError):
    pass

def extract(documents: list[dict]) -> list[dict]:
    records, refs = [], set()
    for raw in documents:
        doc = Source.model_validate(raw)
        if doc.ref in refs:
            raise InvoiceError(f'Duplicate source reference {doc.ref}')
        refs.add(doc.ref)
        values = {}
        for line in doc.text.splitlines():
            if ':' not in line:
                raise InvoiceError(f'{doc.ref}: each line must be a named field')
            key, value = (part.strip() for part in line.split(':', 1))
            key = key.lower().replace(' ', '_')
            if key in values or key not in FIELDS:
                raise InvoiceError(f'{doc.ref}: unknown or repeated field {key}')
            values[key] = value
        if set(values) != FIELDS:
            raise InvoiceError(f'{doc.ref}: required fields are {", ".join(sorted(FIELDS))}')
        if not re.fullmatch(r'[0-9]+', values['quantity']):
            raise InvoiceError(f'{doc.ref}: quantity must be a positive whole number')
        if not re.fullmatch(r'[0-9]+(?:\.[0-9]{1,2})?', values['unit_price']):
            raise InvoiceError(f'{doc.ref}: price must have at most two decimal places')
        try:
            cents = int(Decimal(values['unit_price']) * 100)
            row = Invoice(source=doc.ref, invoice=values['invoice'], supplier=values['supplier'],
                          category=values['category'], quantity=int(values['quantity']),
                          unit_cents=cents, currency=values['currency'])
        except (ValueError, InvalidOperation) as exc:
            raise InvoiceError(f'{doc.ref}: invalid invoice: {exc}') from exc
        records.append(row.model_dump())
    return records

def calculate(records: list[dict], *, include_duplicates: bool = False) -> dict:
    rows = [Invoice.model_validate(x).model_dump() for x in records]
    groups = defaultdict(list)
    for row in rows:
        groups[(row['supplier'], row['invoice'])].append(row)
    items, duplicates, conflicts = [], [], []
    gross = sum(x['quantity'] * x['unit_cents'] for x in rows)
    categories = defaultdict(int)
    for key, group in groups.items():
        first = group[0]
        if any({k: v for k, v in r.items() if k != 'source'} !=
               {k: v for k, v in first.items() if k != 'source'} for r in group):
            conflicts.append({'supplier': key[0], 'invoice': key[1],
                              'sources': [r['source'] for r in group],
                              'reason': 'Same invoice identifier has conflicting business fields'})
            continue
        selected = group if include_duplicates else group[:1]
        for row in selected:
            amount = row['quantity'] * row['unit_cents']
            items.append({**row, 'amount_cents': amount})
            categories[row['category']] += amount
        if not include_duplicates:
            for row in group[1:]:
                duplicates.append({'source': row['source'], 'duplicate_of': first['source'],
                                   'invoice': row['invoice'], 'amount_cents': row['quantity'] * row['unit_cents']})
    total = sum(categories.values())
    return dict(document_count=len(rows), unique_count=len(items), gross_cents=gross,
                excluded_cents=sum(x['amount_cents'] for x in duplicates), total_cents=total,
                categories=dict(categories), items=items, duplicates=duplicates, conflicts=conflicts)
