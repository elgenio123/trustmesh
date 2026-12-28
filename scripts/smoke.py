"""Real Compose smoke: every completed assignment must have an n8n execution ID.
Never deletes or resets history. Uses isolated run IDs; restores availability.
"""
import json
import os
from pathlib import Path
import time
import httpx

local=Path(os.getenv('LOCAL_DIR','.local'))
credentials=json.loads((local/'credentials.json').read_text())
headers={'X-Operator-Key':credentials['operator'],'X-TrustMesh':'operator'}

with httpx.Client(base_url='http://127.0.0.1:8000',headers=headers,timeout=15) as client:
    def request(method,path,**kwargs):
        response=client.request(method,path,**kwargs)
        response.raise_for_status()
        return response.json()
    def settle(run):
        for _ in range(250):
            latest=request('GET','/runs/'+run['id'])
            if latest['status'] not in {'running','stopping'}:
                return latest
            time.sleep(.4)
        raise AssertionError('Run timed out: '+run['id'])
    def audited(run):
        final=settle(run)
        assert final['status']=='completed',final.get('error')
        assert all(t['execution_id'] for t in final['attempts'])
        assert len({a['actor_id'] for a in final['artifacts']})>=3
        return final
    health=request('GET','/health')
    assert health['worker']=='ready',health
    print('PASS: PostgreSQL and n8n readiness')
    initial=request('GET','/agents?include_test=true')
    availability_file=local/'smoke-availability.json'
    availability=json.loads(availability_file.read_text()) if availability_file.exists() else {a['id']:a['available'] for a in initial}
    availability_file.write_text(json.dumps(availability))
    availability_file.chmod(0o600)
    restored=True
    try:
        request('POST','/agents/restore')
        run=audited(request('POST','/runs',json={}))
        assert run['result']['total_cents']==124800
        assert run['result']['gross_cents']==158800 and run['result']['excluded_cents']==34000
        print('PASS: real n8n three-agent audit, $1,248.00')
        docs=request('GET','/fixture')
        docs[0]['text']=docs[0]['text'].replace('Quantity: 3','Quantity: 4')
        assert audited(request('POST','/runs',json={'documents':docs}))['result']['total_cents']==148800
        print('PASS: changed input, $1,488.00')
        before = {agent['id']: agent['skills'] for agent in request('GET', '/agents')}
        event_run = audited(request('POST', '/runs', json={'task_id': 'event-closeout'}))
        assert event_run['result']['total_cents'] == 135200 and len(event_run['result']['duplicates']) == 2
        after = {agent['id']: agent['skills'] for agent in request('GET', '/agents')}
        for attempt in event_run['attempts']:
            actor, skill = attempt['actor_id'], attempt['skill']
            assert after[actor][skill] == min(100, before[actor][skill] + 2)
        print('PASS: event expense closeout, $1,352.00, two duplicates and cumulative reputation')
        dispute = settle(request('POST', '/runs', json={'task_id': 'supplier-dispute'}))
        assert dispute['status'] == 'review' and dispute['result'] is None and not dispute['ledger']
        assert {agent['id']: agent['skills'] for agent in request('GET', '/agents')} == after
        print('PASS: supplier invoice dispute requires human review and does not change reputation')
        request('PATCH','/agents/atlas/availability',json={'available':False})
        alternate=audited(request('POST','/runs',json={}))
        assert any(t['actor_id']=='reed' for t in alternate['attempts'])
        print('PASS: autonomous Reed selection')
        request('PATCH','/agents/reed/availability',json={'available':False})
        assert settle(request('POST','/runs',json={}))['status']=='blocked'
        print('PASS: no eligible analyst produces blocked state')
        request('POST','/agents/restore')
        for scenario in ['impersonation','fake-reviews','bad-work']:
            lab=settle(request('POST','/scenarios/'+scenario))
            mal_selected = any(task['actor_id'] == 'mal' for task in lab['attempts'])
            expected = 'Not attempted' if scenario == 'bad-work' and not mal_selected else 'Blocked'
            assert lab['evidence']['status'] == expected, lab
            if scenario == 'fake-reviews':
                assert lab['evidence']['affected_party'] == 'atlas'
            if scenario == 'bad-work':
                assert lab['status'] == 'completed' and lab['result']['total_cents'] == 124800
            print('PASS: '+scenario+' '+json.dumps(lab['evidence'],ensure_ascii=False))
        stopped=request('POST','/runs',json={'checkpoint':True})
        for _ in range(100):
            stopped=request('GET','/runs/'+stopped['id'])
            if stopped['attempts'][0]['execution_id']:break
            time.sleep(.2)
        assert stopped['attempts'][0]['execution_id'],'n8n checkpoint never registered'
        request('POST','/runs/'+stopped['id']+'/stop')
        stopped=settle(stopped)
        assert stopped['status']=='stopped'
        assert len(stopped['attempts'])==1 and stopped['ledger']==[] and stopped['artifacts']==[]
        task=stopped['attempts'][0]
        late=client.post('/tools/result',headers={'Authorization':'Bearer '+credentials['agents']['mira']},json={
            'run_id':stopped['id'],'attempt_id':task['id'],'data':{}})
        assert late.status_code==409,late.status_code
        assert request('GET','/runs/'+stopped['id'])['ledger']==[]
        print('PASS: real n8n checkpoint stopped; late result rejected; cancellation='+stopped['cancellation'])
        assert stopped['cancellation']=='confirmed','Worker termination was not confirmed; inspect the management response and execution retention'
        recovered=request('GET','/runs/'+run['id']+'/events?after=4')
        assert all(e['seq']>4 for e in recovered)
        assert len({e['id'] for e in recovered})==len(recovered)
        print('PASS: event recovery without duplicates')
    finally:
        for actor,available in availability.items():
            try:
                request('PATCH',f'/agents/{actor}/availability',json={'available':available},timeout=3)
            except httpx.HTTPError:
                restored=False
                print(f'Availability restore could not reach the backend for {actor}; original test failure is preserved.')
    if restored:
        availability_file.unlink(missing_ok=True)
print('All Compose smoke assertions passed.')
