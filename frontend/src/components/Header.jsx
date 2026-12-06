import { useEffect, useRef, useState } from 'react'
import {
  ChevronDownIcon,
  GitBranchIcon,
  LogOutIcon,
  MenuIcon,
  MoonIcon,
  SettingsIcon,
  SunIcon,
} from './Icons'
import { initialsFor } from './Sidebar'

export default function Header({
  title,
  repo,
  baseTag,
  user,
  theme,
  onToggleTheme,
  onOpenMobileMenu,
  onNavigate,
  onLogout,
  isSample,
}) {
  const [menuOpen, setMenuOpen] = useState(false)
  const menuRef = useRef(null)

  useEffect(() => {
    const onDocClick = (e) => {
      if (menuRef.current && !menuRef.current.contains(e.target)) {
        setMenuOpen(false)
      }
    }
    document.addEventListener('mousedown', onDocClick)
    return () => document.removeEventListener('mousedown', onDocClick)
  }, [])

  return (
    <header className="pf-header">
      <div className="pf-header-left">
        <button
          type="button"
          className="pf-icon-btn pf-mobile-menu-btn"
          onClick={onOpenMobileMenu}
          aria-label="Open navigation menu"
        >
          <MenuIcon size={18} />
        </button>

        <div className="pf-breadcrumb">
          <span className="pf-breadcrumb-root pf-hide-collapsed">ProofForge</span>
          <span className="pf-breadcrumb-sep pf-hide-collapsed">/</span>
          <h1 className="pf-page-title">{title}</h1>
        </div>
      </div>

      <div className="pf-header-right">
        {repo && (
          <div className="pf-repo-chip" title={`Active repository: ${repo}`}>
            <GitBranchIcon size={13} />
            <code>{repo}</code>
            {baseTag && <span className="mono">@{baseTag}</span>}
          </div>
        )}

        <button
          type="button"
          className="pf-icon-btn"
          onClick={onToggleTheme}
          title={theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'}
          aria-label={theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'}
        >
          {theme === 'dark' ? <SunIcon size={16} /> : <MoonIcon size={16} />}
        </button>

        {user && (
          <div className="pf-user-menu-wrap" ref={menuRef}>
            <button
              type="button"
              className="pf-user-trigger"
              onClick={() => setMenuOpen((o) => !o)}
              aria-expanded={menuOpen}
              aria-haspopup="menu"
            >
              <span className="pf-avatar">{initialsFor(user)}</span>
              <span className="pf-hide-collapsed" style={{ maxWidth: 120, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                {user.name || user.email}
              </span>
              <ChevronDownIcon size={14} />
            </button>

            {menuOpen && (
              <div className="pf-dropdown" role="menu">
                <div className="pf-dropdown-header">
                  <div className="pf-user-name">{user.name || 'ProofForge User'}</div>
                  <div className="pf-user-email">{user.email}</div>
                </div>
                <button
                  type="button"
                  className="pf-dropdown-item"
                  role="menuitem"
                  onClick={() => {
                    setMenuOpen(false)
                    onNavigate('/profile')
                  }}
                >
                  <SettingsIcon size={14} />
                  Profile & Settings
                </button>
                {!isSample && (
                  <button
                    type="button"
                    className="pf-dropdown-item danger"
                    role="menuitem"
                    onClick={() => {
                      setMenuOpen(false)
                      onLogout()
                    }}
                  >
                    <LogOutIcon size={14} />
                    Sign Out
                  </button>
                )}
              </div>
            )}
          </div>
        )}
      </div>
    </header>
  )
}
