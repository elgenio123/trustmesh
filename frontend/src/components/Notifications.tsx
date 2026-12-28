import { useCallback, useEffect, useRef, useState } from 'react'
import { AlertCircle, CheckCircle2, Info, Pin, X } from 'lucide-react'

type Tone = 'info' | 'success' | 'error'
type Notice = {id: number; title: string; message?: string; tone: Tone}

export function useNotifications() {
  const nextId = useRef(0)
  const [notices, setNotices] = useState<Notice[]>([])
  const notify = useCallback((title: string, message?: string, tone: Tone = 'info') => {
    const id = ++nextId.current
    setNotices(current => [...current, {id, title, message, tone}])
  }, [])
  const dismiss = useCallback((id: number) => {
    setNotices(current => current.filter(notice => notice.id !== id))
  }, [])
  return {notices, notify, dismiss}
}

function Notification({notice, dismiss}: {notice: Notice; dismiss: (id: number) => void}) {
  const [pinned, setPinned] = useState(false)
  useEffect(() => {
    if (pinned) return
    const timer = window.setTimeout(() => dismiss(notice.id), 5000)
    return () => window.clearTimeout(timer)
  }, [pinned, notice.id, dismiss])
  const Icon = notice.tone === 'error' ? AlertCircle : notice.tone === 'success' ? CheckCircle2 : Info

  return <div className={`notification notification-${notice.tone}`}>
    <button type="button" className="notification-body" aria-pressed={pinned} onClick={() => setPinned(true)}
      title={pinned ? 'Notification kept' : 'Click to keep this notification'}>
      <Icon size={18} aria-hidden="true"/>
      <span><strong>{notice.title}</strong>{notice.message && <small>{notice.message}</small>}</span>
      {pinned && <Pin size={13} aria-label="Kept"/>}
    </button>
    <button type="button" className="notification-close" aria-label="Close notification" onClick={() => dismiss(notice.id)}><X size={16}/></button>
  </div>
}

export function Notifications({notices, dismiss}: {notices: Notice[]; dismiss: (id: number) => void}) {
  return <div className="notifications" role="region" aria-label="Notifications" aria-live="polite">
    {notices.map(notice => <Notification key={notice.id} notice={notice} dismiss={dismiss}/>)}
  </div>
}
