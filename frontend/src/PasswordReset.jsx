import { useState } from 'react'
import { validatePasswordStrength } from './authSession'
import { EyeIcon, EyeOffIcon, ShieldCheckIcon } from './components/Icons'
import { OtpBoxes } from './VerifyEmail'

export function ForgotPassword({ onNavigate }) {
  const [step, setStep] = useState('email') // 'email' | 'otp' | 'password' | 'done'
  const [email, setEmail] = useState('')
  const [digits, setDigits] = useState(['', '', '', '', '', ''])
  const [resetToken, setResetToken] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [showPw, setShowPw] = useState(false)
  const [emailConfigured, setEmailConfigured] = useState(true)
  const [info, setInfo] = useState(null)
  const [error, setError] = useState(null)
  const [submitting, setSubmitting] = useState(false)

  const go = (path) => (e) => {
    if (onNavigate) {
      e.preventDefault()
      onNavigate(path)
    }
  }

  const handleRequestReset = async (e) => {
    e.preventDefault()
    setError(null)
    setInfo(null)
    if (!email.trim() || !email.includes('@')) {
      setError('Enter a valid email address.')
      return
    }
    setSubmitting(true)
    try {
      const res = await fetch('/api/auth/forgot-password', {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: email.trim() }),
      })
      const data = await res.json().catch(() => ({}))
      if (!res.ok) {
        setError(data.error || 'Could not process password reset request.')
      } else {
        setEmailConfigured(Boolean(data.email_configured))
        setInfo(data.message)
        setStep('otp')
      }
    } catch {
      setError('Unable to reach the ProofForge authentication server.')
    } finally {
      setSubmitting(false)
    }
  }

  const handleVerifyOtp = async (e) => {
    e.preventDefault()
    setError(null)
    const code = digits.join('')
    if (code.length !== 6) {
      setError('Enter all 6 digits of your reset code.')
      return
    }
    setSubmitting(true)
    try {
      const res = await fetch('/api/auth/verify-reset-otp', {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: email.trim(), otp: code }),
      })
      const data = await res.json().catch(() => ({}))
      if (!res.ok) {
        setError(data.error || 'Invalid or expired reset code.')
      } else {
        setResetToken(data.reset_token)
        setStep('password')
      }
    } catch {
      setError('Unable to reach the ProofForge authentication server.')
    } finally {
      setSubmitting(false)
    }
  }

  const handleSetPassword = async (e) => {
    e.preventDefault()
    setError(null)
    const pwErr = validatePasswordStrength(newPassword)
    if (pwErr) {
      setError(pwErr)
      return
    }
    if (newPassword !== confirmPassword) {
      setError('Passwords do not match.')
      return
    }
    setSubmitting(true)
    try {
      const res = await fetch('/api/auth/reset-password', {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ token: resetToken, new_password: newPassword }),
      })
      const data = await res.json().catch(() => ({}))
      if (!res.ok) {
        setError(data.error || 'Could not reset password.')
      } else {
        setStep('done')
      }
    } catch {
      setError('Unable to reach the ProofForge authentication server.')
    } finally {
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
        <a className="btn ghost" href="/login" onClick={go('/login')}>
          ← Back to Sign In
        </a>
      </header>

      <main className="pf-auth-main">
        <section className="pf-auth-card" aria-label="Password recovery">
          <div className="pf-auth-header">
            <div className="pf-auth-logo">
              <ShieldCheckIcon size={22} />
            </div>
            <h1>
              {step === 'email'
                ? 'Reset your password'
                : step === 'otp'
                ? 'Enter reset code'
                : step === 'password'
                ? 'Choose a new password'
                : 'Password updated'}
            </h1>
            <p>
              {step === 'email'
                ? 'Enter your registered email address to receive a reset code or link.'
                : step === 'otp'
                ? `Enter the 6-digit code sent to ${email}.`
                : step === 'password'
                ? 'Enter your new password below.'
                : 'Your password has been updated and previous sessions were signed out.'}
            </p>
          </div>

          {step === 'email' && (
            <form className="pf-auth-form" onSubmit={handleRequestReset} noValidate>
              <div className="pf-field">
                <label htmlFor="fp-email">Email address</label>
                <input
                  id="fp-email"
                  type="email"
                  autoComplete="email"
                  className={'pf-input' + (error ? ' err' : '')}
                  placeholder="Enter your email"
                  value={email}
                  onChange={(e) => {
                    setEmail(e.target.value)
                    if (error) setError(null)
                  }}
                />
              </div>
              {error && <div className="pf-alert error">{error}</div>}
              <button className="btn" type="submit" disabled={submitting} style={{ width: '100%', padding: '11px 16px' }}>
                {submitting && <span className="pf-spinner" aria-hidden="true" />}
                {submitting ? 'Sending…' : 'Send Reset Instructions'}
              </button>
            </form>
          )}

          {step === 'otp' && (
            <form className="pf-auth-form" onSubmit={handleVerifyOtp} noValidate>
              {info && (
                <div className={'pf-alert ' + (emailConfigured ? 'success' : 'info')}>
                  <div>{info}</div>
                  {!emailConfigured && (
                    <div className="mut" style={{ marginTop: 6, fontSize: 12 }}>
                      Configure <code className="mono">SMTP_HOST</code>, <code className="mono">SMTP_PORT</code>,{' '}
                      <code className="mono">SMTP_USERNAME</code>, <code className="mono">SMTP_PASSWORD</code>, and{' '}
                      <code className="mono">EMAIL_FROM</code> in <code className="mono">.env</code> to send emails.
                    </div>
                  )}
                </div>
              )}
              <div className="pf-field">
                <label>6-digit reset code</label>
                <OtpBoxes digits={digits} onChange={setDigits} hasError={Boolean(error)} />
              </div>
              {error && <div className="pf-alert error">{error}</div>}
              <button className="btn" type="submit" disabled={submitting} style={{ width: '100%', padding: '11px 16px' }}>
                {submitting && <span className="pf-spinner" aria-hidden="true" />}
                {submitting ? 'Verifying…' : 'Verify Code'}
              </button>
            </form>
          )}

          {step === 'password' && (
            <form className="pf-auth-form" onSubmit={handleSetPassword} noValidate>
              <div className="pf-field">
                <label htmlFor="fp-new-pw">New password</label>
                <div className="pf-input-wrap">
                  <input
                    id="fp-new-pw"
                    type={showPw ? 'text' : 'password'}
                    autoComplete="new-password"
                    className="pf-input"
                    placeholder="Enter new password"
                    value={newPassword}
                    onChange={(e) => setNewPassword(e.target.value)}
                  />
                  <button
                    type="button"
                    className="pf-eye-btn"
                    onClick={() => setShowPw((v) => !v)}
                    aria-label={showPw ? 'Hide password' : 'Show password'}
                  >
                    {showPw ? <EyeOffIcon size={16} /> : <EyeIcon size={16} />}
                  </button>
                </div>
              </div>
              <div className="pf-field">
                <label htmlFor="fp-conf-pw">Confirm new password</label>
                <input
                  id="fp-conf-pw"
                  type={showPw ? 'text' : 'password'}
                  autoComplete="new-password"
                  className="pf-input"
                  placeholder="Confirm new password"
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                />
              </div>
              {error && <div className="pf-alert error">{error}</div>}
              <button className="btn" type="submit" disabled={submitting} style={{ width: '100%', padding: '11px 16px' }}>
                {submitting && <span className="pf-spinner" aria-hidden="true" />}
                {submitting ? 'Updating…' : 'Reset Password'}
              </button>
            </form>
          )}

          {step === 'done' && (
            <div className="pf-auth-form">
              <div className="pf-alert success">
                Password reset complete. You can now sign in with your new password.
              </div>
              <a className="btn" href="/login" onClick={go('/login')} style={{ width: '100%', padding: '11px 16px' }}>
                Continue to Sign In
              </a>
            </div>
          )}

          <div className="pf-auth-footer">
            <a className="pf-link" href="/reset-password" onClick={go('/reset-password')}>
              Have a reset link token? Enter token directly
            </a>
          </div>
        </section>
      </main>
    </div>
  )
}

export function ResetPassword({ onNavigate }) {
  const initialToken = new URLSearchParams(window.location.search).get('token') || ''
  const [token, setToken] = useState(initialToken)
  const [newPassword, setNewPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [showPw, setShowPw] = useState(false)
  const [error, setError] = useState(null)
  const [success, setSuccess] = useState(null)
  const [submitting, setSubmitting] = useState(false)

  const go = (path) => (e) => {
    if (onNavigate) {
      e.preventDefault()
      onNavigate(path)
    }
  }

  const handleSubmit = async (e) => {
    e.preventDefault()
    setError(null)
    setSuccess(null)
    if (!token.trim()) {
      setError('Reset token is required.')
      return
    }
    const pwErr = validatePasswordStrength(newPassword)
    if (pwErr) {
      setError(pwErr)
      return
    }
    if (newPassword !== confirmPassword) {
      setError('Passwords do not match.')
      return
    }

    setSubmitting(true)
    try {
      const res = await fetch('/api/auth/reset-password', {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ token: token.trim(), new_password: newPassword }),
      })
      const data = await res.json().catch(() => ({}))
      if (!res.ok) {
        setError(data.error || 'Could not reset password.')
      } else {
        setSuccess(data.message || 'Password updated. You can now sign in.')
        setToken('')
        setNewPassword('')
        setConfirmPassword('')
      }
    } catch {
      setError('Unable to reach the ProofForge authentication server.')
    } finally {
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
        <a className="btn ghost" href="/login" onClick={go('/login')}>
          ← Back to Sign In
        </a>
      </header>

      <main className="pf-auth-main">
        <section className="pf-auth-card" aria-label="Set new password">
          <div className="pf-auth-header">
            <div className="pf-auth-logo">
              <ShieldCheckIcon size={22} />
            </div>
            <h1>Set a new password</h1>
            <p>Enter your single-use reset token and choose a new password.</p>
          </div>

          <form className="pf-auth-form" onSubmit={handleSubmit} noValidate>
            <div className="pf-field">
              <label htmlFor="rp-token">Reset token</label>
              <input
                id="rp-token"
                type="text"
                className="pf-input mono"
                placeholder="Paste your reset token"
                value={token}
                onChange={(e) => setToken(e.target.value)}
              />
            </div>

            <div className="pf-field">
              <label htmlFor="rp-pw">New password</label>
              <div className="pf-input-wrap">
                <input
                  id="rp-pw"
                  type={showPw ? 'text' : 'password'}
                  autoComplete="new-password"
                  className="pf-input"
                  placeholder="••••••••"
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                />
                <button
                  type="button"
                  className="pf-eye-btn"
                  onClick={() => setShowPw((v) => !v)}
                  aria-label={showPw ? 'Hide password' : 'Show password'}
                >
                  {showPw ? <EyeOffIcon size={16} /> : <EyeIcon size={16} />}
                </button>
              </div>
            </div>

            <div className="pf-field">
              <label htmlFor="rp-conf">Confirm new password</label>
              <input
                id="rp-conf"
                type={showPw ? 'text' : 'password'}
                autoComplete="new-password"
                className="pf-input"
                placeholder="••••••••"
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
              />
            </div>

            {error && <div className="pf-alert error">{error}</div>}
            {success && (
              <div className="pf-alert success">
                {success}{' '}
                <a className="pf-link" href="/login" onClick={go('/login')}>
                  Sign in now
                </a>
              </div>
            )}

            <button className="btn" type="submit" disabled={submitting} style={{ width: '100%', padding: '11px 16px' }}>
              {submitting && <span className="pf-spinner" aria-hidden="true" />}
              {submitting ? 'Updating password…' : 'Reset Password'}
            </button>
          </form>
        </section>
      </main>
    </div>
  )
}
