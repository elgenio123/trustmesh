"""Provision a server-only cancellation key through pinned n8n's owner UI API.

Workflow/credential import and publication use the supported n8n CLI. This small
version-specific owner-session step is isolated here; manual recovery is in README.
Never print a login response, password, cookie, or management key.
"""
import json
import os
from pathlib import Path
import sys
from uuid import uuid4
import httpx

local=Path(os.getenv('LOCAL_DIR','.local'))
keyfile=local/'n8n-api-key'
if keyfile.exists() and keyfile.read_text().strip():
    print('n8n management key already provisioned.')
    sys.exit(0)
creds=json.loads((local/'credentials.json').read_text())
try:
    with httpx.Client(base_url=os.getenv('N8N_URL','http://n8n:5678'),timeout=15,headers={'browser-id':str(uuid4())}) as client:
        response=client.post('/rest/login',json={'emailOrLdapLoginId':creds['owner_email'],'password':creds['owner_password']})
        response.raise_for_status()
        # The server-to-server bootstrap stays on the Docker network. Forward the
        # session explicitly because production sets the browser cookie Secure.
        session = response.cookies.get('n8n-auth')
        if not session:
            raise ValueError('n8n login did not start a session')
        response=client.post('/rest/api-keys',headers={'Cookie': f'n8n-auth={session}'},
                             json={'label':'TrustMesh cancellation','scopes':['execution:read','execution:stop'],'expiresAt':None})
        response.raise_for_status()
        payload=response.json().get('data',{})
        key=payload.get('rawApiKey') or payload.get('apiKey')
        if not key: raise ValueError('No management key returned')
        keyfile.write_text(key)
        keyfile.chmod(0o600)
    print('Server-only n8n cancellation key provisioned.')
except (httpx.HTTPError,ValueError,KeyError) as exc:
    if isinstance(exc,httpx.HTTPStatusError):
        print(f'n8n management setup failed at {exc.request.url.path} (HTTP {exc.response.status_code}). No response credentials printed.')
    print('Cancellation-key bootstrap needs manual recovery. See README: n8n management key. Work is still revoked immediately on Stop; worker termination is shown as unconfirmed until the key is configured.')
    sys.exit(1)
