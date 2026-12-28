import { expect, test } from '@playwright/test'
import type { APIRequestContext } from '@playwright/test'

const headers={'X-TrustMesh':'operator'}
const email=process.env.TRUSTMESH_LOGIN_EMAIL||''
const password=process.env.TRUSTMESH_LOGIN_PASSWORD||''
async function authenticate(request: APIRequestContext){
  const response=await request.post('/api/auth/login',{headers,data:{email,password}})
  expect(response.ok()).toBeTruthy()
}
let originalAvailability:{id:string;available:boolean}[]=[]
test.beforeAll(async({request})=>{
  await authenticate(request)
  originalAvailability=await (await request.get('/api/agents?include_test=true')).json()
  const response=await request.post('/api/agents/restore',{headers})
  expect(response.ok()).toBeTruthy()
})
test.afterAll(async({request})=>{
  await authenticate(request)
  for(const agent of originalAvailability)await request.patch(`/api/agents/${agent.id}/availability`,{headers,data:{available:agent.available}})
})
const browserErrors=new WeakMap<object,string[]>()
test.afterEach(async({page})=>{expect(browserErrors.get(page)||[]).toEqual([])})
test.beforeEach(async({page})=>{
  const errors:string[]=[];browserErrors.set(page,errors)
  page.on('pageerror',error=>errors.push(error.message))
  page.on('console',message=>{if(message.type()==='error')errors.push(message.text())})
  await authenticate(page.request)
  await page.goto('/')
  await expect(page.getByRole('heading',{name:'Good work starts with trust.'})).toBeVisible()
  await expect(page.getByRole('combobox',{name:'Execution mode'})).toHaveValue('live')
  await page.getByRole('combobox',{name:'Execution mode'}).selectOption('local')
})

test('workspace requires sign in and supports signing out',async({page})=>{
  await page.getByRole('button',{name:'Sign out',exact:true}).click()
  await expect(page.getByRole('heading',{name:'Sign in',exact:true})).toBeVisible()
  const denied=await page.request.get('/api/agents')
  expect(denied.status()).toBe(401)
  await page.getByRole('textbox',{name:'Email'}).fill(email)
  await page.getByLabel('Password',{exact:true}).fill(password)
  await page.getByRole('button',{name:'Sign in',exact:true}).click()
  await expect(page.getByRole('heading',{name:'Good work starts with trust.'})).toBeVisible()
})

test('real three-agent audit, source evidence, read-only replay and refresh',async({page})=>{
  const errors:string[]=[]
  page.on('pageerror',error=>errors.push(error.message))
  await page.getByRole('button',{name:'Run invoice audit',exact:true}).click()
  await expect(page.getByRole('region',{name:'Verified audit result'})).toContainText('$1,248.00')
  await expect(page.getByRole('region',{name:'Verified audit result'})).toContainText('$340.00')
  const notices=page.getByRole('region',{name:'Notifications'})
  const verified=notices.getByRole('button',{name:/Audit verified/})
  await verified.click()
  await expect(verified).toHaveAttribute('aria-pressed','true')
  await page.screenshot({path:'../docs/evidence/verified-run.png',fullPage:true})
  await page.locator('.why-bar').click()
  await expect(page.getByRole('complementary',{name:'Evidence inspector'})).toContainText('Highest')
  const before=await page.request.get('/api/runs')
  const count=(await before.json()).length
  await page.getByRole('button',{name:'Replay persisted events'}).click()
  await expect(page.getByText('REPLAY · read only')).toBeVisible()
  await page.getByRole('button',{name:'Pause replay'}).click()
  await page.getByRole('button',{name:'Next replay event'}).click()
  const after=await page.request.get('/api/runs')
  expect((await after.json()).length).toBe(count)
  await page.getByRole('button',{name:'Return to live view'}).click()
  await expect(verified).toBeVisible()
  await notices.getByRole('button',{name:'Close notification'}).click()
  await expect(verified).toHaveCount(0)
  await page.reload()
  await expect(page.getByRole('region',{name:'Verified audit result'})).toContainText('$1,248.00')
  expect(errors).toEqual([])
})

test('editing a quantity changes the actual total',async({page})=>{
  await page.getByRole('button',{name:'Edit source batch',exact:true}).click()
  const source=page.getByRole('textbox',{name:'Source A invoice text'})
  await source.fill((await source.inputValue()).replace('Quantity: 3','Quantity: 4'))
  await page.getByRole('button',{name:'Save batch'}).click()
  await page.getByRole('button',{name:'Run invoice audit',exact:true}).click()
  await expect(page.getByRole('region',{name:'Verified audit result'})).toContainText('$1,488.00')
})

test('directory availability causes autonomous alternate discovery',async({page})=>{
  const initial=await (await page.request.get('/api/agents')).json()
  const atlas=initial.find((a:{id:string})=>a.id==='atlas')
  try{
    await page.getByRole('button',{name:'Agent directory',exact:true}).click()
    const row=page.locator('.directory-row').filter({hasText:'Atlas'})
    await row.getByRole('checkbox').uncheck()
    await page.getByRole('button',{name:'Live network',exact:true}).click()
    await page.getByRole('button',{name:'Run invoice audit',exact:true}).click()
    await expect(page.getByRole('region',{name:'Verified audit result'})).toContainText('$1,248.00')
    const latest=await (await page.request.get('/api/runs')).json()
    const run=await (await page.request.get('/api/runs/'+latest[0].id)).json()
    expect(run.attempts.some((t:{actor_id:string})=>t.actor_id==='reed')).toBeTruthy()
  }finally{
    await page.request.patch('/api/agents/atlas/availability',{headers,data:{available:atlas.available}})
  }
})

test('policy scenarios preserve the selected execution mode',async({page})=>{
  await page.route('**/api/health',async route=>{
    const response=await route.fetch()
    await route.fulfill({response,json:{...await response.json(),live_available:true}})
  })
  await page.reload()
  const scenario=page.getByRole('combobox',{name:'Run scenario'})
  const mode=page.getByRole('combobox',{name:'Execution mode'})
  await expect(mode.getByRole('option',{name:'Live AI',exact:true})).toBeEnabled()
  for(const label of ['Impersonation','Fake reviews']){
    await mode.selectOption('live')
    await scenario.selectOption({label})
    await expect(mode).toBeEnabled()
    await expect(mode).toHaveValue('live')
    await mode.selectOption('local')
    await expect(mode).toHaveValue('local')
  }
})

for(const [label,name] of [['Impersonation','impersonation'],['Fake reviews','fake-reviews'],['Bad work','bad-work']]){
  test('independent attack: '+name,async({page})=>{
    const subject=name==='bad-work'?'mal':name==='fake-reviews'?'atlas':'echo'
    const skill=name==='impersonation'?'test':'analysis'
    const before=(await (await page.request.get('/api/agents/'+subject)).json()).skills[skill]
    await page.getByRole('combobox',{name:'Run scenario'}).selectOption({label})
    await page.getByRole('button',{name:'Run scenario',exact:true}).click()
    const graph=page.getByRole('region',{name:'Live network workspace'})
    await expect(page.getByRole('button',{name:'Live network',exact:true})).toHaveAttribute('aria-current','page')
    await expect(graph.locator('.react-flow__node[data-id=mira]')).toBeVisible()
    await expect(graph.locator('.react-flow__node[data-id='+ (name==='bad-work'?'mal':name==='fake-reviews'?'echo-a':'echo') +']')).toBeVisible()
    await expect(graph.getByText('0 model responses',{exact:false})).toBeVisible()
    const evidence=page.locator('.scenario-evidence')
    await expect(evidence).toBeVisible()
    const skipped=name==='bad-work'&&(await evidence.textContent())?.includes('Not attempted')
    await expect(evidence).toContainText(skipped?'Not attempted':'Blocked')
    const after=(await (await page.request.get('/api/agents/'+subject)).json()).skills[skill]
    expect(after).toBe(Math.max(0,before-(name==='bad-work'&&!skipped?15:name==='impersonation'?10:0)))
    if(name!=='bad-work')await expect(graph.getByText(name==='impersonation'?'Identity claim blocked':'Rating blocked',{exact:true}).first()).toBeVisible()
    if(name==='fake-reviews'){
      const toast=page.getByRole('region',{name:'Notifications'}).getByRole('button',{name:/Scenario blocked/})
      await expect(toast).toBeVisible()
      await expect(toast).toBeHidden({timeout:6500})
    }
    if(name==='bad-work'){
      if(skipped) await expect(page.locator('.rejection-strip')).toHaveCount(0)
      else await expect(page.locator('.rejection-strip')).toContainText('$340.00')
      await expect(page.getByRole('region',{name:'Verified audit result'})).toContainText('$1,248.00')
      await expect(page.locator('.scenario-evidence .reputation-comparison')).toContainText(String(before))
      await expect(page.locator('.scenario-evidence .reputation-comparison')).toContainText(String(Math.max(0,before-(skipped?0:15))))
      await expect(graph.locator('.react-flow__node[data-id=mal]')).toBeInViewport({ratio:0.85})
      await page.screenshot({path:skipped?'../docs/evidence/bad-work-not-attempted.png':'../docs/evidence/bad-work-recovered.png',fullPage:true})
    }
  })
}

test('real held workflow can be stopped without downstream accepted work',async({page})=>{
  await page.getByRole('button',{name:'Edit source batch',exact:true}).click()
  await page.getByRole('checkbox',{name:/Hold at a real workflow checkpoint/}).check()
  await page.getByRole('button',{name:'Save batch'}).click()
  await page.getByRole('button',{name:'Run invoice audit',exact:true}).click()
  await expect(page.getByText('Diagnostic checkpoint held.')).toBeVisible()
  await expect.poll(async()=>{
    const list=await (await page.request.get('/api/runs')).json()
    const state=await (await page.request.get('/api/runs/'+list[0].id)).json()
    return state.attempts[0].execution_id
  }).not.toBeNull()
  await page.screenshot({path:'../docs/evidence/active-checkpoint.png',fullPage:true})
  await page.getByRole('button',{name:'Agent directory',exact:true}).click()
  await expect(page.getByRole('button',{name:'Stop run',exact:true})).toBeVisible()
  await page.getByRole('button',{name:'Stop run',exact:true}).click()
  await page.getByRole('button',{name:'Live network',exact:true}).click()
  await expect(page.getByText('Run stopped. Further work is blocked.')).toBeVisible()
  const latest=await (await page.request.get('/api/runs')).json()
  const run=await (await page.request.get('/api/runs/'+latest[0].id)).json()
  expect(run.attempts).toHaveLength(1)
  expect(run.artifacts).toHaveLength(0)
  expect(run.ledger).toHaveLength(0)
  await page.screenshot({path:'../docs/evidence/stopped-run.png',fullPage:true})
})

for(const [width,height] of [[1440,900],[1366,768],[390,844]]){
  test(`presentation at ${width}×${height}`,async({page})=>{
    await page.setViewportSize({width,height})
    await expect(page.getByRole('button',{name:'Run invoice audit',exact:true})).toBeVisible()
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth)).toBeTruthy()
    await page.screenshot({path:`../docs/evidence/workspace-${width}x${height}.png`,fullPage:true})
    await page.emulateMedia({reducedMotion:'reduce'})
    await page.getByRole('button',{name:'Agent directory',exact:true}).click()
    await expect(page.getByRole('heading',{name:'Agent directory'})).toBeVisible()
    await page.getByRole('button',{name:'Edit Atlas',exact:true}).click()
    await expect(page.getByRole('spinbutton',{name:'analysis score'})).toBeVisible()
    await page.getByRole('button',{name:'Cancel',exact:true}).click()
    await page.getByRole('button',{name:'Settings',exact:true}).click()
    await expect(page.getByRole('heading',{name:'Settings'})).toBeVisible()
    await expect(page.getByRole('radio')).toHaveCount(3)
    await expect(page.getByRole('link',{name:'Open n8n portal'})).toHaveAttribute('href', /^http:\/\/[^/]+:\d+\/$/)
    await page.getByRole('button',{name:'Open live network',exact:true}).click()
    await page.getByRole('button',{name:'Fullscreen live network'}).click()
    await expect(page.getByRole('button',{name:'Exit network fullscreen'})).toBeVisible()
    await page.getByRole('button',{name:'Exit network fullscreen'}).click()
  })
}
