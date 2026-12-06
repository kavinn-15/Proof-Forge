import { useEffect, useRef, useState } from 'react'
import { setCsrfToken } from './authSession'
import { ShieldCheckIcon } from './components/Icons'

const OTP_EXPIRE_SECONDS = 300
const RESEND_COOLDOWN_SECONDS = 45

export function OtpBoxes({ digits, onChange, hasError }) {
  const refs = useRef([])

  const handleChange = (idx, raw) => {
    const cleaned = raw.replace(/\D/g, '')
    if (!cleaned) {
      const next = [...digits]
      next[idx] = ''
      onChange(next)
      return
    }
    if (cleaned.length > 1) {
      const next = [...digits]
      for (let i = 0; i < 6; i++) {
        next[i] = cleaned[i] || next[i]
      }
      onChange(next)
      const focusIdx = Math.min(cleaned.length, 5)
      refs.current[focusIdx]?.focus()
      return
    }
    const next = [...digits]
    next[idx] = cleaned
    onChange(next)
    if (idx < 5) refs.current[idx + 1]?.focus()
  }

  const handleKeyDown = (idx, e) => {
    if (e.key === 'Backspace' && !digits[idx] && idx > 0) {
      refs.current[idx - 1]?.focus()
    }
    if (e.key === 'ArrowLeft' && idx > 0) {
      refs.current[idx - 1]?.focus()
    }
    if (e.key === 'ArrowRight' && idx < 5) {
      refs.current[idx + 1]?.focus()
    }
  }

  const handlePaste = (e) => {
    const pasted = (e.clipboardData.getData('text') || '').replace(/\D/g, '').slice(0, 6)
    if (!pasted) return
    e.preventDefault()
    const next = Array.from({ length: 6 }, (_, i) => pasted[i] || '')
    onChange(next)
    refs.current[Math.min(pasted.length, 5)]?.focus()
  }

  return (
    <div className="pf-otp-grid" onPaste={handlePaste}>
      {digits.map((val, idx) => (
        <input
          key={idx}
          ref={(el) => {
            refs.current[idx] = el
          }}
          type="text"
          inputMode="numeric"
          autoComplete={idx === 0 ? 'one-time-code' : 'off'}
          maxLength={6}
          aria-label={`Verification digit ${idx + 1}`}
          className={'pf-otp-box' + (hasError ? ' err' : '')}
          value={val}
          onChange={(e) => handleChange(idx, e.target.value)}
          onKeyDown={(e) => handleKeyDown(idx, e)}
        />
      ))}
    </div>
  )
}

function formatTimer(sec) {
  const m = Math.floor(sec / 60)
  const s = sec % 60
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
}

export default function VerifyEmail({
  email: initialEmail = '',
  emailConfigured = true,
  onVerified,
  onNavigate,
}) {
  const [email, setEmail] = useState(initialEmail)
  const [digits, setDigits] = useState(['', '', '', '', '', ''])
  const [secondsLeft, setSecondsLeft] = useState(OTP_EXPIRE_SECONDS)
  const [cooldown, setCooldown] = useState(RESEND_COOLDOWN_SECONDS)
  const [error, setError] = useState(null)
  const [info, setInfo] = useState(null)
  const [submitting, setSubmitting] = useState(false)
  const [resending, setResending] = useState(false)

  useEffect(() => {
    if (initialEmail) setEmail(initialEmail)
  }, [initialEmail])

  useEffect(() => {
    const timer = setInterval(() => {
      setSecondsLeft((s) => (s > 0 ? s - 1 : 0))
      setCooldown((c) => (c > 0 ? c - 1 : 0))
    }, 1000)
    return () => clearInterval(timer)
  }, [])

  const go = (path) => (e) => {
    if (onNavigate) {
      e.preventDefault()
      onNavigate(path)
    }
  }

  const otpValue = digits.join('')

  const handleVerify = async (e) => {
    e.preventDefault()
    setError(null)
    setInfo(null)
    if (!email.trim() || !email.includes('@')) {
      setError('Enter the email address you registered with.')
      return
    }
    if (otpValue.length !== 6) {
      setError('Enter all 6 digits of your verification code.')
      return
    }
    setSubmitting(true)
    try {
      const res = await fetch('/api/auth/verify-otp', {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: email.trim(), otp: otpValue }),
      })
      const data = await res.json().catch(() => ({}))
      if (!res.ok) {
        setError(data.error || 'Invalid or expired verification code.')
        setSubmitting(false)
        return
      }
      setSubmitting(false)
      if (data.csrf_token) setCsrfToken(data.csrf_token)
      if (onVerified) onVerified(data.user)
      if (onNavigate) onNavigate('/overview')
    } catch {
      setError('Unable to reach the ProofForge authentication server.')
      setSubmitting(false)
    }
  }

  const handleResend = async () => {
    if (cooldown > 0 || resending) return
    setError(null)
    setInfo(null)
    if (!email.trim() || !email.includes('@')) {
      setError('Enter your email address before resending.')
      return
    }
    setResending(true)
    try {
      const res = await fetch('/api/auth/resend-otp', {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: email.trim() }),
      })
      const data = await res.json().catch(() => ({}))
      if (!res.ok) {
        setError(data.error || 'Unable to resend verification code.')
        if (data.retry_after) setCooldown(Number(data.retry_after))
      } else {
        setDigits(['', '', '', '', '', ''])
        setSecondsLeft(OTP_EXPIRE_SECONDS)
        setCooldown(data.cooldown_seconds || RESEND_COOLDOWN_SECONDS)
        setInfo(data.message || 'A new verification code has been issued.')
      }
    } catch {
      setError('Unable to reach the ProofForge authentication server.')
    } finally {
      setResending(false)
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
        <section className="pf-auth-card" aria-label="Verify your email">
          <div className="pf-auth-header">
            <div className="pf-auth-logo">
              <ShieldCheckIcon size={22} />
            </div>
            <h1>Check your email</h1>
            <p>
              Enter the 6-digit verification code sent to{' '}
              <strong style={{ color: 'var(--fg)' }}>{email || 'your email address'}</strong>.
            </p>
          </div>

          {!emailConfigured && (
            <div className="pf-alert info" style={{ marginBottom: 14 }}>
              Outbound email (SMTP) is not configured on this server. Configure <code className="mono">SMTP_HOST</code>,{' '}
              <code className="mono">SMTP_PORT</code>, <code className="mono">SMTP_USERNAME</code>,{' '}
              <code className="mono">SMTP_PASSWORD</code>, and <code className="mono">EMAIL_FROM</code> in{' '}
              <code className="mono">.env</code> to deliver verification codes.
            </div>
          )}

          <form className="pf-auth-form" onSubmit={handleVerify} noValidate>
            {!initialEmail && (
              <div className="pf-field">
                <label htmlFor="otp-email">Email address</label>
                <input
                  id="otp-email"
                  type="email"
                  className="pf-input"
                  placeholder="you@company.com"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                />
              </div>
            )}

            <div className="pf-field">
              <div className="pf-auth-row">
                <label>6-digit verification code</label>
                <span className={'mono ' + (secondsLeft === 0 ? 'bad' : 'mut')} style={{ fontSize: 12 }}>
                  {secondsLeft === 0 ? 'Expired' : `Expires in ${formatTimer(secondsLeft)}`}
                </span>
              </div>
              <OtpBoxes digits={digits} onChange={setDigits} hasError={Boolean(error)} />
            </div>

            {error && <div className="pf-alert error">{error}</div>}
            {info && <div className="pf-alert success">{info}</div>}

            <button className="btn" type="submit" disabled={submitting} style={{ width: '100%', padding: '11px 16px' }}>
              {submitting && <span className="pf-spinner" aria-hidden="true" />}
              {submitting ? 'Verifying…' : 'Verify Email'}
            </button>
          </form>

          <div className="pf-auth-footer">
            <button
              type="button"
              className="pf-link"
              disabled={cooldown > 0 || resending}
              onClick={handleResend}
              style={{ opacity: cooldown > 0 ? 0.6 : 1 }}
            >
              {resending
                ? 'Sending new code…'
                : cooldown > 0
                ? `Resend code in ${cooldown}s`
                : 'Resend verification code'}
            </button>
          </div>
        </section>
      </main>
    </div>
  )
}
