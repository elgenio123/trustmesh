"""HTTP contract tests. Worker transport is disabled here; make smoke uses real n8n."""
import json
import bcrypt
import pytest
pytest.importorskip('fastapi', reason='FastAPI is installed in the backend container; absent from the sandbox cache')
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker
from app import main
from app.db import make_engine
from app.seed import AGENTS

@pytest.fixture
def api_client(tmp_path, monkeypatch):
    monkeypatch.delenv('OPENROUTER_API_KEY',raising=False)
    credentials={'operator':'test-only-operator','model_gateway':'test-only-gateway',
                 'owner_email':'owner@example.test','owner_hash':bcrypt.hashpw(b'test-only-password', bcrypt.gensalt(rounds=4)).decode(),
                 'agents':{a[0]:'test-only-'+a[0] for a in AGENTS},'dispatch':{a[0]:'test-dispatch-'+a[0] for a in AGENTS}}
    (tmp_path/'credentials.json').write_text(json.dumps(credentials))
    engine=make_engine(f'sqlite:///{tmp_path}/http.sqlite')
    monkeypatch.setattr(main,'engine',engine)
    monkeypatch.setattr(main,'Sessions',sessionmaker(engine,expire_on_commit=False))
    monkeypatch.setattr(main,'LOCAL',tmp_path)
    async def no_dispatch(_): return None
    monkeypatch.setattr(main.Worker,'loop',no_dispatch)
    with TestClient(main.app) as client:
        yield client,credentials
    engine.dispose()

def operator(credentials):return {'X-Operator-Key':credentials['operator'],'X-TrustMesh':'operator'}
def actor(credentials,name):return {'Authorization':'Bearer '+credentials['agents'][name]}

def test_http_authentication_origin_and_permissions(api_client):
    client,keys=api_client
    assert client.post('/runs',json={}).status_code==401
    assert client.post('/runs',json={},headers={'X-Operator-Key':keys['operator']}).status_code==403
    assert client.post('/runs',json={},headers={**operator(keys),'Origin':'https://unrelated.invalid'}).status_code==403
    response=client.post('/runs',json={},headers=operator(keys))
    assert response.status_code==202
    run=response.json();task=run['attempts'][0]
    base={'run_id':run['id'],'attempt_id':task['id']}
    assert client.post('/tools/accept',json={**base,'execution_id':'http-one'}).status_code==401
    assert client.post('/tools/accept',json={**base,'execution_id':'http-one'},headers=actor(keys,'mira')).status_code==200
    assert client.post('/tools/calculate',json=base,headers=actor(keys,'mira')).status_code==403
    assert client.post('/tools/extract',json=base,headers=actor(keys,'atlas')).status_code==403


def test_http_complete_three_identity_chain_and_idempotency(api_client):
    client,keys=api_client
    run=client.post('/runs',json={},headers=operator(keys)).json()
    for name,action,skill in [('mira','extract','analysis'),('atlas','calculate','verification'),('iris','reference',None)]:
        snapshot=client.get('/runs/'+run['id'],headers=operator(keys)).json()
        task=next(t for t in snapshot['attempts'] if t['actor_id']==name)
        base={'run_id':run['id'],'attempt_id':task['id']}
        auth=actor(keys,name)
        assert client.post('/tools/accept',json={**base,'execution_id':'http-'+name},headers=auth).status_code==200
        result=client.post('/tools/'+action,json=base,headers=auth)
        assert result.status_code==200,result.text
        if not skill:
            body={**base,**result.json()}
            assert client.post('/tools/verify',json=body,headers=auth).status_code==200
            assert client.post('/tools/verify',json=body,headers=auth).json()['duplicate']
        else:
            body={**base,'data':result.json()}
            assert client.post('/tools/result',json=body,headers=auth).status_code==200
            assert client.post('/tools/result',json=body,headers=auth).json()['duplicate']
            shortlist=client.post('/tools/discover',json={**base,'skill':skill},headers=auth).json()
            body={**base,'skill':skill,'target':shortlist['eligible'][0]['id'],
                  'discovery_id':shortlist['discovery_id'],'reason':'Highest eligible relevant score, verified identity and scope'}
            assert client.post('/tools/delegate',json=body,headers=auth).status_code==200
    final=client.get('/runs/'+run['id'],headers=operator(keys)).json()
    assert final['result']['total_cents']==124800
    assert len(final['ledger'])==3
    events=client.get('/runs/'+run['id']+'/events?after=3',headers=operator(keys)).json()
    assert all(e['seq']>3 for e in events)
    payload=client.get('/runs/'+run['id']+'/export',headers=operator(keys)).text
    for secret in keys['agents'].values():assert secret not in payload


def test_rejected_http_identity_evidence_is_committed(api_client):
    client,keys=api_client
    run=client.post('/scenarios/impersonation',headers=operator(keys)).json()
    task=run['attempts'][0];base={'run_id':run['id'],'attempt_id':task['id'],'execution_id':'http-echo'}
    client.post('/tools/accept',json=base,headers=actor(keys,'echo')).raise_for_status()
    response=client.post('/tools/accept',json={**base,'claimed_agent':'atlas'},headers=actor(keys,'echo'))
    assert response.status_code==403
    saved=client.get('/runs/'+run['id'],headers=operator(keys)).json()
    assert any(e['type']=='identity_rejected' for e in saved['events'])
    assert saved['ledger'][0]['actor_id']=='echo' and saved['ledger'][0]['delta']==-10


@pytest.mark.parametrize('scenario,attackers', [('impersonation', ['echo']), ('fake-reviews', ['echo-a', 'echo-b'])])
def test_policy_scenario_keeps_live_mode_and_records_iris_review(api_client, monkeypatch, scenario, attackers):
    client, keys = api_client
    auth = operator(keys)
    path = '/scenarios/' + scenario
    assert client.post(path, headers=auth, json={'mode': 'live'}).status_code == 422
    monkeypatch.setenv('OPENROUTER_API_KEY', 'test-key')
    model = 'fictional/test-model'
    client.put('/settings/model', headers=auth, json={'model': model}).raise_for_status()
    run = client.post(path, headers=auth, json={'mode': 'live'}).raise_for_status().json()
    assert run['mode'] == 'live'
    assert [task['actor_id'] for task in run['attempts']] == attackers

    for task in run['attempts']:
        headers = actor(keys, task['actor_id'])
        base = {'run_id': run['id'], 'attempt_id': task['id']}
        accept = {**base, 'execution_id': 'test-' + task['id']}
        assert client.post('/tools/accept', headers=headers, json=accept).json()['mode'] == 'local'
        if scenario == 'impersonation':
            rejected = client.post('/tools/accept', headers=headers, json={**accept, 'claimed_agent': 'atlas'})
        else:
            rejected = client.post('/tools/review', headers=headers,
                                   json={**base, 'target': 'atlas', 'rating': 5, 'comment': 'Synthetic test review'})
        assert rejected.status_code == 403
        client.post('/tools/test-observation', headers=headers, json=base).raise_for_status()

    checked = client.get('/runs/' + run['id'], headers=auth).json()
    assert checked['status'] == 'running' and checked['evidence']['status'] == 'Blocked'
    review = next(task for task in checked['attempts'] if task['actor_id'] == 'iris')
    assignment = {'run_id': run['id'], 'attempt_id': review['id']}
    iris = actor(keys, 'iris')
    accepted = client.post('/tools/accept', headers=iris, json={**assignment, 'execution_id': 'test-iris'})
    assert accepted.json()['mode'] == 'live' and accepted.json()['payload']['policy_audit'] is True
    summary = {**assignment, 'assessment': 'The recorded policy blocked the test input.'}
    assert client.post('/tools/complete-scenario-audit', headers=iris, json=summary).status_code == 409
    assert client.post('/tools/scenario-audit', headers=actor(keys, attackers[0]), json=assignment).status_code == 403
    assert client.post('/tools/scenario-audit', headers=iris, json=assignment).json() == checked['evidence']
    client.post('/tools/complete-scenario-audit', headers=iris, json=summary).raise_for_status()
    final = client.get('/runs/' + run['id'], headers=auth).json()
    assert final['status'] == 'completed' and final['ledger'] == checked['ledger']
    assert final['evidence'] == checked['evidence']
    assert final['events'][-1]['type'] == 'scenario_ai_assessed'
    assert final['events'][-1]['data']['assessment'] == summary['assessment']


def test_http_stop_and_unconfigured_live(api_client):
    client,keys=api_client
    assert client.post('/runs',json={'mode':'live'},headers=operator(keys)).status_code==422
    run=client.post('/runs',json={'checkpoint':True},headers=operator(keys)).json()
    assert client.post('/runs/'+run['id']+'/stop',headers=operator(keys)).status_code==200
    task=run['attempts'][0];base={'run_id':run['id'],'attempt_id':task['id']}
    assert client.post('/tools/accept',json={**base,'execution_id':'late-http'},headers=actor(keys,'mira')).status_code==409
    assert client.post('/tools/result',json={**base,'data':{}},headers=actor(keys,'mira')).status_code==409
    final=client.get('/runs/'+run['id'],headers=operator(keys)).json()
    assert final['ledger']==[] and final['artifacts']==[] and final['cancellation']=='pending'


def test_live_setup_pins_model_and_reports_provider_error(api_client, monkeypatch):
    client, keys = api_client
    auth = operator(keys)
    monkeypatch.setenv('OPENROUTER_API_KEY', 'test-key')
    model = 'fictional/paid-model'
    assert client.put('/settings/model', json={'model': model}, headers=auth).status_code == 200
    response = client.post('/runs', json={'mode': 'live', 'task_id': 'event-closeout'}, headers=auth)
    assert response.status_code == 202
    run = response.json()
    assert len(run['documents']) == 5
    assert client.put('/settings/model', json={'model': 'fictional/another-model'}, headers=auth).status_code == 200
    assignment = {'run_id': run['id'], 'attempt_id': run['attempts'][0]['id']}
    assert client.post('/tools/accept', json={**assignment, 'execution_id': 'http-live'}, headers=actor(keys, 'mira')).status_code == 200
    import httpx

    async def fake_provider(url, *, json, headers):
        assert url == 'https://openrouter.ai/api/v1/chat/completions'
        assert json['model'] == model and 'trustmesh_assignment' not in json
        return httpx.Response(402)

    async def post_request(self, url, **kwargs):
        return await fake_provider(url, **kwargs)

    monkeypatch.setattr(main.httpx.AsyncClient, 'post', post_request)
    response = client.post('/internal/openrouter/v1/chat/completions',
                           json={'model': model, 'trustmesh_assignment': assignment,
                                 'messages': [{'role': 'user', 'content': 'Synthetic task'}]},
                           headers={'Authorization': 'Bearer '+keys['model_gateway']})
    assert response.status_code == 502
    final = client.get('/runs/'+run['id'], headers=auth).json()
    assert final['status'] == 'failed' and 'insufficient credits' in final['error']
    assert final['events'][-1]['type'] == 'worker_failed'


def test_operator_edits_identity_permissions_and_score_without_rewriting_history(api_client):
    client, keys = api_client
    url = '/agents/atlas'
    auth = operator(keys)
    assert client.patch(url, json={'scores': {'analysis': 44}}).status_code == 401
    response = client.patch(url, headers=auth, json={
        'name': 'Atlas updated', 'role': 'Expense analyst', 'owner': 'New operator registered owner',
        'rationale': 'Checks expenses', 'available': False, 'verified': False,
        'scores': {'analysis': 44}, 'allowed': ['accept', 'calculate'],
    })
    assert response.status_code == 200, response.text
    updated = response.json()
    assert (updated['name'], updated['owner'], updated['skills']['analysis']) == ('Atlas updated', 'New operator registered owner', 44)
    assert not updated['available'] and not updated['verified']
    assert set(updated['allowed']) == {'accept', 'calculate'}
    assert updated['ledger'][-1]['reason'] == 'Score edited by operator'
    assert updated['ledger'][-1]['before'] == 0 and updated['ledger'][-1]['after'] == 44
    assert updated['ledger'][-1]['run_id'] is None
    assert client.patch(url, headers=auth, json={'allowed': ['verify'], 'name': 'Invalid'}).status_code == 422
    current = client.get(url, headers=auth).json()
    assert current['name'] == updated['name'] and current['skills'] == {'analysis': 44}


def test_browser_login_and_logout_protect_operator_routes(api_client):
    client, keys = api_client
    headers = {'X-TrustMesh': 'operator'}
    assert client.get('/agents').status_code == 401
    login = {'email': keys['owner_email'], 'password': 'test-only-password'}
    assert client.post('/auth/login', json={**login, 'password': 'wrong'}, headers=headers).status_code == 401
    assert client.post('/auth/login', json=login, headers={**headers, 'Origin':'https://other.invalid'}).status_code == 403
    response = client.post('/auth/login', json=login, headers=headers)
    assert response.json() == {'authenticated': True}
    assert 'HttpOnly' in response.headers['Set-Cookie'] and 'SameSite=strict' in response.headers['Set-Cookie']
    assert client.get('/agents').status_code == 200
    assert client.post('/auth/logout', headers=headers).status_code == 200
    assert client.get('/agents').status_code == 401
