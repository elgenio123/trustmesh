"""Generate installation-specific secrets in ignored files, never to stdout."""
import argparse
import json
import os
from pathlib import Path
import re
import secrets

ROOT = Path(__file__).resolve().parents[1]
ACTORS = ['mira','atlas','iris','reed','echo','echo-a','echo-b','mal']

def bootstrap(owner_hash=False):
    local = ROOT / '.local'
    local.mkdir(mode=0o700, exist_ok=True)
    os.chmod(local, 0o700)
    path = local / 'credentials.json'
    if path.exists():
        data = json.loads(path.read_text())
    else:
        data = {'agents':{a:secrets.token_urlsafe(32) for a in ACTORS},
                'dispatch':{a:secrets.token_urlsafe(32) for a in ACTORS},
                'operator':secrets.token_urlsafe(32),'model_gateway':secrets.token_urlsafe(32),
                'postgres':secrets.token_urlsafe(24),'n8n_encryption':secrets.token_hex(32),
                'owner_password':secrets.token_urlsafe(24)+'aA1!'}
        path.write_text(json.dumps(data,indent=2)+'\n')
    settings = {key: value for key, value in data.get('inference', {}).items()
                if key in {'OPENROUTER_API_KEY', 'OPENROUTER_MODEL'}}
    login = {'TRUSTMESH_LOGIN_EMAIL': data.get('owner_email', 'hackathon@test.com'),
             'TRUSTMESH_LOGIN_PASSWORD': data['owner_password'] if 'owner_email' in data else 'Hackathon@12345'}
    env_path = ROOT / '.env'
    if env_path.exists():
        for line in env_path.read_text().splitlines():
            if not line.strip() or line.lstrip().startswith('#') or '=' not in line:
                continue
            key, value = line.split('=', 1)
            if key.strip() in {'OPENROUTER_API_KEY', 'OPENROUTER_MODEL'}:
                settings[key.strip()] = value.strip().strip('\"').strip("'")
            if key.strip() in login:
                login[key.strip()] = value.strip().strip('\"').strip("'")
    for key in ['OPENROUTER_API_KEY', 'OPENROUTER_MODEL']:
        if key in os.environ:
            settings[key] = os.environ[key]
    login.update({key: os.environ[key] for key in login if key in os.environ})
    if any("\n" in value or "'" in value for value in [*settings.values(), *login.values()]):
        raise ValueError('Environment values cannot contain single quotes or newlines')
    email, password = login['TRUSTMESH_LOGIN_EMAIL'], login['TRUSTMESH_LOGIN_PASSWORD']
    if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email) or len(email) > 160:
        raise ValueError('TRUSTMESH_LOGIN_EMAIL must be a valid email address')
    if (not 12 <= len(password.encode()) <= 72 or not re.search(r'[A-Z]', password) or not re.search(r'[0-9]', password)):
        raise ValueError('TRUSTMESH_LOGIN_PASSWORD needs 12–72 bytes, an uppercase letter, and a number')
    if data['owner_password'] != password:
        data.pop('owner_hash', None)
    data['owner_email'], data['owner_password'] = email, password
    data['inference'] = settings
    path.write_text(json.dumps(data,indent=2)+'\n')
    if owner_hash and 'owner_hash' not in data:
        import bcrypt
        data['owner_hash'] = bcrypt.hashpw(data['owner_password'].encode(),bcrypt.gensalt()).decode()
        path.write_text(json.dumps(data,indent=2)+'\n')
    os.chmod(path,0o600)
    # Compose env substitution: bcrypt's dollar signs must be quoted literally.
    values={'POSTGRES_PASSWORD':data['postgres'],'N8N_ENCRYPTION_KEY':data['n8n_encryption'],
            'OPERATOR_KEY':data['operator'],'N8N_OWNER_HASH':data.get('owner_hash',''),
            'TRUSTMESH_PORT':os.environ.get('TRUSTMESH_PORT','5173'),
            'TRUSTMESH_UID':str(os.getuid()),'TRUSTMESH_GID':str(os.getgid()), **settings, **login}
    if os.environ.get('TRUSTMESH_ELASTIC_IP'):
        values['TRUSTMESH_ELASTIC_IP'] = os.environ['TRUSTMESH_ELASTIC_IP']
    envfile=local/'compose.env'
    envfile.write_text('\n'.join(f"{key}='{value}'" for key,value in values.items())+'\n')
    os.chmod(envfile,0o600)
    creds=[]
    n8n_local=local/'n8n'
    n8n_local.mkdir(mode=0o700,exist_ok=True)
    bound=n8n_local/'workflows'
    bound.mkdir(mode=0o700,exist_ok=True)
    for actor in ACTORS:
        creds.extend([
            {'id':'tm-a-'+actor,'name':'TrustMesh actor '+actor,'type':'httpHeaderAuth',
             'data':{'name':'Authorization','value':'Bearer '+data['agents'][actor]}},
            {'id':'tm-d-'+actor,'name':'TrustMesh dispatch '+actor,'type':'httpHeaderAuth',
             'data':{'name':'X-Dispatch-Key','value':data['dispatch'][actor]}}
        ])
        raw=(ROOT/'n8n/workflows'/f'{actor}.json').read_text()
        for old,new in [('__ACTOR__','tm-a-'+actor),('__DISPATCH__','tm-d-'+actor),('__MODEL__','tm-model')]:
            raw=raw.replace(old,new)
        output=bound/f'{actor}.json'
        output.write_text(raw)
        os.chmod(output,0o600)
    creds.append({'id':'tm-model','name':'TrustMesh model gateway','type':'openAiApi',
                  'data':{'apiKey':data['model_gateway'],'url':'http://backend:8000/internal/openrouter/v1'}})
    credentials_file=n8n_local/'credentials.json'
    credentials_file.write_text(json.dumps(creds))
    os.chmod(credentials_file,0o600)
    print('Local credentials prepared; no secrets printed.')

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--owner-hash',action='store_true')
    args=parser.parse_args()
    bootstrap(args.owner_hash)
