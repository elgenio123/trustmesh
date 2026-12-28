import { useEffect, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { LogIn } from 'lucide-react'
import App from '../App'
import { api, post } from '../api'
import { Button } from './ui/button'

export function AuthGate() {
  const client = useQueryClient()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const session = useQuery({ queryKey: ['auth-session'], queryFn: () => api<{authenticated: boolean}>('/auth/session'), refetchInterval: 30_000 })

  useEffect(() => {
    const expired = () => {
      client.setQueryData(['auth-session'], {authenticated: false})
      client.removeQueries({predicate: query => query.queryKey[0] !== 'auth-session'})
    }
    window.addEventListener('trustmesh-signed-out', expired)
    return () => window.removeEventListener('trustmesh-signed-out', expired)
  }, [client])

  const signOut = async () => {
    await post('/auth/logout')
    client.setQueryData(['auth-session'], {authenticated: false})
    client.removeQueries({predicate: query => query.queryKey[0] !== 'auth-session'})
  }

  if (session.isPending) return <main className="login-shell"><p role="status">Connecting to TrustMesh…</p></main>
  if (session.data?.authenticated) return <App onSignOut={signOut}/>

  return <main className="login-shell">
    <section className="login-card" aria-labelledby="login-heading">
      <div className="login-brand"><img src="/mark.svg" alt="" width="34" height="34"/> TrustMesh</div>
      <h1 id="login-heading">Sign in</h1>
      <p>Access the live agent network.</p>
      <form onSubmit={async event => {
        event.preventDefault()
        setBusy(true)
        setError('')
        try {
          await post('/auth/login', {email, password})
          setPassword('')
          client.setQueryData(['auth-session'], {authenticated: true})
        } catch (failure) {
          setError(failure instanceof Error ? failure.message : 'Sign in failed.')
        } finally {
          setBusy(false)
        }
      }}>
        <label>Email<input type="email" name="email" value={email} onChange={event => setEmail(event.target.value)} autoComplete="username" required/></label>
        <label>Password<input type="password" name="password" value={password} onChange={event => setPassword(event.target.value)} autoComplete="current-password" required/></label>
        {(error || session.isError) && <p className="coral-text" role="alert">{error || 'TrustMesh could not be reached.'}</p>}
        <Button type="submit" disabled={busy}><LogIn size={16}/>{busy ? 'Signing in…' : 'Sign in'}</Button>
      </form>
    </section>
  </main>
}
