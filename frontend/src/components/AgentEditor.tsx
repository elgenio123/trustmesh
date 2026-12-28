import { useState } from 'react'
import { Button } from './ui/button'
import type { Agent } from '../types'

export type AgentChanges = Partial<Pick<Agent, 'name' | 'role' | 'owner' | 'rationale' | 'available' | 'active' | 'verified' | 'allowed'>> & {
  scores?: Record<string, number>
}

export function AgentEditor({agent, onSave, onCancel}: {
  agent: Agent
  onSave: (changes: AgentChanges) => Promise<void>
  onCancel: () => void
}) {
  const [draft, setDraft] = useState({name:agent.name, role:agent.role, owner:agent.owner, rationale:agent.rationale,
    available:agent.available, active:agent.active, verified:agent.verified})
  const [permissions, setPermissions] = useState(new Set(agent.allowed))
  const [scores, setScores] = useState(Object.fromEntries(Object.entries(agent.skills).map(([skill, score]) => [skill, String(score)])))
  const [saving, setSaving] = useState(false)

  return <form className="agent-editor" aria-label={`Edit ${agent.name}`} onSubmit={async event => {
    event.preventDefault()
    const changes: AgentChanges = {}
    for (const key of ['name', 'role', 'owner', 'rationale'] as const) {
      const value = draft[key].trim()
      if (value !== agent[key]) changes[key] = value
    }
    for (const key of ['available', 'active', 'verified'] as const) {
      if (draft[key] !== agent[key]) changes[key] = draft[key]
    }
    if (permissions.size !== agent.allowed.length || !agent.allowed.every(permission => permissions.has(permission))) {
      changes.allowed = [...permissions]
    }
    const scoreEdits = Object.entries(scores).filter(([skill, score]) => Number(score) !== agent.skills[skill])
    if (scoreEdits.length) changes.scores = Object.fromEntries(scoreEdits.map(([skill, score]) => [skill, Number(score)]))
    setSaving(true)
    try { await onSave(changes) } finally { setSaving(false) }
  }}>
    <h2>Edit {agent.name}</h2>
    <p>Identity <code>{agent.id}</code> · workflow <code>{agent.workflow}</code></p>
    <div className="agent-edit-fields">
      {(['name', 'role', 'owner'] as const).map(field => <label key={field}>
        {{name:'Display name', role:'Display role', owner:'Registered owner'}[field]}
        <input required value={draft[field]} maxLength={field === 'owner' ? 100 : 80}
          onChange={event => setDraft(previous => ({...previous, [field]:event.target.value}))}/>
      </label>)}
      <label className="agent-edit-notes">Description<textarea value={draft.rationale} maxLength={600}
        onChange={event => setDraft(previous => ({...previous, rationale:event.target.value}))}/></label>
    </div>
    <fieldset><legend>Account status</legend><div className="agent-checks">
      {(['available','active','verified'] as const).map(field => <label key={field}>
        <input type="checkbox" checked={draft[field]} onChange={event => setDraft(previous => ({...previous, [field]:event.target.checked}))}/>
        {{available:'Available',active:'Active',verified:'Verified'}[field]}
      </label>)}
    </div></fieldset>
    <fieldset><legend>Allowed tools</legend><div className="agent-checks">
      {agent.supported_permissions.map(permission => <label key={permission}>
        <input type="checkbox" checked={permissions.has(permission)} onChange={event => {
          const checked=event.target.checked
          setPermissions(previous => {
            const next=new Set(previous)
            if (checked) next.add(permission)
            else next.delete(permission)
            return next
          })
        }}/>{permission}
      </label>)}
    </div></fieldset>
    <fieldset><legend>Skill reputation</legend><div className="agent-edit-fields">
      {Object.entries(scores).map(([skill, score]) => <label key={skill}>
        {skill} score<input type="number" min="0" max="100" step="1" required value={score}
          onChange={event => setScores(previous => ({...previous, [skill]:event.target.value}))}/>
      </label>)}
    </div><p>Changes appear in the reputation ledger.</p></fieldset>
    <div className="settings-actions"><Button type="button" variant="ghost" onClick={onCancel} disabled={saving}>Cancel</Button><Button type="submit" disabled={saving}>{saving?'Saving…':'Save agent'}</Button></div>
  </form>
}
