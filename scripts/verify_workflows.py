"""Static contract validation is separate from the real n8n smoke test."""
import json
from pathlib import Path
root=Path(__file__).resolve().parents[1]
for path in sorted((root/'n8n/workflows').glob('*.json')):
    workflow=json.loads(path.read_text())
    names={node['name'] for node in workflow['nodes']}
    assert workflow['settings']['executionTimeout']==120
    assert workflow['pinData']=={}
    for source,ports in workflow['connections'].items():
        assert source in names
        for outputs in ports.values():
            for connections in outputs:
                for item in connections: assert item['node'] in names
    assert 'Dispatch' in names and 'Accept' in names
    webhook=next(n for n in workflow['nodes'] if n['name']=='Dispatch')
    assert webhook['parameters']['authentication']=='headerAuth'
    assert webhook['parameters']['responseMode']=='onReceived'
    for node in workflow['nodes']:
        if node['type'].endswith('httpRequest') or node['type'].endswith('httpRequestTool'):
            assert node['parameters']['url'].startswith('http://backend:8000/tools/')
            assert node['credentials']['httpHeaderAuth']['id']=='__ACTOR__'
        if node['type'].endswith('lmChatOpenAi'):
            expression = node['parameters']['options']['extraBody']
            assert expression.startswith('={{') and expression.endswith('}}')
            assert '}}' not in expression[3:-2], f'{path.name}: model request closes its n8n expression early'
    if 'AI role' in names:
        assert any(n['type']=='@n8n/n8n-nodes-langchain.agent' for n in workflow['nodes'])
        assert 'Repair once' in names
    if 'Discover partners' in names:
        for branch in ('Save local result', 'Save AI result'):
            targets = workflow['connections'][branch]['main'][0]
            assert [target['node'] for target in targets] == ['Discover partners']
    print('PASS:',path.name,'node references, bounded execution, isolated authentication, fixed tool URLs')
