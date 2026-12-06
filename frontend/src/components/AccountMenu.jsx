import { useEffect, useRef, useState } from 'react'
import {
  ChevronRightIcon,
  HelpCircleIcon,
  LogOutIcon,
  SettingsIcon,
  SlidersIcon,
  SparklesIcon,
  UserIcon,
} from './Icons'

export function initialsFor(user) {
  const src = (user?.name || user?.email || 'PF').trim()
  const parts = src.split(/[\s@._-]+/).filter(Boolean)
  if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase()
  return src.slice(0, 2).toUpperCase()
}

export default function AccountMenu({
  user,
  collapsed,
  onNavigate,
  onLogout,
  onCloseMobile,
  isSample,
}) {
  const [open, setOpen] = useState(false)
  const [helpOpen, setHelpOpen] = useState(false)
  const wrapRef = useRef(null)

  useEffect(() => {
    if (!open) {
      setHelpOpen(false)
      return
    }
    const onMouseDown = (e) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target)) {
        setOpen(false)
      }
    }
    const onKeyDown = (e) => {
      if (e.key === 'Escape') {
        setOpen(false)
      }
    }
    document.addEventListener('mousedown', onMouseDown)
    document.addEventListener('keydown', onKeyDown)
    return () => {
      document.removeEventListener('mousedown', onMouseDown)
      document.removeEventListener('keydown', onKeyDown)
    }
  }, [open])

  if (!user) return null

  const displayName = user.name || user.email || 'ProofForge User'
  const planLabel = user.plan || 'Free'
  const initials = initialsFor(user)

  const go = (path) => {
    setOpen(false)
    setHelpOpen(false)
    onNavigate(path)
    if (onCloseMobile) onCloseMobile()
  }

  return (
    <div className="pf-acct-wrap" ref={wrapRef}>
      {open && (
        <>
          <div
            className="pf-acct-mobile-backdrop"
            onClick={() => setOpen(false)}
            aria-hidden="true"
          />
          <div
            className={'pf-acct-popup' + (collapsed ? ' is-collapsed-anchor' : '')}
            role="menu"
            aria-label="Account menu"
          >
            <button
              type="button"
              className="pf-acct-top"
              role="menuitem"
              onClick={() => go('/profile')}
            >
              <span className="pf-acct-avatar">{initials}</span>
              <span className="pf-acct-top-meta">
                <span className="pf-acct-top-name">{displayName}</span>
                <span className="pf-acct-top-plan">{planLabel}</span>
              </span>
              <ChevronRightIcon size={18} className="pf-acct-chevron" />
            </button>

            <div className="pf-acct-divider" role="separator" />

            <div className="pf-acct-group">
              <button
                type="button"
                className="pf-acct-item"
                role="menuitem"
                onClick={() => go('/upgrade')}
              >
                <SparklesIcon size={22} />
                <span>Try Plus Free</span>
              </button>

              <button
                type="button"
                className="pf-acct-item"
                role="menuitem"
                onClick={() => go('/personalization')}
              >
                <SlidersIcon size={22} />
                <span>Personalization</span>
              </button>

              <button
                type="button"
                className="pf-acct-item"
                role="menuitem"
                onClick={() => go('/profile')}
              >
                <UserIcon size={22} />
                <span>Profile</span>
              </button>

              <button
                type="button"
                className="pf-acct-item"
                role="menuitem"
                onClick={() => go('/settings')}
              >
                <SettingsIcon size={22} />
                <span>Settings</span>
              </button>
            </div>

            <div className="pf-acct-divider" role="separator" />

            <div className="pf-acct-group">
              <button
                type="button"
                className="pf-acct-item pf-acct-item-between"
                role="menuitem"
                aria-expanded={helpOpen}
                onClick={() => setHelpOpen((h) => !h)}
              >
                <span className="pf-acct-item-left">
                  <HelpCircleIcon size={22} />
                  <span>Help</span>
                </span>
                <ChevronRightIcon
                  size={18}
                  className={'pf-acct-chevron' + (helpOpen ? ' is-open' : '')}
                />
              </button>

              {helpOpen && (
                <div className="pf-acct-submenu">
                  <button
                    type="button"
                    className="pf-acct-subitem"
                    onClick={() => go('/help')}
                  >
                    Documentation & CLI Guide
                  </button>
                  <button
                    type="button"
                    className="pf-acct-subitem"
                    onClick={() => go('/reports')}
                  >
                    Reports & Artifacts
                  </button>
                </div>
              )}

              {!isSample && (
                <button
                  type="button"
                  className="pf-acct-item"
                  role="menuitem"
                  onClick={() => {
                    setOpen(false)
                    onLogout()
                  }}
                >
                  <LogOutIcon size={22} />
                  <span>Log out</span>
                </button>
              )}
            </div>
          </div>
        </>
      )}

      <button
        type="button"
        className="pf-acct-trigger"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        aria-haspopup="menu"
        title={collapsed ? `${displayName} (${planLabel})` : undefined}
      >
        <span className="pf-acct-avatar pf-acct-avatar-sm">{initials}</span>
        <span className="pf-acct-trigger-meta pf-hide-collapsed">
          <span className="pf-acct-trigger-name">{displayName}</span>
          <span className="pf-acct-trigger-plan">{planLabel}</span>
        </span>
        <ChevronRightIcon size={16} className="pf-acct-trigger-chev pf-hide-collapsed" />
      </button>
    </div>
  )
}
