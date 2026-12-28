import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { motion } from 'motion/react'
import { Activity as ActivityIcon, ArrowDownToLine, ArrowRight, BadgeCheck, BookOpen, Check, CheckCheck, ChevronDown, ChevronRight, ChevronUp, CircleHelp, Clock3, FilePenLine, FileText, History, LoaderCircle, LogOut, Network, PanelLeftClose, PanelLeftOpen, PanelRightClose, PanelRightOpen, Pause, Pencil, Play, RotateCcw, Settings, ShieldCheck, SkipForward, Square, Users, Wifi, WifiOff, X } from 'lucide-react'
import { Button } from './components/ui/button'
import { Dialog } from './components/ui/dialog'
import { Avatar, NetworkCanvas } from './components/NetworkCanvas'
import { Inspector } from './components/Inspector'
import { SettingsScreen } from './components/SettingsScreen'
import { AgentEditor } from './components/AgentEditor'
import type { AgentChanges } from './components/AgentEditor'
import { Notifications, useNotifications } from './components/Notifications'
import { api, clock, money, post } from './api'
import type { Activity, Agent, Health, Report, Run, Source, Verification, WorkspaceSettings } from './types'

type Screen = 'network' | 'directory' | 'history' | 'settings' | 'help'
const screens = [
  {id:'network', label:'Live network', icon:Network, title:'Good work starts with trust.'},
  {id:'directory', label:'Agent directory', icon:Users, title:'Agent directory'},
  {id:'history', label:'Run history', icon:History, title:'Run history'},
  {id:'settings', label:'Settings', icon:Settings, title:'Settings'},
  {id:'help', label:'How TrustMesh works', icon:CircleHelp, title:'How TrustMesh works'},
] as const
const RUN_TYPES = [
  {value:'impersonation',label:'Impersonation'},
  {value:'fake-reviews',label:'Fake reviews'},
  {value:'bad-work',label:'Bad work'},
  {value:'normal',label:'No attack (normal run)'},
] as const
type RunType = typeof RUN_TYPES[number]['value']
const ACTIVE=['running','stopping']
const eventIcon=(event:Activity)=>event.outcome==='rejected'?X:event.type==='discovery'?Users:event.type==='delegated'?ArrowRight:event.type==='trust_changed'?ShieldCheck:event.type==='run_completed'?CheckCheck:event.type.includes('stop')?Square:ActivityIcon

function Result({report,onInspect}:{report:Report;onInspect:()=>void}){
  return <motion.section className="result-strip" initial={{opacity:0,y:8}} animate={{opacity:1,y:0}} aria-label="Verified audit result"><div className="result-total"><span><BadgeCheck size={14}/> Independently verified</span><strong>{money(report.total_cents)}</strong></div><div className="result-equation"><div><small>Original batch</small><span>{money(report.gross_cents)}</span></div><span className="equation-minus">−</span><div><small>Exact duplicate</small><span>{money(report.excluded_cents)}</span></div></div><div className="category-breakdown">{Object.entries(report.categories).map(([category,amount])=><div key={category}><span>{category}</span><strong>{money(amount)}</strong></div>)}</div><Button variant="ghost" size="icon" aria-label="Inspect verified result" onClick={onInspect}><ChevronRight size={19}/></Button></motion.section>
}

export default function App({onSignOut}:{onSignOut:()=>Promise<void>}){
  const client=useQueryClient()
  const [runId,setRunId]=useState<string|null>(()=>localStorage.getItem('trustmesh-run'))
  const [selectedAgent,setSelectedAgent]=useState<string|null>(null)
  const [selectedEvent,setSelectedEvent]=useState<string|null>(null)
  const [inspector,setInspector]=useState(true)
  const [timeline,setTimeline]=useState(true)
  const [panel,setPanel]=useState<'batch'|null>(null)
  const [tab,setTab]=useState<Screen>('network')
  const [sidebarCollapsed,setSidebarCollapsed]=useState(()=>{
    const saved=localStorage.getItem('trustmesh-sidebar-collapsed')
    return saved===null ? window.matchMedia('(max-width:760px)').matches : saved==='true'
  })
  const [fullscreen,setFullscreen]=useState(false)
  const networkRef=useRef<HTMLElement>(null)
  const [taskId,setTaskId]=useState(()=>localStorage.getItem('trustmesh-task')||'office-audit')
  const [mode,setMode]=useState<'local'|'live'>('live')
  const [customSources,setCustomSources]=useState<Record<string,Source[]>>({})
  const [draft,setDraft]=useState<Source[]>([])
  const [checkpoint,setCheckpoint]=useState(false)
  const [busy,setBusy]=useState(false)
  const [availabilityOverrides,setAvailabilityOverrides]=useState<Record<string,boolean>>({})
  const [runType,setRunType]=useState<RunType>('normal')
  const [editedAgentId,setEditedAgentId]=useState<string|null>(null)
  const trackedRuns=useRef(new Set<string>())
  const notifiedRuns=useRef(new Set<string>())
  const {notices,notify,dismiss}=useNotifications()
  const [connection,setConnection]=useState<'connecting'|'connected'|'reconnecting'|'idle'>('idle')
  const [playhead,setPlayhead]=useState<number|null>(null)
  const [playing,setPlaying]=useState(false)
  const [follow,setFollow]=useState(true)
  const [elapsed,setElapsed]=useState(0)
  const listRef=useRef<HTMLDivElement>(null)
  const health=useQuery({queryKey:['health'],queryFn:()=>api<Health>('/health'),refetchInterval:5000})
  const settings=useQuery({queryKey:['settings'],queryFn:()=>api<WorkspaceSettings>('/settings')})
  const task=settings.data?.tasks.find(item=>item.id===taskId)??settings.data?.tasks[0]
  const sources=task?(customSources[task.id]??task.documents):[]
  const navigate=(screen:Screen)=>{
    setTab(screen)
    if(window.matchMedia('(max-width:600px)').matches)setSidebarCollapsed(true)
  }
  const showingNetwork=tab==='network'
  const scriptedRun=runType==='impersonation'||runType==='fake-reviews'
  const screen=screens.find(item=>item.id===tab)!
  const toggleFullscreen=()=>{
    if(fullscreen){
      if(document.fullscreenElement===networkRef.current)void document.exitFullscreen().catch(()=>{})
      setFullscreen(false)
      return
    }
    setFullscreen(true)
    if(networkRef.current?.requestFullscreen)void networkRef.current.requestFullscreen().catch(()=>{})
  }
  useEffect(()=>{
    const onChange=()=>setFullscreen(document.fullscreenElement===networkRef.current)
    const onKey=(event:KeyboardEvent)=>{if(event.key==='Escape'&&!document.fullscreenElement)setFullscreen(false)}
    document.addEventListener('fullscreenchange',onChange)
    window.addEventListener('keydown',onKey)
    return()=>{document.removeEventListener('fullscreenchange',onChange);window.removeEventListener('keydown',onKey)}
  },[])
  const runQuery=useQuery({queryKey:['run',runId],queryFn:()=>api<Run>(`/runs/${runId}`),enabled:!!runId,refetchInterval:1000})
  const run=runQuery.data||null
  const profiles=useQuery({queryKey:['agents'],queryFn:()=>api<Agent[]>('/agents?include_test=true'),refetchInterval:2000})
  const runs=useQuery({queryKey:['runs'],queryFn:()=>api<Run[]>('/runs'),refetchInterval:5000})
  const agents=(profiles.data||[]).map(agent=>({...agent,available:availabilityOverrides[agent.id]??agent.available}))
  const active=!!run&&ACTIVE.includes(run.status)
  const editedAgent=agents.find(agent=>agent.id===editedAgentId)
  const events=useMemo(()=>run?.events||[],[run?.events])
  const visibleEvents=useMemo(()=>playhead===null?events:events.slice(0,playhead),[events,playhead])
  const viewedRun=useMemo(()=>{
    if(!run||playhead===null)return run
    let historicalStatus='running'
    for(const event of visibleEvents){
      if(event.type==='stop_requested')historicalStatus='stopping'
      if(event.type==='run_stopped')historicalStatus='stopped'
      if(event.type==='run_blocked')historicalStatus='blocked'
      if(event.type==='worker_failed')historicalStatus='failed'
      if(event.type==='verification'&&event.outcome==='review')historicalStatus='review'
      if(event.type==='run_completed'||event.type==='scenario_ai_assessed'||
        (event.type==='scenario_evidence'&&(run.mode!=='live'||run.scenario==='bad-work')&&historicalStatus==='running'))historicalStatus='completed'
    }
    return {...run,status:historicalStatus,events:visibleEvents,
      stop_requested:visibleEvents.some(e=>e.type==='stop_requested'),
      result:visibleEvents.some(e=>e.type==='run_completed')?run.result:null,
      evidence:visibleEvents.some(e=>e.type==='scenario_evidence')?run.evidence:null,
      error:['failed','blocked','review'].includes(historicalStatus)?run.error:null}
  },[run,playhead,visibleEvents])
  const viewedResult=viewedRun?.result

  const selected=visibleEvents.find(e=>e.id===selectedEvent)
  const decisions=visibleEvents.filter(e=>e.type==='delegated'||e.type==='discovery')
  const lastDiscovery=decisions.filter(e=>e.data.skill==='analysis').at(-1)??decisions.at(-1)
  const rejection=visibleEvents.find(e=>e.type==='verification'&&e.outcome==='rejected')
  const verification=rejection?.data as unknown as Verification|undefined
  const status=playhead!==null?'Replay':run?.status||'ready'
  const modelResponses=visibleEvents.filter(event=>event.type==='model_tool_selected'||event.type==='model_answered')
  const toolEvents=visibleEvents.filter(event=>['tool_completed','identity_rejected','review_rejected'].includes(event.type))
  const latestTrace=visibleEvents.filter(event=>['model_requested','model_tool_selected','model_answered','tool_completed','identity_rejected','review_rejected'].includes(event.type)).at(-1)
  const policyLab=run?.scenario==='impersonation'||run?.scenario==='fake-reviews'
  const runModel=run?.events.find(event=>event.type==='run_started')?.data.model

  useEffect(()=>{
    if(runId)localStorage.setItem('trustmesh-run',runId)
    else localStorage.removeItem('trustmesh-run')
    setPlayhead(null);setPlaying(false);setSelectedEvent(null);setSelectedAgent(null)
  },[runId])
  useEffect(()=>{
    if(!runId){setConnection('idle');return}
    let alive=true,socket:WebSocket|undefined,timer:ReturnType<typeof setTimeout>
    let cursor=0
    const connect=()=>{
      setConnection(cursor?'reconnecting':'connecting')
      socket=new WebSocket(`${location.protocol==='https:'?'wss:':'ws:'}//${location.host}/api/runs/${runId}/events?after=${cursor}`)
      socket.onopen=()=>{if(alive)setConnection('connected')}
      socket.onmessage=message=>{
        const event=JSON.parse(message.data) as Activity
        if(event.type==='heartbeat')return
        cursor=Math.max(cursor,event.seq)
        client.setQueryData<Run>(['run',runId],previous=>previous?{...previous,events:[...new Map([...previous.events,event].map(e=>[e.id,e])).values()].sort((a,b)=>a.seq-b.seq)}:previous)
        if(['run_completed','verification','trust_changed','scenario_evidence','scenario_ai_assessed','run_blocked','run_stopped','worker_failed'].includes(event.type)){
          void client.invalidateQueries({queryKey:['run',runId]});void client.invalidateQueries({queryKey:['agents']})
        }
      }
      socket.onclose=()=>{if(alive){setConnection('reconnecting');timer=setTimeout(connect,1800)}}
      socket.onerror=()=>socket?.close()
    }
    connect()
    return()=>{alive=false;clearTimeout(timer);socket?.close()}
  },[runId,client])
  useEffect(()=>{
    const update=()=>setElapsed(run?Math.max(0,Math.floor(((run.finished_at?new Date(run.finished_at).getTime():Date.now())-new Date(run.created_at).getTime())/1000)):0)
    update();const timer=setInterval(update,1000);return()=>clearInterval(timer)
  },[run?.created_at,run?.finished_at,run])
  useEffect(()=>{if(follow&&listRef.current)listRef.current.scrollTo({top:listRef.current.scrollHeight,behavior:'instant'})},[visibleEvents.length,follow])
  useEffect(()=>{
    if(!playing||playhead===null)return
    if(playhead>=events.length){setPlaying(false);return}
    const timer=setTimeout(()=>setPlayhead(n=>n===null?null:n+1),850)
    return()=>clearTimeout(timer)
  },[playing,playhead,events.length])

  useEffect(()=>{
    if(!run||!['completed','stopped','review'].includes(run.status))return
    const kind=run.scenario?'scenario_evidence':run.status==='stopped'?'run_stopped':'verification'
    const evidence=run.events.filter(event=>event.type===kind).at(-1)
    if(evidence){setSelectedEvent(evidence.id);setSelectedAgent(null);setInspector(true)}
    if(run.scenario==='bad-work'&&run.status==='completed')setTimeline(false)
  },[run?.id,run?.status])

  useEffect(()=>{
    if(!run)return
    if(ACTIVE.includes(run.status)){trackedRuns.current.add(run.id);return}
    if(!trackedRuns.current.has(run.id)||notifiedRuns.current.has(run.id))return
    notifiedRuns.current.add(run.id)
    if(run.status==='failed')notify('Run could not complete',run.error??undefined,'error')
    else if(run.status==='blocked')notify('Run blocked',run.error??undefined,'error')
    else if(run.status==='review')notify('Human review required',run.error??undefined)
    else if(run.status==='stopped')notify('Run stopped','Further work was blocked.')
    else if(run.evidence)notify(`Scenario ${run.evidence.status.toLowerCase()}`,run.evidence.observed_response,run.evidence.status==='Blocked'?'success':'info')
    else if(run.result)notify('Audit verified',`${money(run.result.total_cents)} independently verified.`,'success')
  },[run,notify])
  const offline=health.isError||runQuery.isError
  useEffect(()=>{if(offline)notify('Connection interrupted','TrustMesh could not load data. Check that the Docker services are running.','error')},[offline,notify])
  useEffect(()=>{
    if(health.data?.worker==='unavailable')notify('n8n unavailable',health.data.worker_message,'error')
  },[health.data?.worker,health.data?.worker_message,notify])

  const execute=useCallback(async(action:()=>Promise<unknown>)=>{
    setBusy(true)
    try{await action()}catch(e){notify('Request failed',e instanceof Error?e.message:'Check the connection and retry.','error')}
    finally{setBusy(false)}
  },[notify])
  const chooseRun=(next:Run)=>{trackedRuns.current.add(next.id);setMode(next.mode);client.setQueryData(['run',next.id],next);setRunId(next.id);setTab('network');setInspector(true);setTimeline(true);void client.invalidateQueries({queryKey:['runs']})}
  const start=()=>execute(async()=>{
    if(runType==='normal'){
      chooseRun(await post<Run>('/runs',{documents:sources,mode,checkpoint,task_id:task?.id}))
    }else{
      const options=runType==='bad-work'?{mode,documents:sources}:{mode}
      chooseRun(await post<Run>(`/scenarios/${runType}`,options))
    }
  })
  const saveAgent=async(changes:AgentChanges)=>{
    if(!editedAgent)return
    try{
      const updated=await api<Agent>(`/agents/${editedAgent.id}`,{method:'PATCH',body:JSON.stringify(changes)})
      client.setQueryData<Agent[]>(['agents'],previous=>previous?.map(agent=>agent.id===updated.id?updated:agent))
      setEditedAgentId(null)
      notify('Agent saved',`${updated.name}’s directory profile was updated.`,'success')
      await client.invalidateQueries({queryKey:['agents']})
    }catch(failure){
      notify('Agent could not be saved',failure instanceof Error?failure.message:undefined,'error')
    }
  }
  const stop=()=>execute(async()=>{const updated=await post<Run>(`/runs/${runId}/stop`);client.setQueryData(['run',runId],updated)})
  const onEvent=(event:Activity)=>{setSelectedEvent(event.id);setSelectedAgent(null);setInspector(true)}
  const onAgent=(id:string)=>{setSelectedAgent(id);setSelectedEvent(null);setInspector(true)}
  const availability=(id:string,v:boolean)=>{
    setAvailabilityOverrides(previous=>({...previous,[id]:v}))
    return execute(async()=>{
      try{
        await api(`/agents/${id}/availability`,{method:'PATCH',body:JSON.stringify({available:v})})
        await client.invalidateQueries({queryKey:['agents']})
      }finally{
        setAvailabilityOverrides(previous=>{const next={...previous};delete next[id];return next})
      }
    })
  }
  const edit=()=>{setDraft(structuredClone(sources));setPanel('batch')}
  const exportEvidence=()=>{
    if(!runId)return
    void execute(async()=>{const data=await api<Run>(`/runs/${runId}/export`);const url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));const link=document.createElement('a');link.href=url;link.download=`trustmesh-${runId}.json`;link.click();URL.revokeObjectURL(url)})
  }
  const returnClean=()=>{if(active)return;setRunId(null);setTab('network');setSelectedAgent(null);setSelectedEvent(null)}
  const workerReady=health.data?.worker==='ready'
  const runTask=run?.events.find(event=>event.type==='run_started')?.data.task_name
  const chooseTask=(id:string)=>{setTaskId(id);localStorage.setItem('trustmesh-task',id);if(!active)setRunId(null)}
  const saveModel=async(model:string)=>{
    try{
      const saved=await api<{model:string}>('/settings/model',{method:'PUT',body:JSON.stringify({model})})
      client.setQueryData<WorkspaceSettings>(['settings'],previous=>previous?{...previous,model:saved.model}:previous)
      notify('Model saved','The next Live AI run will use this model.','success')
      await client.invalidateQueries({queryKey:['health']})
    }catch(failure){
      notify('Model could not be saved',failure instanceof Error?failure.message:undefined,'error')
    }
  }

  return <div className={`app-shell ${sidebarCollapsed?'sidebar-collapsed':''} ${fullscreen?'network-fullscreen':''} ${viewedResult?'has-result':''} ${selectedAgent||selected?'inspecting':''} ${inspector?'with-inspector':''} ${timeline?'':'timeline-collapsed'}`}>
    <nav className="nav-rail" aria-label="Primary navigation">
      <a className="brand-mark" href="#" aria-label="TrustMesh home" onClick={event=>{event.preventDefault();navigate('network')}}><img src="/mark.svg" width="34" height="34" alt=""/></a>
      <div className="rail-links" id="workspace-navigation">{screens.map(({id,label,icon:Icon})=><button key={id} className={tab===id?'rail-active':''} aria-current={tab===id?'page':undefined} aria-label={label} title={label} onClick={()=>navigate(id)}><Icon size={20}/><span className="rail-label">{label}</span></button>)}</div>
      <div className="rail-bottom"><button aria-label={sidebarCollapsed?'Expand sidebar':'Collapse sidebar'} title={sidebarCollapsed?'Expand sidebar':'Collapse sidebar'} aria-expanded={!sidebarCollapsed} aria-controls="workspace-navigation" onClick={()=>{const next=!sidebarCollapsed;setSidebarCollapsed(next);localStorage.setItem('trustmesh-sidebar-collapsed',String(next))}}>{sidebarCollapsed?<PanelLeftOpen size={20}/>:<PanelLeftClose size={20}/>}<span className="rail-label">Collapse sidebar</span></button></div>
    </nav>
    <header className="app-header"><div className="brand-word">TrustMesh<span className="brand-divider"/> <span className="workspace-label">Agent workspace</span></div><div className="header-right"><span className={`connection ${health.isError?'coral-text':''}`}>{health.isError?<WifiOff size={13}/>:<Wifi size={13}/>}<span>{health.isError?'Backend offline':runId?connection==='connected'?'Events connected':connection==='reconnecting'?'Reconnecting':'Connecting':'Local network'}</span></span><span className="header-divider"/><span className="sandbox-badge"><LockIcon/> Local sandbox</span><Button variant="ghost" size="icon" aria-label="Sign out" title="Sign out" onClick={()=>void execute(onSignOut)}><LogOut size={16}/></Button></div></header>
    <main className={`workspace ${showingNetwork?'':'workspace-screen'}`}><div className="workspace-toolbar"><div><div className="breadcrumb">WORKSPACE <ChevronRight size={11}/> {screen.label.toUpperCase()}</div><h1>{screen.title}</h1></div><div className="run-controls">{showingNetwork&&<select aria-label="Run scenario" value={runType} disabled={active||busy} onChange={event=>setRunType(event.target.value as RunType)}>{RUN_TYPES.map(type=><option key={type.value} value={type.value}>{type.label}</option>)}</select>}{showingNetwork&&<select aria-label="Execution mode" value={mode} disabled={active||busy} onChange={e=>setMode(e.target.value as 'local'|'live')}><option value="local">Local · rule-based</option><option value="live" disabled={!health.data?.live_available}>Live AI{!health.data?.live_available?' · not configured':''}</option></select>}{active?<Button variant="destructive" onClick={stop} disabled={busy||run?.stop_requested} aria-label="Stop run"><Square size={14}/>{run?.stop_requested?'Stopping…':'Stop run'}</Button>:showingNetwork&&<Button onClick={start} disabled={busy||(!scriptedRun&&!sources.length)||(mode==='live'&&!health.data?.live_available)||health.isError}><Play size={15} fill="currentColor"/>{busy?'Starting…':runType!=='normal'?'Run scenario':task?.id==='office-audit'?'Run invoice audit':'Run selected task'}</Button>}</div></div>
      {showingNetwork&&<div className="workspace-body"><div className="network-column"><section ref={networkRef} className="network-panel" aria-label="Live network workspace"><div className="canvas-heading"><div className="canvas-title"><span className={`live-dot ${active?'is-active':''}`}/><strong>Live network</strong><span className="run-status">{status}</span>{run&&<span className="canvas-mode">{run.mode==='local'?(run.scenario?'Scripted lab':'Rule-based'):(run.scenario?'Live AI defense':'Live AI')}</span>}{run&&<code className="run-id">#{run.id.slice(0,8)}</code>}</div><div className="canvas-actions">{run&&<span className="elapsed"><Clock3 size={12}/><span className="mono">{String(Math.floor(elapsed/60)).padStart(2,'0')}:{String(elapsed%60).padStart(2,'0')}</span></span>}<Button variant="ghost" size="icon" aria-label="Edit source batch" title="Edit source batch" onClick={edit}><FilePenLine size={16}/></Button><Button variant="ghost" size="icon" aria-label={inspector?'Hide inspector':'Show inspector'} onClick={()=>setInspector(!inspector)}>{inspector?<PanelRightClose size={17}/>:<PanelRightOpen size={17}/>}</Button>{fullscreen&&active&&<Button variant="destructive" onClick={stop} disabled={busy||run?.stop_requested}><Square size={14}/>{run?.stop_requested?'Stopping…':'Stop run'}</Button>}</div></div>
        <div className="graph-meta"><span>{!policyLab&&<><span className="mono">{(run?.documents.length??sources.length).toString().padStart(2,'0')}</span> source documents <span className="meta-separator">/</span></>} {run?.scenario?({'impersonation':'Identity claim','fake-reviews':'Fabricated reviews','bad-work':'Overstated report'}[run.scenario]||run.scenario):typeof runTask==='string'?runTask:run?'Invoice reconciliation':task?.name||'Invoice reconciliation'}</span><span><ShieldCheck size={12}/>{run?.scenario?'Shared reputation':'Verified identities'}</span></div>
        {agents.length?<NetworkCanvas key={run?.id||'ready'} agents={agents} events={visibleEvents} run={viewedRun} selected={selectedAgent||selected?.actor||null} onAgent={onAgent} onEvent={onEvent} fullscreen={fullscreen} onToggleFullscreen={toggleFullscreen} replaying={playhead!==null}/>:<div className="graph-loading"><LoaderCircle size={22} className="spin"/><p>{profiles.isError?'Agent directory unavailable. Check the backend.':'Connecting to the agent directory…'}</p></div>}

        {run&&<div className="run-trace" aria-label="Execution evidence">
          <span><strong>{run.mode==='live'?'Live AI':run.scenario?'Scripted input':'Rules'}</strong>{typeof runModel==='string'&&` · ${runModel}`} · {modelResponses.length} model responses · {toolEvents.length} tool or policy events</span>
          {latestTrace&&<button onClick={()=>onEvent(latestTrace)}>{latestTrace.summary} <ChevronRight size={12}/></button>}
        </div>}
        {lastDiscovery&&<button className="why-bar" onClick={()=>onEvent(lastDiscovery)}><span className="why-icon"><Users size={15}/></span><strong>Why this agent?</strong><span className="why-summary">{lastDiscovery.type==='delegated'?lastDiscovery.summary:'Compare eligible partners and excluded candidates'}</span><ChevronRight size={16}/></button>}
        {!run&&<div className="ready-bar"><ShieldCheck size={16}/><span>Start an audit to see discovery, delegation and verification unfold.</span><span className="small muted">No paid services required</span></div>}
      </section>
      {run?.checkpoint&&!run.checkpoint_released&&active&&!run.stop_requested&&<div className="checkpoint-banner"><Pause size={16}/><span><strong>Diagnostic checkpoint held.</strong> Work is waiting inside the real n8n execution.</span><Button variant="outline" size="sm" onClick={()=>execute(async()=>{await post(`/runs/${run.id}/release`);await client.invalidateQueries({queryKey:['run',runId]})})}>Release checkpoint</Button></div>}
      {viewedRun?.error&&<div className={`run-error ${viewedRun.status==='review'?'needs-review':''}`}><ShieldCheck size={18}/><div><strong>{viewedRun.status==='review'?'Human review required':viewedRun.status==='blocked'?'No eligible collaborator':'Run could not complete'}</strong><p>{viewedRun.error}</p></div><Button variant="outline" size="sm" onClick={()=>execute(async()=>chooseRun(await post<Run>(`/runs/${run!.id}/retry`)))}>Retry</Button></div>}
      {verification&&<button className="rejection-strip" onClick={()=>onEvent(rejection!)}><span className="rejection-icon"><X size={17}/></span><div><strong>{agents.find(a=>a.id===verification.report_actor)?.name||verification.report_actor}’s report was rejected</strong><small>Source comparison · {money(verification.discrepancy_cents)} discrepancy</small></div><div><s>{money(verification.proposed_cents)}</s><ArrowRight size={15}/><strong>{money(verification.verified_cents)}</strong></div><ChevronRight size={16}/></button>}
      {viewedRun?.status==='stopped'&&<div className="stopped-strip"><Square size={17}/><div><strong>Run stopped. Further work is blocked.</strong><p>{viewedRun.cancellation==='confirmed'?'All worker termination confirmed.':'Worker termination remains unconfirmed; late results and trust changes are rejected.'}</p></div></div>}
      {viewedResult&&<Result report={viewedResult} onInspect={()=>{const e=visibleEvents.filter(e=>e.type==='verification').at(-1);if(e)onEvent(e)}}/>}
      <section className={`timeline-panel ${timeline?'':'is-collapsed'}`} aria-label="Ordered run activity"><div className="timeline-heading"><div><ActivityIcon size={16}/><strong>Activity</strong><span className="event-count">{visibleEvents.length}</span>{playhead!==null&&<span className="pill replay-pill">REPLAY · read only</span>}</div><div className="timeline-actions">{run&&events.length>0&&<><Button variant="ghost" size="sm" aria-label={playhead===null?'Replay persisted events':'Return to live view'} onClick={()=>{setPlayhead(playhead===null?0:null);setPlaying(playhead===null);setTimeline(true)}}>{playhead===null?<><RotateCcw size={12}/> Replay</>:<><Wifi size={12}/> Live view</>}</Button>{playhead!==null&&<><Button variant="ghost" size="icon" aria-label={playing?'Pause replay':'Play replay'} onClick={()=>setPlaying(!playing)}>{playing?<Pause size={13}/>:<Play size={13}/>}</Button><Button variant="ghost" size="icon" aria-label="Next replay event" onClick={()=>{setPlaying(false);setPlayhead(Math.min(events.length,(playhead||0)+1))}}><SkipForward size={14}/></Button><span className="mono small muted">{playhead}/{events.length}</span></>}<Button variant="ghost" size="icon" aria-label="Export redacted run evidence" title="Export evidence" onClick={exportEvidence}><ArrowDownToLine size={14}/></Button></>}<Button variant="ghost" size="sm" onClick={()=>setFollow(!follow)} aria-label={follow?'Pause activity auto-follow':'Resume activity auto-follow'}>{follow?<Pause size={12}/>:<Play size={12}/>}<span className="autofollow-label">{follow?'Auto-follow':'View paused'}</span></Button><Button variant="ghost" size="icon" aria-label={timeline?'Collapse timeline':'Expand timeline'} onClick={()=>setTimeline(!timeline)}>{timeline?<ChevronDown size={15}/>:<ChevronUp size={15}/>}</Button></div></div>{timeline&&<div className="timeline-events" ref={listRef}>{visibleEvents.length?visibleEvents.map(event=>{const Icon=eventIcon(event);return <button className={`event-row ${selectedEvent===event.id?'event-selected':''} ${event.outcome==='rejected'?'event-rejected':''}`} key={event.id} onClick={()=>onEvent(event)}><span className="event-time mono">{clock(event.timestamp)}</span><span className="event-symbol"><Icon size={13}/></span><span className="event-actor">{event.actor==='network'?'TrustMesh':event.actor==='operator'?'Operator':agents.find(a=>a.id===event.actor)?.name||event.actor}</span><span className="event-summary">{event.summary}</span><ChevronRight size={13}/></button>}):<div className="empty-timeline"><span className="empty-line"/><p>{playhead===0?'Replay ready. Press play or next to inspect persisted events.':'The network is ready. Your first audit starts the story.'}</p><span className="empty-line"/></div>}</div>}</section>
      </div>
      {inspector&&<Inspector agent={agents.find(a=>a.id===selectedAgent)} event={selected} run={viewedRun} sources={sources} taskName={typeof runTask==='string'?runTask:task?.name||'Invoice reconciliation'} onClose={()=>setInspector(false)} onDiscovery={()=>lastDiscovery&&onEvent(lastDiscovery)} onEdit={edit} onAvailability={availability}/>}</div>}
      {tab==='directory'&&<section className="screen-card screen-wide" aria-label="Agent directory">{editedAgent?<AgentEditor key={editedAgent.id} agent={editedAgent} onSave={saveAgent} onCancel={()=>setEditedAgentId(null)}/>:<><div className="directory">{agents.map(agent=><div className="directory-row" key={agent.id}><Avatar id={agent.id}/><div><strong>{agent.name} {agent.verified&&<BadgeCheck size={13}/>}</strong><small>{agent.role} · {agent.owner}</small></div><span className="mono">{Object.values(agent.skills)[0]}<small> trust</small></span><label className="availability-toggle"><input type="checkbox" disabled={busy} checked={agent.available} onChange={e=>availability(agent.id,e.target.checked)}/>{agent.available?'Available':'Unavailable'}</label><Button variant="ghost" size="icon" aria-label={`Edit ${agent.name}`} onClick={()=>setEditedAgentId(agent.id)}><Pencil size={15}/></Button><Button variant="ghost" size="icon" aria-label={`Inspect ${agent.name}`} onClick={()=>{setTab('network');onAgent(agent.id)}}><ChevronRight size={16}/></Button></div>)}</div><div className="dialog-actions"><p className="small muted">Reputation carries across all runs. Test agents have seeded starting scores.</p><Button variant="outline" onClick={()=>execute(async()=>{await post('/agents/restore');await client.invalidateQueries({queryKey:['agents']})})}><RotateCcw size={13}/> Restore availability</Button></div></>}</section>}
      {tab==='history'&&<section className="screen-card screen-wide" aria-label="Run history"><div className="run-history">{runs.data?.length?runs.data.map(item=><button key={item.id} onClick={()=>{if(active&&item.id!==runId){notify('Run in progress','Stop the current run before opening another run.');return}setRunId(item.id);setTab('network')}}><History size={17}/><div><strong>{item.scenario?RUN_TYPES.find(type=>type.value===item.scenario)?.label||item.scenario:'Invoice audit'}</strong><small className="mono">{new Date(item.created_at).toLocaleString()} · #{item.id.slice(0,8)}</small></div><span className={`pill ${item.status==='completed'?'verified':''}`}>{item.status}</span><strong className="mono">{item.result?money(item.result.total_cents):'—'}</strong><ChevronRight size={16}/></button>):<p className="muted">Your first audit will appear here. Nothing has been simulated.</p>}</div></section>}
      {tab==='help'&&<section className="screen-card screen-wide" aria-label="TrustMesh help"><div className="help-content"><BookOpen size={24}/><p>Mira extracts invoice fields, then discovers an analyst. Eligible agents are ranked by the required skill score; a stable ID breaks ties.</p><p>The analyst discovers a verifier with independent registered ownership. Iris reads the original documents, and a separate server calculation checks her verdict.</p><p>Verified work earns +2. Confirmed incorrect work loses 15. Attributable impersonation loses 10 integrity points. Reviews do not create points.</p><p>Change Atlas’s availability in the directory to see the next choice change. Replay only reads persisted events. Stop revokes work permissions immediately and requests real worker cancellation.</p><p className="small muted">Self-hosted n8n has no subscription requirement. Local mode uses rules and tools; Live AI is optional and uses the tool-capable OpenRouter model selected in Settings. All accounts and invoices are fictional.</p></div></section>}
      {tab==='settings'&&(settings.data?<SettingsScreen settings={settings.data} taskId={task?.id||taskId} onTask={chooseTask} onOpenNetwork={()=>{if(!active)returnClean();else setTab('network')}} onSaveModel={saveModel}/>:<p role="status">{settings.isError?'Settings could not load. Check the backend and refresh.':'Loading settings…'}</p>)}
      <footer className="workspace-footer"><span><i className={`footer-dot ${workerReady?'mint':''}`}/>{workerReady?'n8n connected':'n8n unavailable'}<span className="footer-separator">·</span> PostgreSQL {health.data?.database||'connecting'}</span><span>Made for accountable collaboration <span className="footer-separator">/</span> TrustMesh 01</span></footer>
    </main>
    <Dialog onStop={active?()=>{void stop()}:undefined} stopping={run?.stop_requested} open={panel==='batch'} onOpenChange={v=>!v&&setPanel(null)} title="Source batch" description="Editable fictional invoices. Quantities are whole numbers; USD prices use at most two decimal places." wide><div className="batch-grid">{draft.map((doc,index)=><label key={doc.ref}><span><FileText size={14}/> Source {doc.ref}</span><textarea aria-label={`Source ${doc.ref} invoice text`} value={doc.text} onChange={e=>setDraft(rows=>rows.map((row,i)=>i===index?{...row,text:e.target.value}:row))} spellCheck={false}/></label>)}</div><div className="batch-options"><label><input type="checkbox" checked={checkpoint} onChange={e=>setCheckpoint(e.target.checked)}/> Hold at a real workflow checkpoint to demonstrate Stop</label></div><div className="dialog-actions"><Button variant="ghost" onClick={()=>task&&setDraft(structuredClone(task.documents))}>Restore task batch</Button><Button onClick={()=>{if(task)setCustomSources(previous=>({...previous,[task.id]:draft}));setPanel(null)}}>Save batch <Check size={15}/></Button></div></Dialog>
    <Notifications notices={notices} dismiss={dismiss}/>
    <div className="sr-only" role="status" aria-live="polite">{visibleEvents.at(-1)?.summary||'TrustMesh ready for an invoice audit'}</div>
  </div>
}
function LockIcon(){return <ShieldCheck size={12}/>}
