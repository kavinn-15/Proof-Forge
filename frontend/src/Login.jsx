import { useState } from 'react'
import './landing.css'

export default function Login({ nextPath = '/overview', onLogin, onNavigate }) {
  const [mode, setMode] = useState('login') // 'login' | 'register'
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [fieldErrors, setFieldErrors] = useState({})
  const [generalError, setGeneralError] = useState(null)
  const [submitting, setSubmitting] = useState(false)

  const go = (path) => (e) => {
    if (onNavigate) {
      e.preventDefault()
      onNavigate(path)
    }
  }

  const validate = () => {
    const errs = {}
    if (!email.trim() || !email.includes('@')) {
      errs.email = 'Enter a valid email address.'
    }
    if (!password) {
      errs.password = 'Password is required.'
    } else if (mode === 'register' && password.length < 6) {
      errs.password = 'Password must be at least 6 characters.'
    }
    return errs
  }

  const handleSubmit = async (e) => {
    e.preventDefault()
    setGeneralError(null)
    const errs = validate()
    setFieldErrors(errs)
    if (Object.keys(errs).length > 0) return

    setSubmitting(true)
    const endpoint = mode === 'login' ? '/api/auth/login' : '/api/auth/register'
    const payload =
      mode === 'login'
        ? { email: email.trim(), password }
        : { name: name.trim(), email: email.trim(), password }

    try {
      const res = await fetch(endpoint, {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      })
      const data = await res.json().catch(() => ({}))
      if (!res.ok) {
        if (data.field) {
          setFieldErrors({ [data.field]: data.error || 'Invalid input.' })
        } else {
          setGeneralError(data.error || 'Authentication failed.')
        }
        setSubmitting(false)
        return
      }
      setSubmitting(false)
      if (onLogin) onLogin(data.user)
      if (onNavigate) onNavigate(nextPath || '/overview')
    } catch {
      setGeneralError('Unable to reach the ProofForge authentication server.')
      setSubmitting(false)
    }
  }

  const fillDemo = () => {
    setMode('login')
    setEmail('admin@proofforge.local')
    setPassword('proofforge')
    setFieldErrors({})
    setGeneralError(null)
  }

  return (
    <div className="lp">
      <header className="lp-nav">
        <a className="lp-brand" href="/" onClick={go('/')}>
          PROOF<span>FORGE</span>
        </a>
        <div className="lp-links">
          <a href="/" onClick={go('/')}>
            ← Back to Home
          </a>
        </div>
      </header>

      <section className="lp-sec" style={{ alignItems: 'center' }}>
        <div className="lp-form" style={{ width: '100%', maxWidth: 440, marginTop: 0 }}>
          <p className="lp-eyebrow">Authentication Required</p>
          <h2 className="lp-h2" style={{ fontSize: 30, marginBottom: 8 }}>
            {mode === 'login' ? 'Sign in to ProofForge' : 'Create your account'}
          </h2>
          <p className="mut" style={{ margin: '0 0 20px', fontSize: 14 }}>
            {mode === 'login'
              ? 'Sign in to run analyses, inspect tasks, and verify the evidence ledger.'
              : 'Register a local ProofForge account to access the dashboard.'}
          </p>

          <form onSubmit={handleSubmit} noValidate>
            {mode === 'register' && (
              <div className="lp-field" style={{ marginBottom: 12 }}>
                <label htmlFor="auth-name">Name</label>
                <input
                  id="auth-name"
                  type="text"
                  placeholder="Your name"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                />
              </div>
            )}

            <div className="lp-field" style={{ marginBottom: 12 }}>
              <label htmlFor="auth-email">Email *</label>
              <input
                id="auth-email"
                type="email"
                required
                className={fieldErrors.email ? 'err' : ''}
                placeholder="admin@proofforge.local"
                value={email}
                onChange={(e) => {
                  setEmail(e.target.value)
                  if (fieldErrors.email) setFieldErrors((p) => ({ ...p, email: null }))
                }}
              />
              {fieldErrors.email && <span className="lp-err">{fieldErrors.email}</span>}
            </div>

            <div className="lp-field" style={{ marginBottom: 16 }}>
              <label htmlFor="auth-password">Password *</label>
              <input
                id="auth-password"
                type="password"
                required
                className={fieldErrors.password ? 'err' : ''}
                placeholder="••••••••"
                value={password}
                onChange={(e) => {
                  setPassword(e.target.value)
                  if (fieldErrors.password) setFieldErrors((p) => ({ ...p, password: null }))
                }}
              />
              {fieldErrors.password && <span className="lp-err">{fieldErrors.password}</span>}
            </div>

            {generalError && (
              <div className="lp-status-box" style={{ marginBottom: 14 }}>
                <span className="lp-err">{generalError}</span>
              </div>
            )}

            <button className="lp-btn" type="submit" disabled={submitting} style={{ width: '100%', justifyContent: 'center' }}>
              {submitting
                ? mode === 'login'
                  ? 'Signing in…'
                  : 'Creating account…'
                : mode === 'login'
                ? 'Sign In'
                : 'Create Account'}
            </button>
          </form>

          <div
            style={{
              marginTop: 18,
              paddingTop: 14,
              borderTop: '1px solid var(--line)',
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
              flexWrap: 'wrap',
              gap: 10,
              fontSize: 13,
            }}
          >
            <button
              type="button"
              className="btn ghost"
              onClick={() => {
                setMode(mode === 'login' ? 'register' : 'login')
                setFieldErrors({})
                setGeneralError(null)
              }}
            >
              {mode === 'login' ? 'Create account' : 'Already have an account? Sign in'}
            </button>
            <button type="button" className="btn ghost" onClick={fillDemo}>
              Use demo credentials
            </button>
          </div>
          <p className="mut mono" style={{ margin: '10px 0 0', fontSize: 11.5 }}>
            Demo: admin@proofforge.local / proofforge
          </p>
        </div>
      </section>
    </div>
  )
}
