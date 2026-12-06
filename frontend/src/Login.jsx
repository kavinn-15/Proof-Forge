import { useEffect, useState } from 'react'
import { setCsrfToken, validatePasswordStrength } from './authSession'
import { EyeIcon, EyeOffIcon, ShieldCheckIcon } from './components/Icons'

function GoogleLogo() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true">
      <path fill="#4285F4" d="M23.745 12.27c0-.7-.06-1.4-.19-2.07H12v4.51h6.6c-.29 1.52-1.14 2.82-2.4 3.68v3.05h3.88c2.27-2.09 3.665-5.17 3.665-9.17z" />
      <path fill="#34A853" d="M12 24c3.24 0 5.95-1.08 7.93-2.91l-3.88-3.05c-1.08.72-2.45 1.16-4.05 1.16-3.12 0-5.77-2.11-6.72-4.96H1.29v3.14C3.26 21.3 7.31 24 12 24z" />
      <path fill="#FBBC05" d="M5.28 14.24c-.24-.72-.38-1.49-.38-2.24s.14-1.52.38-2.24V6.62H1.29C.47 8.24 0 10.06 0 12s.47 3.76 1.29 5.38l3.99-3.14z" />
      <path fill="#EA4335" d="M12 4.75c1.77 0 3.35.61 4.6 1.8l3.42-3.42C17.95 1.19 15.24 0 12 0 7.31 0 3.26 2.7 1.29 6.62l3.99 3.14c.95-2.85 3.6-4.96 6.72-4.96z" />
    </svg>
  )
}

function MicrosoftLogo() {
  return (
    <svg width="18" height="18" viewBox="0 0 21 21" aria-hidden="true">
      <rect x="1" y="1" width="9" height="9" fill="#F25022" />
      <rect x="11" y="1" width="9" height="9" fill="#7FBA00" />
      <rect x="1" y="11" width="9" height="9" fill="#00A4EF" />
      <rect x="11" y="11" width="9" height="9" fill="#FFB900" />
    </svg>
  )
}

function AppleLogo() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
      <path d="M17.05 20.28c-.98.95-2.05.8-3.08.35-1.09-.46-2.09-.48-3.24 0-1.44.62-2.2.44-3.06-.35C2.79 15.25 3.51 7.59 9.05 7.31c1.35.07 2.29.74 3.08.8 1.18-.24 2.31-.93 3.57-.84 1.51.12 2.65.72 3.4 1.8-3.12 1.87-2.38 5.98.48 7.13-.57 1.5-1.31 2.99-2.54 4.09l.01-.01zM12.03 7.25c-.15-2.23 1.66-4.07 3.74-4.25.29 2.58-2.34 4.5-3.74 4.25z" />
    </svg>
  )
}

function PasswordInput({ id, label, value, onChange, error, placeholder = '••••••••', autoComplete }) {
  const [visible, setVisible] = useState(false)
  return (
    <div className="pf-field">
      <label htmlFor={id}>{label}</label>
      <div className="pf-input-wrap">
        <input
          id={id}
          type={visible ? 'text' : 'password'}
          className={'pf-input' + (error ? ' err' : '')}
          placeholder={placeholder}
          autoComplete={autoComplete}
          value={value}
          onChange={onChange}
        />
        <button
          type="button"
          className="pf-eye-btn"
          onClick={() => setVisible((v) => !v)}
          aria-label={visible ? 'Hide password' : 'Show password'}
          title={visible ? 'Hide password' : 'Show password'}
        >
          {visible ? <EyeOffIcon size={16} /> : <EyeIcon size={16} />}
        </button>
      </div>
      {error && <span className="pf-err">{error}</span>}
    </div>
  )
}

export default function Login({
  initialMode = 'login',
  nextPath = '/overview',
  onLogin,
  onNeedsVerification,
  onNavigate,
}) {
  const [mode, setMode] = useState(initialMode)
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [rememberMe, setRememberMe] = useState(false)
  const [fieldErrors, setFieldErrors] = useState({})
  const [generalError, setGeneralError] = useState(() => {
    const err = new URLSearchParams(window.location.search).get('oauth_error')
    return err || null
  })
  const [needsVerifyEmail, setNeedsVerifyEmail] = useState(null)
  const [infoMsg, setInfoMsg] = useState(null)
  const [successMsg, setSuccessMsg] = useState(null)
  const [submitting, setSubmitting] = useState(false)
  const [oauthProviders, setOauthProviders] = useState({ google: true, microsoft: true, apple: true })

  useEffect(() => {
    setMode(initialMode)
    setFieldErrors({})
    setInfoMsg(null)
    setSuccessMsg(null)
    setNeedsVerifyEmail(null)
  }, [initialMode])

  useEffect(() => {
    fetch('/api/auth/oauth/providers', { credentials: 'include' })
      .then((r) => (r.ok ? r.json() : null))
      .then((res) => {
        if (res?.providers) setOauthProviders(res.providers)
      })
      .catch(() => {})
  }, [])

  const go = (path) => (e) => {
    if (onNavigate) {
      e.preventDefault()
      onNavigate(path)
    }
  }

  const switchMode = (nextMode) => {
    setMode(nextMode)
    setFieldErrors({})
    setGeneralError(null)
    setInfoMsg(null)
    setSuccessMsg(null)
    setNeedsVerifyEmail(null)
    if (onNavigate) {
      onNavigate(nextMode === 'register' ? '/register' : '/login')
    }
  }

  const startOAuth = (provider) => {
    const next = encodeURIComponent(nextPath || '/overview')
    window.location.assign(`/api/auth/oauth/${provider}/start?next=${next}`)
  }

  const handleComingSoon = (providerName) => {
    setGeneralError(null)
    setSuccessMsg(null)
    setInfoMsg(`Sign in with ${providerName} is coming soon!`)
  }

  const validate = () => {
    const errs = {}
    if (mode === 'register' && !name.trim()) {
      errs.name = 'Full name is required.'
    }
    if (!email.trim() || !email.includes('@')) {
      errs.email = 'Enter a valid email address.'
    }
    if (!password) {
      errs.password = 'Password is required.'
    } else if (mode === 'register') {
      const pwErr = validatePasswordStrength(password)
      if (pwErr) errs.password = pwErr
    }
    if (mode === 'register' && password !== confirmPassword) {
      errs.confirmPassword = 'Passwords do not match.'
    }
    return errs
  }

  const handleSubmit = async (e) => {
    e.preventDefault()
    setGeneralError(null)
    setInfoMsg(null)
    setSuccessMsg(null)
    setNeedsVerifyEmail(null)
    const errs = validate()
    setFieldErrors(errs)
    if (Object.keys(errs).length > 0) return

    setSubmitting(true)
    const endpoint = mode === 'login' ? '/api/auth/login' : '/api/auth/register'
    const payload =
      mode === 'login'
        ? { email: email.trim(), password, remember_me: rememberMe }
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
        if (data.requires_verification && data.email) {
          setNeedsVerifyEmail(data.email)
        }
        if (data.field) {
          setFieldErrors({ [data.field]: data.error || 'Invalid input.' })
        } else {
          setGeneralError(data.error || 'Authentication failed.')
        }
        setSubmitting(false)
        return
      }

      setSubmitting(false)
      if (data.requires_verification) {
        if (onNeedsVerification) {
          onNeedsVerification(data.email || email.trim(), Boolean(data.email_configured))
        }
        if (onNavigate) onNavigate('/verify-email')
        return
      }

      setSuccessMsg('Signed in successfully.')
      if (data.csrf_token) setCsrfToken(data.csrf_token)
      if (onLogin) onLogin(data.user)
      if (onNavigate) onNavigate(nextPath || '/overview')
    } catch {
      setGeneralError('Unable to reach the ProofForge authentication server.')
      setSubmitting(false)
    }
  }

  return (
    <div className="pf-auth-page">
      <header className="pf-auth-topbar">
        <a className="pf-brand" href="/" onClick={go('/')}>
          <span className="pf-brand-mark">
            <ShieldCheckIcon size={16} />
          </span>
          <span className="pf-brand-text">
            PROOF<span>FORGE</span>
          </span>
        </a>
        <a className="btn ghost" href="/" onClick={go('/')}>
          ← Back to Home
        </a>
      </header>

      <main className="pf-auth-main">
        <section className="pf-auth-card" aria-label={mode === 'login' ? 'Sign in' : 'Create account'}>
          <div className="pf-auth-header">
            <div className="pf-auth-logo">
              <ShieldCheckIcon size={22} />
            </div>
            <h1>{mode === 'login' ? 'Welcome back' : 'Create your ProofForge account'}</h1>
            <p>
              {mode === 'login'
                ? 'Sign in to ProofForge to run analyses and inspect the evidence ledger.'
                : 'Register with your email and verify via a 6-digit OTP code.'}
            </p>
          </div>

          {mode === 'login' && (
            <>
              <div className="pf-oauth-list">
                <button type="button" className="pf-oauth-btn" onClick={() => startOAuth('google')}>
                  <GoogleLogo />
                  <span>Continue with Google</span>
                  {!oauthProviders.google && <span className="pf-oauth-badge">Setup needed</span>}
                </button>
                <button type="button" className="pf-oauth-btn" onClick={() => handleComingSoon('Microsoft')}>
                  <MicrosoftLogo />
                  <span>Continue with Microsoft</span>
                </button>
                <button type="button" className="pf-oauth-btn" onClick={() => handleComingSoon('Apple')}>
                  <AppleLogo />
                  <span>Continue with Apple</span>
                </button>
              </div>
              {infoMsg && (
                <div className="pf-alert info" role="status" style={{ marginTop: 12 }}>
                  {infoMsg}
                </div>
              )}
              <div className="pf-or-divider">OR</div>
            </>
          )}

          <form className="pf-auth-form" onSubmit={handleSubmit} noValidate>
            {mode === 'register' && (
              <div className="pf-field">
                <label htmlFor="auth-name">Full name</label>
                <input
                  id="auth-name"
                  type="text"
                  autoComplete="name"
                  className={'pf-input' + (fieldErrors.name ? ' err' : '')}
                  placeholder="Ada Lovelace"
                  value={name}
                  onChange={(e) => {
                    setName(e.target.value)
                    if (fieldErrors.name) setFieldErrors((p) => ({ ...p, name: null }))
                  }}
                />
                {fieldErrors.name && <span className="pf-err">{fieldErrors.name}</span>}
              </div>
            )}

            <div className="pf-field">
              <label htmlFor="auth-email">Email address</label>
              <input
                id="auth-email"
                type="email"
                autoComplete="email"
                className={'pf-input' + (fieldErrors.email ? ' err' : '')}
                placeholder="Enter your email"
                value={email}
                onChange={(e) => {
                  setEmail(e.target.value)
                  if (fieldErrors.email) setFieldErrors((p) => ({ ...p, email: null }))
                }}
              />
              {fieldErrors.email && <span className="pf-err">{fieldErrors.email}</span>}
            </div>

            <PasswordInput
              id="auth-password"
              label="Password"
              placeholder="Enter your password"
              autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
              value={password}
              error={fieldErrors.password}
              onChange={(e) => {
                setPassword(e.target.value)
                if (fieldErrors.password) setFieldErrors((p) => ({ ...p, password: null }))
              }}
            />

            {mode === 'register' && (
              <PasswordInput
                id="auth-confirm-password"
                label="Confirm password"
                placeholder="Confirm your password"
                autoComplete="new-password"
                value={confirmPassword}
                error={fieldErrors.confirmPassword}
                onChange={(e) => {
                  setConfirmPassword(e.target.value)
                  if (fieldErrors.confirmPassword) {
                    setFieldErrors((p) => ({ ...p, confirmPassword: null }))
                  }
                }}
              />
            )}

            {mode === 'login' && (
              <div className="pf-auth-row">
                <label className="check">
                  <input
                    type="checkbox"
                    checked={rememberMe}
                    onChange={(e) => setRememberMe(e.target.checked)}
                  />
                  Remember me
                </label>
                <a className="pf-link" href="/forgot-password" onClick={go('/forgot-password')}>
                  Forgot password?
                </a>
              </div>
            )}

            {generalError && (
              <div className="pf-alert error">
                <div>{generalError}</div>
                {needsVerifyEmail && (
                  <div style={{ marginTop: 8 }}>
                    <button
                      type="button"
                      className="pf-link"
                      onClick={() => {
                        if (onNeedsVerification) onNeedsVerification(needsVerifyEmail, true)
                        if (onNavigate) onNavigate('/verify-email')
                      }}
                    >
                      Verify {needsVerifyEmail} with OTP →
                    </button>
                  </div>
                )}
              </div>
            )}
            {successMsg && <div className="pf-alert success">{successMsg}</div>}

            <button className="btn" type="submit" disabled={submitting} style={{ width: '100%', padding: '11px 16px' }}>
              {submitting && <span className="pf-spinner" aria-hidden="true" />}
              {submitting
                ? mode === 'login'
                  ? 'Signing in…'
                  : 'Creating account…'
                : mode === 'login'
                ? 'Sign in'
                : 'Create account'}
            </button>
          </form>

          <div className="pf-auth-footer">
            {mode === 'login' ? (
              <div>
                Don&apos;t have an account?{' '}
                <button type="button" className="pf-link" onClick={() => switchMode('register')}>
                  Sign up
                </button>
              </div>
            ) : (
              <div>
                Already have an account?{' '}
                <button type="button" className="pf-link" onClick={() => switchMode('login')}>
                  Sign in
                </button>
              </div>
            )}
          </div>
        </section>
      </main>
    </div>
  )
}
