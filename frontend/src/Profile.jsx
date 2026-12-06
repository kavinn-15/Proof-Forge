import { useEffect, useState } from 'react'
import { csrfHeaders, validatePasswordStrength } from './authSession'
import { EyeIcon, EyeOffIcon, LogOutIcon } from './components/Icons'

export default function Profile({ user, data, onUpdateUser, onLogout }) {
  const [name, setName] = useState(user?.name || '')
  const [nameMsg, setNameMsg] = useState(null)
  const [nameErr, setNameErr] = useState(null)
  const [savingName, setSavingName] = useState(false)

  const [currentPassword, setCurrentPassword] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [showPw, setShowPw] = useState(false)
  const [pwMsg, setPwMsg] = useState(null)
  const [pwErr, setPwErr] = useState(null)
  const [savingPw, setSavingPw] = useState(false)

  useEffect(() => {
    setName(user?.name || '')
  }, [user])

  const handleSaveName = async (e) => {
    e.preventDefault()
    setNameMsg(null)
    setNameErr(null)
    if (!name.trim()) {
      setNameErr('Display name cannot be empty.')
      return
    }
    setSavingName(true)
    try {
      const res = await fetch('/api/auth/profile', {
        method: 'PATCH',
        credentials: 'include',
        headers: csrfHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({ name: name.trim() }),
      })
      const payload = await res.json().catch(() => ({}))
      if (!res.ok) {
        setNameErr(payload.error || 'Could not update display name.')
      } else {
        if (onUpdateUser && payload.user) onUpdateUser(payload.user)
        setNameMsg('Display name updated.')
      }
    } catch {
      setNameErr('Unable to reach the ProofForge server.')
    } finally {
      setSavingName(false)
    }
  }

  const handleChangePassword = async (e) => {
    e.preventDefault()
    setPwMsg(null)
    setPwErr(null)
    if (!currentPassword) {
      setPwErr('Current password is required.')
      return
    }
    const pwErrMsg = validatePasswordStrength(newPassword)
    if (pwErrMsg) {
      setPwErr(pwErrMsg)
      return
    }
    if (newPassword !== confirmPassword) {
      setPwErr('New passwords do not match.')
      return
    }
    setSavingPw(true)
    try {
      const res = await fetch('/api/auth/profile', {
        method: 'PATCH',
        credentials: 'include',
        headers: csrfHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({
          current_password: currentPassword,
          new_password: newPassword,
        }),
      })
      const payload = await res.json().catch(() => ({}))
      if (!res.ok) {
        setPwErr(payload.error || 'Could not update password.')
      } else {
        setCurrentPassword('')
        setNewPassword('')
        setConfirmPassword('')
        setPwMsg('Password updated successfully.')
      }
    } catch {
      setPwErr('Unable to reach the ProofForge server.')
    } finally {
      setSavingPw(false)
    }
  }

  const tasks = data?.tasks || []
  const ledgerCount = data?.ledger_verification?.entries_checked ?? data?.ledger?.length ?? 0

  return (
    <>
      <div className="pf-section-head">
        <h2>Profile & Account Settings</h2>
      </div>

      <div className="stats">
        <div className="stat">
          <small>Name</small>
          <strong>{user?.name || '—'}</strong>
        </div>
        <div className="stat">
          <small>Email</small>
          <strong style={{ fontSize: 15, wordBreak: 'break-all' }}>{user?.email || '—'}</strong>
        </div>
        <div className="stat">
          <small>Active Repository</small>
          <strong style={{ fontSize: 15 }}>{data?.summary?.repo || 'pallets/click'}</strong>
        </div>
        <div className="stat">
          <small>Tasks / Ledger</small>
          <strong>
            {tasks.length} / {ledgerCount}
          </strong>
        </div>
      </div>

      <div className="pf-settings-grid">
        <section className="card">
          <h3>Personal & Email Information</h3>
          <p className="mut" style={{ margin: '0 0 16px', fontSize: 13 }}>
            Manage your display name and view your registered account email.
          </p>
          <form className="pf-auth-form" onSubmit={handleSaveName} noValidate>
            <div className="pf-field">
              <label htmlFor="prof-email">Email address</label>
              <input id="prof-email" className="pf-input" type="email" value={user?.email || ''} disabled />
            </div>
            <div className="pf-field">
              <label htmlFor="prof-name">Display name</label>
              <input
                id="prof-name"
                className={'pf-input' + (nameErr ? ' err' : '')}
                type="text"
                value={name}
                onChange={(e) => {
                  setName(e.target.value)
                  if (nameErr) setNameErr(null)
                }}
              />
              {nameErr && <span className="pf-err">{nameErr}</span>}
            </div>
            {nameMsg && <div className="pf-alert success">{nameMsg}</div>}
            <div>
              <button className="btn" type="submit" disabled={savingName}>
                {savingName && <span className="pf-spinner" aria-hidden="true" />}
                {savingName ? 'Saving…' : 'Save Changes'}
              </button>
            </div>
          </form>
        </section>

        <section className="card">
          <h3>Password & Security</h3>
          <p className="mut" style={{ margin: '0 0 16px', fontSize: 13 }}>
            Update your password using your current credentials.
          </p>
          <form className="pf-auth-form" onSubmit={handleChangePassword} noValidate>
            <div className="pf-field">
              <label htmlFor="prof-cur-pw">Current password</label>
              <div className="pf-input-wrap">
                <input
                  id="prof-cur-pw"
                  className="pf-input"
                  type={showPw ? 'text' : 'password'}
                  autoComplete="current-password"
                  value={currentPassword}
                  onChange={(e) => setCurrentPassword(e.target.value)}
                />
                <button
                  type="button"
                  className="pf-eye-btn"
                  onClick={() => setShowPw((v) => !v)}
                  aria-label={showPw ? 'Hide passwords' : 'Show passwords'}
                >
                  {showPw ? <EyeOffIcon size={16} /> : <EyeIcon size={16} />}
                </button>
              </div>
            </div>
            <div className="pf-field">
              <label htmlFor="prof-new-pw">New password</label>
              <input
                id="prof-new-pw"
                className="pf-input"
                type={showPw ? 'text' : 'password'}
                autoComplete="new-password"
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
              />
            </div>
            <div className="pf-field">
              <label htmlFor="prof-conf-pw">Confirm new password</label>
              <input
                id="prof-conf-pw"
                className="pf-input"
                type={showPw ? 'text' : 'password'}
                autoComplete="new-password"
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
              />
            </div>
            {pwErr && <div className="pf-alert error">{pwErr}</div>}
            {pwMsg && <div className="pf-alert success">{pwMsg}</div>}
            <div>
              <button className="btn" type="submit" disabled={savingPw}>
                {savingPw && <span className="pf-spinner" aria-hidden="true" />}
                {savingPw ? 'Updating…' : 'Update Password'}
              </button>
            </div>
          </form>
        </section>
      </div>

      {onLogout && (
        <section className="card">
          <header>
            <div>
              <h3>Session Management</h3>
              <p className="mut" style={{ margin: '4px 0 0', fontSize: 13 }}>
                Authenticated via secure HttpOnly session cookie as <code className="mono">{user?.email}</code>.
              </p>
            </div>
            <button type="button" className="btn danger" onClick={onLogout}>
              <LogOutIcon size={15} />
              Sign Out
            </button>
          </header>
        </section>
      )}
    </>
  )
}
