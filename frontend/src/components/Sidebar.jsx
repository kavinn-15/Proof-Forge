import { useMemo, useState } from 'react'
import AccountMenu, { initialsFor } from './AccountMenu'
import {
  NavIcon,
  PanelLeftIcon,
  PlusIcon,
  SearchIcon,
  ShieldCheckIcon,
} from './Icons'

export { initialsFor }

export default function Sidebar({
  navItems,
  pageKey,
  user,
  collapsed,
  onToggleCollapse,
  onNavigate,
  onNewAnalysis,
  onLogout,
  onCloseMobile,
  isSample,
}) {
  const [query, setQuery] = useState('')

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase()
    if (!q) return navItems
    return navItems.filter(([, label]) => label.toLowerCase().includes(q))
  }, [navItems, query])

  const handleNav = (key) => (e) => {
    e.preventDefault()
    onNavigate('/' + key)
    if (onCloseMobile) onCloseMobile()
  }

  return (
    <aside className="pf-sidebar" aria-label="Primary navigation">
      <div className="pf-sidebar-top">
        <a
          className="pf-brand"
          href="/"
          onClick={(e) => {
            e.preventDefault()
            onNavigate('/')
            if (onCloseMobile) onCloseMobile()
          }}
        >
          <span className="pf-brand-mark">
            <ShieldCheckIcon size={16} />
          </span>
          <span className="pf-brand-text">
            PROOF<span>FORGE</span>
          </span>
        </a>

        <button
          type="button"
          className="pf-icon-btn pf-desktop-collapse-btn"
          onClick={onToggleCollapse}
          title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
        >
          <PanelLeftIcon size={16} />
        </button>
      </div>

      <div className="pf-sidebar-actions">
        <button
          type="button"
          className="pf-new-btn"
          onClick={() => {
            onNewAnalysis()
            if (onCloseMobile) onCloseMobile()
          }}
          title="New Analysis"
        >
          <PlusIcon size={16} />
          <span className="pf-hide-collapsed">New Analysis</span>
        </button>

        {!collapsed && (
          <div className="pf-nav-search pf-hide-collapsed">
            <SearchIcon size={14} />
            <input
              type="search"
              placeholder="Filter sections…"
              aria-label="Filter navigation sections"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </div>
        )}
      </div>

      <nav className="pf-nav-list">
        {!collapsed && <div className="pf-nav-section-label pf-hide-collapsed">Workspace</div>}
        {filtered.map(([k, label]) => (
          <a
            key={k}
            href={'/' + k}
            className={'pf-nav-item' + (pageKey === k ? ' on' : '')}
            onClick={handleNav(k)}
            title={collapsed ? label : undefined}
          >
            <NavIcon id={k} size={16} />
            <span className="pf-hide-collapsed">{label}</span>
          </a>
        ))}
        {filtered.length === 0 && !collapsed && (
          <div className="mut" style={{ padding: '12px 10px', fontSize: 12.5 }}>
            No matching sections.
          </div>
        )}
      </nav>

      <div className="pf-sidebar-footer">
        <AccountMenu
          user={user}
          collapsed={collapsed}
          onNavigate={onNavigate}
          onLogout={onLogout}
          onCloseMobile={onCloseMobile}
          isSample={isSample}
        />
      </div>
    </aside>
  )
}
