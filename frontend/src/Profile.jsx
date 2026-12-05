import { useEffect, useState } from 'react'

export default function Profile({ user, data, onUpdateUser, onLogout }) {
  const [name, setName] = useState(user?.name || '')
  const [nameMsg, setNameMsg] = useState(null)
  const [nameErr, setNameErr] = useState(null)
  const [savingName, setSavingName] = useState(false)

  const [currentPassword, setCurrentPassword] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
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
        headers: { 'Content-Type': 'application/json' },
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
    if (newPassword.length < 6) {
      setPwErr('New password must be at least 6 characters.')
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
        headers: { 'Content-Type': 'application/json' },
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
      <h2>Profile</h2>

      <div className="stats">
        <div className="stat">
          <small>Name</small>
          <strong>{user?.name || '—'}</strong>
        </div>
        <div className="stat">
          <small>Email</small>
          <strong style={{ fontSize: 16, wordBreak: 'break-all' }}>{user?.email || '—'}</strong>
        </div>
        <div className="stat">
          <small>Active Repository</small>
          <strong style={{ fontSize: 16 }}>{data?.summary?.repo || 'pallets/click'}</strong>
        </div>
        <div className="stat">
          <small>Tasks / Ledger</small>
          <strong>
            {tasks.length} / {ledgerCount}
          </strong>
        </div>
      </div>

      <section className="card">
        <h3>Account Details</h3>
        <form onSubmit={handleSaveName} noValidate style={{ maxWidth: 440, marginTop: 12 }}>
          <div className="lp-field" style={{ marginBottom: 12 }}>
            <label htmlFor="prof-email">Email</label>
            <input id="prof-email" type="email" value={user?.email || ''} disabled />
          </div>
          <div className="lp-field" style={{ marginBottom: 12 }}>
            <label htmlFor="prof-name">Display Name</label>
            <input
              id="prof-name"
              type="text"
              value={name}
              onChange={(e) => {
                setName(e.target.value)
                if (nameErr) setNameErr(null)
              }}
            />
            {nameErr && <span className="lp-err">{nameErr}</span>}
          </div>
          <div className="row">
            <button className="btn" type="submit" disabled={savingName}>
              {savingName ? 'Saving…' : 'Save Name'}
            </button>
            {nameMsg && <span className="ok">{nameMsg}</span>}
          </div>
        </form>
      </section>

      <section className="card">
        <h3>Change Password</h3>
        <form onSubmit={handleChangePassword} noValidate style={{ maxWidth: 440, marginTop: 12 }}>
          <div className="lp-field" style={{ marginBottom: 12 }}>
            <label htmlFor="prof-cur-pw">Current Password</label>
            <input
              id="prof-cur-pw"
              type="password"
              value={currentPassword}
              onChange={(e) => setCurrentPassword(e.target.value)}
            />
          </div>
          <div className="lp-field" style={{ marginBottom: 12 }}>
            <label htmlFor="prof-new-pw">New Password</label>
            <input
              id="prof-new-pw"
              type="password"
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
            />
          </div>
          <div className="lp-field" style={{ marginBottom: 12 }}>
            <label htmlFor="prof-conf-pw">Confirm New Password</label>
            <input
              id="prof-conf-pw"
              type="password"
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
            />
          </div>
          {pwErr && <div className="lp-err" style={{ marginBottom: 10 }}>{pwErr}</div>}
          <div className="row">
            <button className="btn" type="submit" disabled={savingPw}>
              {savingPw ? 'Updating…' : 'Update Password'}
            </button>
            {pwMsg && <span className="ok">{pwMsg}</span>}
          </div>
        </form>
      </section>

      {onLogout && (
        <section className="card">
          <header>
            <div>
              <h3>Session</h3>
              <p className="mut" style={{ margin: '4px 0 0', fontSize: 13 }}>
                Signed in as <code className="mono">{user?.email}</code>
              </p>
            </div>
            <button type="button" className="btn ghost" onClick={onLogout}>
              Sign Out
            </button>
          </header>
        </section>
      )}
    </>
  )
}
