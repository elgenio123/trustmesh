import { useState } from 'react'
import { Check, ExternalLink } from 'lucide-react'
import { Button } from './ui/button'
import type { WorkspaceSettings } from '../types'

type Props = {
  settings: WorkspaceSettings
  taskId: string
  onTask: (id: string) => void
  onOpenNetwork: () => void
  onSaveModel: (model: string) => Promise<void>
}

export function SettingsScreen({ settings, taskId, onTask, onOpenNetwork, onSaveModel }: Props) {
  const [model, setModel] = useState(settings.model)
  const [saving, setSaving] = useState(false)
  const portal = new URL('/', window.location.href)
  portal.port = String(settings.n8n_port)

  return <div className="settings-grid">
    <section className="screen-card" aria-labelledby="tasks-heading">
      <h2 id="tasks-heading">Demo task</h2>
      <p>Choose the source batch for your next run.</p>
      <fieldset className="task-options" aria-label="Demo task">
        {settings.tasks.map(task => <label key={task.id} className={`task-option ${taskId === task.id ? 'task-selected' : ''}`}>
          <input type="radio" name="task" value={task.id} checked={taskId === task.id} onChange={() => onTask(task.id)} />
          <span><strong>{task.name}</strong><small>{task.description}</small></span>
        </label>)}
      </fieldset>
      <Button variant="outline" onClick={onOpenNetwork}>Open live network</Button>
    </section>
    <section className="screen-card" aria-labelledby="model-heading">
      <h2 id="model-heading">Live AI model</h2>
      <p>Use any OpenRouter chat model that supports tool calling. Paid models use your OpenRouter credits.</p>
      <form className="model-form" onSubmit={async event => {
        event.preventDefault()
        setSaving(true)
        try {
          await onSaveModel(model.trim())
        } finally {
          setSaving(false)
        }
      }}>
        <label htmlFor="model-id">OpenRouter model ID</label>
        <input id="model-id" value={model} onChange={event => setModel(event.target.value)} placeholder="author/model" autoCapitalize="none" spellCheck={false} maxLength={160} />
        <div className="settings-actions"><Button type="submit" disabled={saving || model.trim() === settings.model}><Check size={16}/>{saving ? 'Saving…' : 'Save model'}</Button><a href="https://openrouter.ai/models" target="_blank" rel="noopener noreferrer">Browse models <ExternalLink size={14}/></a></div>
      </form>
    </section>
    <section className="screen-card workflow-card" aria-labelledby="workflows-heading">
      <div><h2 id="workflows-heading">n8n workflows</h2><p>View workflows and inspect executions in the n8n editor.</p></div>
      <a className="btn btn-outline" href={settings.n8n_portal_url??portal.href} target="_blank" rel="noopener noreferrer">Open n8n portal <ExternalLink size={16}/></a>
    </section>
  </div>
}
