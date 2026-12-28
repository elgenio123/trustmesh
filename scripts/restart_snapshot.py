"""Stable public history/installation metadata for a before/after restart check."""
import json
import os
from pathlib import Path
from uuid import uuid4
import httpx
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker
from app.db import make_engine
from app.models import Run

credentials=json.loads((Path(os.getenv('LOCAL_DIR','.local'))/'credentials.json').read_text())
with sessionmaker(make_engine())() as db:
    runs=list(db.scalars(select(Run.id).order_by(Run.id)))
with httpx.Client(base_url=os.getenv('N8N_URL','http://n8n:5678'),headers={'browser-id':str(uuid4())},timeout=15) as client:
    response=client.post('/rest/login',json={'emailOrLdapLoginId':credentials['owner_email'],'password':credentials['owner_password']})
    response.raise_for_status()
    response=client.get('/rest/workflows',params={'take':100})
    response.raise_for_status()
    data=response.json().get('data',{})
    workflows=data.get('data',[]) if isinstance(data,dict) else data
    ids=sorted(w['id'] for w in workflows if w.get('name','').startswith('TrustMesh'))
    assert ids==sorted('tm-'+actor for actor in ['mira','atlas','iris','reed','mal','echo','echo-a','echo-b']),ids
    public=client.get('http://frontend/api/health')
    public.raise_for_status()
    assert public.json()['database']=='ready'
print(json.dumps({'persisted_run_ids':runs,'workflow_ids':ids},sort_keys=True))
