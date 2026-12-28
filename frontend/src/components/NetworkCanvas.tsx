import { memo, useEffect, useMemo, useRef, useState } from 'react'
import { animate, motion, useMotionValue, useReducedMotion, useTransform } from 'motion/react'
import { Background, BackgroundVariant, ControlButton, Controls, Handle, Position, ReactFlow, MarkerType, BaseEdge, EdgeLabelRenderer, getSmoothStepPath, getViewportForBounds } from '@xyflow/react'
import type { Node, NodeProps, Edge, EdgeProps, Viewport } from '@xyflow/react'
import { BadgeCheck, Check, Circle, Hexagon, Maximize2, Minimize2, ShieldCheck, Square, Triangle } from 'lucide-react'
import type { Activity, Agent, Run } from '../types'

type AgentData={agent:Agent;state:string;action:string;selected:boolean;score:number;delta:number|undefined}
type AgentFlowNode=Node<AgentData,'agent'>
const shapes:Record<string,typeof Hexagon>={mira:Hexagon,atlas:Square,iris:Triangle,reed:Circle}
const legacyLabActors: Record<string,string[]> = {'impersonation':['echo'], 'fake-reviews':['echo-a','echo','echo-b'], 'bad-work':['mal']}
export function Avatar({id,small=false}:{id:string;small?:boolean}) {
  const Shape=shapes[id]||Hexagon
  return <span className={`avatar avatar-${id} ${small?'avatar-sm':''}`}><Shape size={small?17:25} strokeWidth={1.65}/>{id==='iris'&&<Check className="avatar-check" size={10}/>}</span>
}
const AgentNode=memo(function AgentNode({data}:NodeProps<AgentFlowNode>){
  const {agent,state,action,score,delta}=data
  const reduced=useReducedMotion()
  const value=useMotionValue(score)
  const displayed=useTransform(value,n=>Math.round(n))
  useEffect(()=>{
    if(reduced){value.set(score);return}
    const animation=animate(value,score,{duration:.38})
    return()=>animation.stop()
  },[score,reduced,value])
  return <div className={`agent-node ${data.selected?'is-selected':''} state-${state} ${agent.id==='reed'?'alternate-node':''} ${agent.test_only?'lab-agent':''} ${agent.id==='reed'||agent.test_only?'is-compact':''}`}>
    <Handle type="target" position={Position.Left}/><Handle type="source" position={Position.Right}/>
    <div className="node-top"><Avatar id={agent.id}/><div><div className="node-name">{agent.name} {agent.verified&&<BadgeCheck size={14}/>}</div><span className="node-role">{agent.role}</span></div>{agent.test_only?<span className="lab-node-tag">LAB</span>:<span className="node-status-dot"/>}</div>
    <div className="node-action"><span className={`tiny-dot dot-${state}`}/>{action}</div>
    <div className="node-bottom"><span><ShieldCheck size={13}/> {Object.keys(agent.skills)[0]} trust</span><strong><motion.span>{displayed}</motion.span><small>/100</small>{delta!==undefined&&<em className={`score-delta ${delta<0?'coral-text':'mint-text'}`}>{delta>0?'+':''}{delta}</em>}</strong></div>
  </div>
})
const nodeTypes={agent:AgentNode}
function HandoffEdge(props:EdgeProps){
  const [path,x,y]=getSmoothStepPath(props)
  return <><BaseEdge id={props.id} path={path} markerEnd={props.markerEnd} style={props.style}/><EdgeLabelRenderer><div className={`handoff-label ${props.data?.rejected?'handoff-blocked':''}`} style={{transform:`translate(-50%, -50%) translate(${x}px,${y}px)`}}>{props.label}</div></EdgeLabelRenderer>{!props.data?.rejected&&<g className="handoff-packet"><rect x="-28" y="-9" width="56" height="18" rx="4" fill="#80AFFF"/><text textAnchor="middle" dominantBaseline="middle" fontSize="7" fill="#0B1930">handoff</text><animateMotion dur="0.6s" repeatCount="1" path={path} fill="freeze"/></g>}</>
}
const edgeTypes={handoff:HandoffEdge}
function agentState(agent:Agent,events:Activity[],run:Run|null){
  if(!agent.active||!agent.verified) return {state:'unavailable',action:agent.active?'Identity unverified':'Account inactive'}
  if(!agent.available) return {state:'unavailable',action:'Unavailable for discovery'}
  let state='idle',action=agent.id==='reed'?'Available as an alternate':'Ready for an assignment'
  for(const event of events){
    if(event.actor===agent.id){
      if(event.type==='task_assigned'){state='waiting';action='Assignment received'}
      if(event.type==='task_accepted'){state='processing';action='Working on assigned task'}
      if(event.type==='model_requested'){state='processing';action='Waiting for model response'}
      if(event.type==='model_tool_selected'){state='processing';action='Model selected a scoped tool'}
      if(event.type==='model_answered'){state='processing';action='Model response received'}
      if(event.type==='tool_completed'){
        state='processing'
        action=({reference:'Checked original sources',extract:'Normalized source documents',calculate:'Calculated exact totals',inputs:'Inspected assigned inputs','scenario-audit':'Inspected policy evidence'} as Record<string,string>)[String(event.data.tool)]??'Used assigned tool'
      }
      if(event.type==='scenario_ai_assessed'){state='verified';action='Reviewed recorded policy evidence'}
      if(event.type==='result_submitted'){state='waiting';action=event.data.kind==='report'?'Waiting for independent review':'Records extracted and validated'}
      if(event.type==='discovery'){state='discovering';action='Finding the right collaborator'}
      if(event.type==='run_blocked'){state='review';action='Blocked · no eligible partner'}
      if(event.type==='delegated'){state='waiting';action='Handed off to collaborator'}
      if(event.type==='verification'){state='verified';action=event.outcome==='rejected'?'Caught an incorrect report':'Independently verified sources'}
      if(event.type==='identity_rejected'){state='rejected';action='Identity claim rejected'}
      if(event.type==='review_rejected'){state='rejected';action='Fabricated review rejected'}
      if(event.type==='trust_changed'&&Number(event.data.delta)<0){state='rejected';action=agent.id==='mal'?'Duplicate counted · report blocked':'Integrity penalty applied'}
    }
    if(event.type==='run_completed'&&Array.isArray(event.data.participants)&&event.data.participants.includes(agent.id)){state='verified';action='Work independently verified'}
    if(event.type==='stop_requested'&&state!=='idle'&&state!=='rejected'){state='stopped';action='Work permission revoked'}
    if(event.type==='worker_failed'&&state==='processing'){state='rejected';action='Worker unavailable · retry needed'}
  }
  if(run?.status==='review'&&state==='waiting'){state='review';action='Conflicting details need review'}
  return {state,action}
}

export function NetworkCanvas({agents,events,run,selected,onAgent,onEvent,fullscreen,onToggleFullscreen,replaying}:{agents:Agent[];events:Activity[];run:Run|null;selected:string|null;onAgent:(id:string)=>void;onEvent:(event:Activity)=>void;fullscreen:boolean;onToggleFullscreen:()=>void;replaying:boolean}){
  const container=useRef<HTMLDivElement>(null)
  const [viewport,setViewport]=useState<Viewport>({x:0,y:0,zoom:1})
  const [narrow,setNarrow]=useState(()=>window.matchMedia('(max-width:600px)').matches)
  useEffect(()=>{
    const media=window.matchMedia('(max-width:600px)')
    const changed=()=>setNarrow(media.matches)
    media.addEventListener('change',changed)
    return()=>media.removeEventListener('change',changed)
  },[])
  const {nodes,edges}=useMemo(()=>{
    const registered = run?.events.find(event=>event.type==='run_started')?.data.lab_actors
    const labActors = new Set(Array.isArray(registered)?registered:legacyLabActors[run?.scenario??'']??[])
    const visible = agents.filter(agent=>!agent.test_only||labActors.has(agent.id))
    const pos:Record<string,{x:number;y:number}>={
      mira:{x:35,y:100}, atlas:{x:365,y:100}, iris:{x:695,y:100},
      reed:{x:run?.scenario?35:365,y:275}, mal:{x:365,y:275},
      echo:{x:run?.scenario==='fake-reviews'?710:365,y:275},
      'echo-a':{x:265,y:275}, 'echo-b':{x:490,y:275},
    }
    const flowNodes:AgentFlowNode[]=visible.map(agent=>{
      const ledger=events.filter(e=>e.actor===agent.id&&e.type==='trust_changed').at(-1)
      const initialChange=run?.events.find(e=>e.actor===agent.id&&e.type==='trust_changed')
      const currentScore=Object.values(agent.skills)[0]
      const score=replaying?(ledger?Number(ledger.data.after):initialChange?Number(initialChange.data.before):currentScore):currentScore
      return {id:agent.id,type:'agent',position:pos[agent.id],initialWidth:agent.test_only||agent.id==='reed'?210:224,initialHeight:agent.test_only||agent.id==='reed'?108:143,data:{agent,...agentState(agent,events,run),delta:ledger&&Number(ledger.data.after)===score?Number(ledger.data.delta):undefined,score:Math.max(0,Math.min(100,score)),selected:agent.id===selected},draggable:false,ariaLabel:`${agent.name}, ${agent.role}. ${agentState(agent,events,run).action}. Select to inspect identity and permissions.`}
    })
    const handoffs=events.filter(e=>e.type==='delegated')
    const flowEdges:Edge[]=handoffs.map((event,index)=>{
      const failed=events.some(e=>e.type==='verification'&&e.outcome==='rejected'&&(e.data.report_actor===event.data.target||e.data.report_actor===event.data.source))
      const complete=events.some(e=>e.type==='run_completed')
      return {id:event.id,source:String(event.data.source),target:String(event.data.target),type:'handoff',label:event.data.label==='Verification requested'?'Verify report':String(event.data.label),animated:!complete&&!run?.stop_requested&&!failed,className:`handoff-edge ${failed?'edge-rejected':''} ${index===handoffs.length-1?'edge-latest':''}`,style:{stroke:failed?'#FF8085':complete?'#65E6C1':'#80AFFF',strokeWidth:1.7},labelStyle:{fill:'#C3D1E2',fontSize:11},labelBgStyle:{fill:'#111B2B'},labelBgPadding:[9,6] as [number,number],labelBgBorderRadius:5,markerEnd:{type:MarkerType.ArrowClosed,color:failed?'#FF8085':'#65E6C1'}}
    })
    const nodeIds=new Set(flowNodes.map(node=>node.id))
    for(const event of events){
      const identity=event.type==='identity_rejected'
      if(!identity&&event.type!=='review_rejected')continue
      const target=String(identity?event.data.claimed_identity:event.data.target)
      if(!nodeIds.has(event.actor)||!nodeIds.has(target))continue
      flowEdges.push({id:event.id,source:event.actor,target,type:'handoff',className:'lab-rejected-edge',
        label:identity?'Identity claim blocked':'Rating blocked',data:{rejected:true},
        style:{stroke:'#FF8085',strokeWidth:2,strokeDasharray:'5 4'},
        markerEnd:{type:MarkerType.ArrowClosed,color:'#FF8085'}})
    }
    if(!handoffs.length){
      for(const [source,target] of [['mira','atlas'],['atlas','iris']]) flowEdges.push({id:`idle-${source}`,source,target,type:'smoothstep',style:{stroke:'#33445B',strokeWidth:1.3,strokeDasharray:'5 7'}})
    }
    if(visible.some(a=>a.id==='reed')&&!run?.scenario)flowEdges.push({id:'alternate',source:'mira',target:'reed',type:'smoothstep',label:'Discovery lane',style:{stroke:'#33445B',strokeDasharray:'3 6'},labelStyle:{fill:'#A8BAD0',fontSize:10},labelBgStyle:{fill:'#090F1A'}})
    return {nodes:flowNodes,edges:flowEdges}
  },[agents,events,run,selected,replaying])
  const minX=Math.min(...nodes.map(node=>node.position.x))
  const minY=Math.min(...nodes.map(node=>node.position.y))
  const maxX=Math.max(...nodes.map(node=>node.position.x+(node.initialWidth??224)))
  const maxY=Math.max(...nodes.map(node=>node.position.y+(node.initialHeight??143)))
  useEffect(()=>{
    const element=container.current
    if(!element||!Number.isFinite(minX))return
    const bounds={x:minX,y:minY,width:maxX-minX,height:maxY-minY}
    const fit=()=>{
      const {clientWidth:width,clientHeight:height}=element
      if(width&&height)setViewport(getViewportForBounds(bounds,width,height,.2,1,.14))
    }
    const observer=new ResizeObserver(fit)
    observer.observe(element)
    fit()
    return()=>observer.disconnect()
  },[minX,minY,maxX,maxY,narrow,fullscreen])
  const fullscreenLabel=fullscreen?'Exit network fullscreen':'Fullscreen live network'
  const FullscreenIcon=fullscreen?Minimize2:Maximize2
  if(narrow&&!fullscreen)return <div className="compact-network" aria-label="Agent activity list">{nodes.map(node=><button className={`compact-agent state-${node.data.state}`} key={node.id} onClick={()=>onAgent(node.id)}><Avatar id={node.id} small/><span className="compact-agent-copy"><strong>{node.data.agent.name}<small>{node.data.agent.role}</small></strong><span>{node.data.action}</span></span><span className="compact-agent-score mono">{node.data.score}<small>trust</small></span></button>)}<button type="button" className="compact-fullscreen btn btn-outline" onClick={onToggleFullscreen}><FullscreenIcon size={16}/>{fullscreenLabel}</button></div>
  return <div ref={container} className="flow-container"><ReactFlow nodes={nodes} edges={edges} nodeTypes={nodeTypes} edgeTypes={edgeTypes} viewport={viewport} onViewportChange={setViewport} minZoom={.2} maxZoom={1.4} nodesConnectable={false} nodesDraggable={false} onNodeClick={(_,node)=>onAgent(node.id)} onEdgeClick={(_,edge)=>{const event=events.find(e=>e.id===edge.id);if(event)onEvent(event)}} proOptions={{hideAttribution:false}} colorMode="dark" aria-label="Agent collaboration network"><Background variant={BackgroundVariant.Dots} gap={24} size={1} color="#2A384B" bgColor="#0D1623"/><Controls showInteractive={false} showFitView={false}><ControlButton onClick={onToggleFullscreen} aria-label={fullscreenLabel} title={fullscreenLabel}><FullscreenIcon size={16}/></ControlButton></Controls></ReactFlow></div>
}
