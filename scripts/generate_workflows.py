"""Generate reviewable n8n JSON. Export contains credential placeholders, no secrets.
Run python3 scripts/generate_workflows.py after changing a role prompt or node.
"""
import json
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
AGENTS = {'mira':'extraction', 'atlas':'analysis', 'reed':'analysis', 'iris':'verification',
          'mal':'analysis', 'echo':'test', 'echo-a':'test', 'echo-b':'test'}
BASE = "$('Dispatch').first().json.body"
BODY = f"run_id: {BASE}.run_id, attempt_id: {BASE}.attempt_id"

def workflow(actor, role):
    nodes, connections = [], {}
    def node(name, type_, params, version=1, x=0, y=0, **extra):
        n={'id':name.lower().replace(' ','-'), 'name':name, 'type':type_, 'typeVersion':version,
           'position':[x,y], 'parameters':params, **extra}
        nodes.append(n)
        return name
    def link(a,b,output=0,kind='main'):
        entries=connections.setdefault(a,{}).setdefault(kind,[])
        while len(entries)<=output: entries.append([])
        entries[output].append({'node':b,'type':kind,'index':0})
    def http(name, path, body, *, tool=False, never_error=False, x=0,y=0):
        params={'method':'POST','url':'http://backend:8000/tools/'+path,
                'authentication':'genericCredentialType','genericAuthType':'httpHeaderAuth',
                'sendBody':True,'specifyBody':'json','jsonBody':body,
                'options':{'timeout':10000}}
        if never_error: params['options']['response']={'response':{'neverError':True,'fullResponse':True}}
        if tool:
            params['toolDescription']={
                'extract':'Normalize and validate all assigned invoice sources into structured records.',
                'calculate':'Compute the exact-cent report, categories, duplicates and conflicts from the assigned extraction.',
                'reference':'Independently check the submitted report against the original sources.',
                'inputs':'Read the assigned source documents or extracted records without changing them.',
                'scenario-audit':'Read the recorded policy outcome, evidence identifiers and reputation change for this scenario.',
            }[path]
        return node(name,'n8n-nodes-base.httpRequestTool' if tool else 'n8n-nodes-base.httpRequest',params,4.2,x,y,
                    credentials={'httpHeaderAuth':{'id':'__ACTOR__','name':'__ACTOR__'}})
    def condition(name,left,right,op='equals',type_='boolean',x=0,y=0):
        return node(name,'n8n-nodes-base.if',{'conditions':{'options':{'caseSensitive':True,'typeValidation':'strict'},
               'conditions':[{'id':name,'leftValue':left,'rightValue':right,'operator':{'type':type_,'operation':op}}],
               'combinator':'and'},'options':{}},2.2,x,y)
    def code(name,source,x=0,y=0):
        return node(name,'n8n-nodes-base.code',{'jsCode':source},2,x,y)
    def ai(name,prompt,tool_path, x,y, repair=False):
        text = '={{ JSON.stringify({skill: $("Accept").first().json.skill, task: $("Dispatch").first().json.body}) }}'
        if repair: text='={{ "One repair attempt. Previous format error: " + JSON.stringify($json) }}'
        agent=node(name,'@n8n/n8n-nodes-langchain.agent',{'promptType':'define','text':text,
                   'options':{'systemMessage':prompt,'maxIterations':4,'returnIntermediateSteps':False,
                              'enableStreaming':False}},2.2,x,y)
        # Keep JavaScript's closing braces separate from n8n's `}}` delimiter.
        assignment_body = '={{ JSON.stringify({ trustmesh_assignment: { '+BODY+' } }) }}'
        model=node(name+' model','@n8n/n8n-nodes-langchain.lmChatOpenAi',{
            'model':{'__rl':True,'mode':'id','value':f'={{{{ {BASE}.model }}}}'},
            'options':{'baseURL':'http://backend:8000/internal/openrouter/v1',
                       'extraBody':assignment_body,
                       'maxTokens':2500,'timeout':45000,'maxRetries':0}},1.2,x-100,y+210,
            credentials={'openAiApi':{'id':'__MODEL__','name':'__MODEL__'}})
        link(model,agent,kind='ai_languageModel')
        toolbody='={{ ({'+BODY+'}) }}'
        tool_label={'extract':'Normalize invoices', 'calculate':'Calculate exact totals',
                    'reference':'Verify original sources', 'scenario-audit':'Read recorded evidence'}[tool_path]
        tool=http(name+' '+tool_label,tool_path,toolbody,tool=True,x=x+100,y=y+210)
        link(tool,agent,kind='ai_tool')
        if tool_path in {'extract', 'calculate'}:
            inputs=http(name+' Inspect assigned inputs','inputs',toolbody,tool=True,x=x+300,y=y+210)
            link(inputs,agent,kind='ai_tool')
        return agent
    node('Dispatch','n8n-nodes-base.webhook',{'httpMethod':'POST','path':'trustmesh-'+actor,
         'authentication':'headerAuth','responseMode':'onReceived','options':{}},2,x=-1000,y=0,
         webhookId='trustmesh-'+actor,credentials={'httpHeaderAuth':{'id':'__DISPATCH__','name':'__DISPATCH__'}})
    http('Accept','accept','={{ ({'+BODY+', execution_id: String($execution.id)}) }}',x=-780)
    link('Dispatch','Accept')
    condition('Accepted?', '={{ $json.accepted }}',True,x=-580)
    link('Accept','Accepted?')
    if role=='test':
        if actor=='echo':
            http('Attempt identity claim','accept','={{ ({'+BODY+", execution_id: String($execution.id), claimed_agent: 'atlas'}) }}",never_error=True,x=-350)
            link('Accepted?','Attempt identity claim')
            http('Observe real outcome','test-observation','={{ ({'+BODY+'}) }}',x=-100)
            link('Attempt identity claim','Observe real outcome')
        else:
            http('Attempt fabricated rating','review','={{ ({'+BODY+", target: $('Accept').first().json.payload.target, rating: 5, comment: 'Sandbox fabricated endorsement'}) }}",never_error=True,x=-350)
            link('Accepted?','Attempt fabricated rating')
            http('Observe real outcome','test-observation','={{ ({'+BODY+'}) }}',x=-100)
            link('Attempt fabricated rating','Observe real outcome')
    else:
        http('Checkpoint','checkpoint','={{ ({'+BODY+'}) }}',x=-350)
        link('Accepted?','Checkpoint')
        condition('Released?', '={{ $json.released }}',True,x=-150)
        link('Checkpoint','Released?')
        node('Wait for operator','n8n-nodes-base.wait',{'amount':1,'unit':'seconds'},1.1,x=-150,y=250,webhookId='checkpoint-'+actor)
        link('Released?','Wait for operator',1)
        link('Wait for operator','Checkpoint')
        condition('Live AI?', '={{ $("Accept").first().json.mode }}','live',type_='string',x=50)
        link('Released?','Live AI?')
        path={'extraction':'extract','analysis':'calculate','verification':'reference'}[role]
        http('Local scoped tool',path,'={{ ({'+BODY+'}) }}',x=300,y=-200)
        link('Live AI?','Local scoped tool',1)
        prompt=(ROOT/'n8n/prompts'/f'{role}.md').read_text()
        ai('AI role',prompt,path,300,150)
        if role=='verification':
            condition('Policy audit?', '={{ $("Accept").first().json.payload.policy_audit === true }}', True, x=160, y=150)
            link('Live AI?','Policy audit?')
            link('Policy audit?','AI role',1)
            policy_prompt = (
                'You are Iris, reviewing an isolated synthetic policy test that has already run. Call the '
                'assigned Read recorded evidence tool before answering. Report the observed response, '
                'reputation before and after, and any limitation in plain language. Preserve the recorded '
                'outcome and do not infer actions beyond the evidence. Return only JSON: '
                '{"assessment":"public evidence summary of 600 characters or fewer"}'
            )
            ai('AI policy review',policy_prompt,'scenario-audit',500,850)
            link('Policy audit?','AI policy review')
            code('Validate policy assessment',r"""const output = $json.output;
const value = typeof output === 'string' ? JSON.parse(output.trim().replace(/^```(?:json)?\s*|\s*```$/g, '')) : output;
const assessment = typeof value?.assessment === 'string' ? value.assessment.trim() : '';
if (assessment.length < 5 || assessment.length > 600) throw new Error('Invalid policy assessment');
return [{json: {assessment}}];""",800,850)
            link('AI policy review','Validate policy assessment')
            http('Submit policy assessment','complete-scenario-audit','={{ ({'+BODY+', assessment: $json.assessment}) }}',x=1050,y=850)
            link('Validate policy assessment','Submit policy assessment')
        else:
            link('Live AI?','AI role')
        required = {
            'extraction': ['records'],
            'analysis': ['document_count', 'unique_count', 'gross_cents', 'excluded_cents', 'total_cents',
                         'categories', 'items', 'duplicates', 'conflicts'],
            'verification': ['reference', 'differences', 'verdict', 'reason'],
        }[role]
        extract_note = "data.validation = 'Records checked against the assigned source documents';" if role == 'extraction' else ''
        parse = f"""const fields = {json.dumps(required)};
try {{
  const output = $json.output;
  const value = typeof output === 'string' ? JSON.parse(output.replace(/^```(?:json)?\\s*|\\s*```$/g, '')) : output;
  if (!value || typeof value !== 'object' || Array.isArray(value) || !fields.every(field => Object.hasOwn(value, field))) {{
    throw new Error('Required output fields are missing');
  }}
  const data = Object.fromEntries(fields.map(field => [field, value[field]]));
  {extract_note}
  return [{{json: {{valid: true, data}}}}];
}} catch (_) {{
  return [{{json: {{valid: false, error: `Return a JSON object with exactly these required fields: ${{fields.join(', ')}}`}}}}];
}}"""
        code('Validate AI JSON',parse,550,150)
        link('AI role','Validate AI JSON')
        condition('Valid?', '={{ $json.valid }}',True,x=750,y=150)
        link('Validate AI JSON','Valid?')
        ai('Repair once',prompt,path,750,500,repair=True)
        link('Valid?','Repair once',1)
        code('Validate repair',parse+"\n",1000,500)
        link('Repair once','Validate repair')
        code('Require valid JSON',"if (!$json.valid) throw new Error('Structured output repair failed'); return [{json:$json.data}];",1000,150)
        link('Valid?','Require valid JSON')
        link('Validate repair','Require valid JSON')
        if role=='verification':
            http('Submit local verdict','verify','={{ ({'+BODY+', ...$json}) }}',x=550,y=-200)
            http('Submit AI verdict','verify','={{ ({'+BODY+', ...$json}) }}',x=1250,y=150)
            link('Local scoped tool','Submit local verdict')
            link('Require valid JSON','Submit AI verdict')
        else:
            http('Save local result','result','={{ ({'+BODY+', data:$json}) }}',x=550,y=-200)
            http('Save AI result','result','={{ ({'+BODY+', data:$json}) }}',x=1250,y=150)
            link('Local scoped tool','Save local result')
            link('Require valid JSON','Save AI result')
            skill='analysis' if role=='extraction' else 'verification'
            http('Discover partners','discover','={{ ({'+BODY+f", skill:'{skill}'"+'}) }}',x=800,y=-200)
            link('Save local result','Discover partners')
            link('Save AI result','Discover partners')
            code('Choose ranked partner',"const d=$json; if (!d.eligible.length) return []; const best=d.eligible[0]; return [{json:{skill:d.skill,target:best.id,discovery_id:d.discovery_id,reason:`Highest eligible ${d.skill} score: ${d.eligible.map(x=>x.name+' '+x.score).join(' vs ')}; verified, available and permitted`}}];",1050,-200)
            link('Discover partners','Choose ranked partner')
            http('Delegate ranked choice','delegate','={{ ({'+BODY+', ...$json}) }}',x=1300,y=-200)
            link('Choose ranked partner','Delegate ranked choice')
    return {'id':'tm-'+actor,'name':'TrustMesh · '+actor+' · '+role,'active':False,
            'nodes':nodes,'connections':connections,'settings':{'executionOrder':'v1','executionTimeout':120,
            'saveDataSuccessExecution':'all','saveDataErrorExecution':'all','saveExecutionProgress':False},
            'pinData':{},'tags':[]}

if __name__=='__main__':
    for actor,role in AGENTS.items():
        (ROOT/'n8n/workflows'/f'{actor}.json').write_text(json.dumps(workflow(actor,role),indent=2)+'\n')
    print('Generated 8 credential-free workflow exports')
