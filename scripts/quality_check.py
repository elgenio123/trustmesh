"""Read-only source/fixture checks, with no credential values in output."""
import json
from pathlib import Path
import re
ROOT=Path(__file__).resolve().parents[1]
files=[p for folder in ['backend','frontend','n8n','scripts','docs'] for p in (ROOT/folder).rglob('*') if p.is_file() and not any(x in p.parts for x in ['node_modules','__pycache__','dist','.pytest_cache']) and p.suffix in {'.py','.ts','.tsx','.md','.json','.yaml','.sh'}]
violations=[]
for path in files:
    body=path.read_text()
    if re.search(r'sk-or-v1-[A-Za-z0-9]{20,}',body):violations.append(str(path.relative_to(ROOT))+': provider credential pattern')
    if re.search(r'Bearer [A-Za-z0-9_-]{35,}',body):violations.append(str(path.relative_to(ROOT))+': embedded bearer pattern')
for path in (ROOT/'n8n/workflows').glob('*.json'):
    body=json.loads(path.read_text())
    if body.get('pinData'):violations.append(str(path)+': pinned execution data')
assert not violations,'\n'.join(violations)
print(f'PASS: {len(files)} source/document files checked; no provider token, long literal bearer or pinned workflow data found. This pattern scan is not a complete secret audit.')
