import json
import os
from pathlib import Path
import sys
import time
import httpx

name=sys.argv[1]
if name not in {'impersonation','fake-reviews','bad-work'}:
    raise SystemExit('Use impersonation, fake-reviews or bad-work')
local=Path(os.getenv('LOCAL_DIR','.local'))
key=json.loads((local/'credentials.json').read_text())['operator']
with httpx.Client(base_url='http://127.0.0.1:8000',headers={'X-Operator-Key':key,'X-TrustMesh':'operator'},timeout=15) as client:
    response=client.post('/scenarios/'+name)
    response.raise_for_status()
    run=response.json()
    for _ in range(240):
        response=client.get('/runs/'+run['id']); response.raise_for_status(); run=response.json()
        if run['status'] not in {'running','stopping'}: break
        time.sleep(.5)
    output={'run_id':run['id'],'status':run['status'],'evidence':run.get('evidence'),'error':run.get('error')}
    print(json.dumps(output,indent=2))
    if not run.get('evidence') or run['evidence']['status'] not in {'Blocked', 'Not attempted'}:
        sys.exit(1)
