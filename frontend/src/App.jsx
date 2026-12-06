import { useCallback, useEffect, useMemo, useState } from 'react'
import { csrfHeaders, setCsrfToken } from './authSession'
import Header from './components/Header'
import Sidebar from './components/Sidebar'
import Landing from './Landing'
import Login from './Login'
import Particles from './Particles'
import { ForgotPassword, ResetPassword } from './PasswordReset'
import Profile from './Profile'
import VerifyEmail from './VerifyEmail'
import { validateRepoFields } from './repoValidation'

const NAV = [
  ['overview', 'Overview'],
  ['repo', 'Repository Analysis'],
  ['gap', 'Gap Atlas'],
  ['discovery', 'Feature Discovery'],
  ['tasks', 'Generated Tasks'],
  ['gauntlet', 'Mutant Gauntlet'],
  ['validation', 'Harbor Validation'],
  ['ledger', 'Evidence Ledger'],
  ['cost', 'Cost & Timing'],
  ['reports', 'Reports & Downloads'],
  ['profile', 'Profile'],
]

const SAMPLE = new URLSearchParams(location.search).has('sample')

const canon = (v) =>
  v && typeof v === 'object'
    ? Array.isArray(v)
      ? '[' + v.map(canon).join(',') + ']'
      : '{' +
        Object.keys(v)
          .sort()
          .map((k) => JSON.stringify(k) + ':' + canon(v[k]))
          .join(',') +
        '}'
    : JSON.stringify(v)

async function sha256(s) {
  const b = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(s))
  return [...new Uint8Array(b)].map((x) => x.toString(16).padStart(2, '0')).join('')
}

async function verifyBrowserLedger(L) {
  let prev = ''
  const bad = []
  for (let idx = 0; idx < L.length; idx++) {
    const e = L[idx]
    const { hash, ...rest } = e
    if (idx === 0 && e.prev_hash === '0'.repeat(64)) {
      prev = e.prev_hash
    }
    if (e.prev_hash !== prev || (await sha256(prev + canon(rest))) !== hash) {
      bad.push(e.id ?? e.index ?? idx)
    }
    prev = hash
  }
  return bad
}

const Empty = ({ what, hint }) => (
  <div className="empty">
    <b>No {what} yet</b>
    <span>{hint || 'Run the pipeline to populate this view.'}</span>
  </div>
)

const Stat = ({ k, v, ok }) => (
  <div className="stat">
    <small>{k}</small>
    <strong className={ok === false ? 'bad' : ok ? 'ok' : ''}>{v ?? '—'}</strong>
  </div>
)

const Table = ({ h, children }) => (
  <div className="wrap">
    <table>
      <thead>
        <tr>
          {h.map((x) => (
            <th key={x}>{x}</th>
          ))}
        </tr>
      </thead>
      <tbody>{children}</tbody>
    </table>
  </div>
)

const StatusPill = ({ status }) => {
  const s = String(status || 'NOT RUN').toUpperCase()
  const cls =
    s === 'PASSED'
      ? 'ok'
      : s === 'FAILED'
      ? 'bad'
      : s === 'BLOCKED'
      ? 'blocked'
      : 'notrun'
  return <span className={`pill ${cls}`}>{s}</span>
}

const Mark = ({ v }) => <span className={v ? 'ok' : 'bad'}>{v ? '✓' : '✗'}</span>

function Overview({ d, ledgerStatus, onRefresh }) {
  const [repoUrl, setRepoUrl] = useState(d?.summary?.repo_url || 'https://github.com/pallets/click.git')
  const [ref, setRef] = useState(d?.summary?.base_tag || '8.5.1')
  const [fieldErrors, setFieldErrors] = useState({})
  const [resumeFlag, setResumeFlag] = useState(true)
  const [skipCache, setSkipCache] = useState(false)
  const [running, setRunning] = useState(false)
  const [runResult, setRunResult] = useState(null)

  useEffect(() => {
    if (d?.summary?.repo_url) setRepoUrl((prev) => prev || d.summary.repo_url)
    if (d?.summary?.base_tag) setRef((prev) => prev || d.summary.base_tag)
  }, [d])

  const s = d?.summary || {}
  const tasks = d?.tasks || []
  const ver = d?.ledger_verification
  const entriesCount = ver?.entries_checked ?? (d?.ledger?.length || 0)
  const ledgerOk = ver ? ver.valid : ledgerStatus ? ledgerStatus.length === 0 : null

  const startPipeline = async (e) => {
    if (e) e.preventDefault()
    const errs = validateRepoFields(repoUrl, ref)
    setFieldErrors(errs)
    if (Object.keys(errs).length > 0) return

    setRunning(true)
    setRunResult(null)
    try {
      const res = await fetch('/api/pipeline/run', {
        method: 'POST',
        credentials: 'include',
        headers: csrfHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({
          repo_url: repoUrl.trim(),
          ref: ref.trim() || null,
          resume: resumeFlag,
          skip_llm_cache: skipCache,
        }),
      })
      const startData = await res.json().catch(() => ({}))
      if (!res.ok) {
        if (startData.field) {
          setFieldErrors({ [startData.field]: startData.error || 'Invalid input.' })
        } else {
          setRunResult({ returncode: -1, error: startData.error || 'Failed to start pipeline' })
        }
        setRunning(false)
        return
      }
      setRunResult({ running: true, job_id: startData.job_id, repo_url: startData.repo_url, ref: startData.ref })
      const poll = async () => {
        try {
          const sRes = await fetch('/api/pipeline/status', { credentials: 'include' })
          const sData = await sRes.json()
          setRunResult(sData)
          if (sData.running) {
            setTimeout(poll, 2000)
            return
          }
          setRunning(false)
          if (onRefresh) onRefresh()
        } catch {
          setRunResult({ returncode: -1, error: 'Lost connection while checking pipeline status.' })
          setRunning(false)
        }
      }
      setTimeout(poll, 1500)
    } catch {
      setRunResult({ returncode: -1, error: 'Unable to reach the ProofForge backend API.' })
      setRunning(false)
    }
  }

  const stages = d?.pipeline_stages || {}
  const stageEntries = Object.entries(stages)

  return (
    <>
      <section className="hero">
        <Particles />
        <div>
          <p className="eyebrow">ProofForge · Automated Harbor Task Pipeline</p>
          <h1>
            Every task
            <br />
            ships its proof.
          </h1>
          <p className="lead">
            Evidence → requirement → test → mutant → tamper-evident run record for{' '}
            <code>{s.repo || 'pallets/click'}</code>.
          </p>
        </div>
      </section>

      <div className="stats">
        <Stat k="Repository" v={s.repo} />
        <Stat k="Base Commit" v={s.base_commit?.slice(0, 12)} />
        <Stat k="Generated Tasks" v={tasks.length} />
        <Stat k="Ledger Entries" v={entriesCount} />
        <Stat
          k="Ledger Integrity"
          v={ledgerOk === null ? 'NOT VERIFIED' : ledgerOk ? 'VALID' : 'INVALID'}
          ok={ledgerOk === null ? undefined : ledgerOk}
        />
      </div>

      {stageEntries.length > 0 && (
        <section className="card">
          <h3>Pipeline Stages</h3>
          <Table h={['Stage', 'Status']}>
            {stageEntries.map(([name, st]) => (
              <tr key={name}>
                <td className="mono">{name}</td>
                <td>
                  <StatusPill status={st} />
                </td>
              </tr>
            ))}
          </Table>
        </section>
      )}

      {!SAMPLE && (
        <section className="card" id="pipeline-control">
          <form onSubmit={startPipeline} noValidate>
            <header>
              <h3>Pipeline Control</h3>
              <button className="btn" type="submit" disabled={running}>
                {running ? 'Running Pipeline…' : 'Start Analysis'}
              </button>
            </header>
            <div className="lp-form-grid" style={{ marginTop: 14 }}>
              <div className="lp-field">
                <label htmlFor="ov-repo-url">GitHub Repository URL *</label>
                <input
                  id="ov-repo-url"
                  type="url"
                  required
                  className={fieldErrors.repo_url ? 'err' : ''}
                  placeholder="https://github.com/pallets/click"
                  value={repoUrl}
                  onChange={(e) => {
                    setRepoUrl(e.target.value)
                    if (fieldErrors.repo_url) setFieldErrors((p) => ({ ...p, repo_url: null }))
                  }}
                />
                {fieldErrors.repo_url && <span className="lp-err">{fieldErrors.repo_url}</span>}
              </div>
              <div className="lp-field">
                <label htmlFor="ov-ref">Branch, Tag, or Commit</label>
                <input
                  id="ov-ref"
                  type="text"
                  className={fieldErrors.ref ? 'err' : ''}
                  placeholder="8.5.1"
                  value={ref}
                  onChange={(e) => {
                    setRef(e.target.value)
                    if (fieldErrors.ref) setFieldErrors((p) => ({ ...p, ref: null }))
                  }}
                />
                {fieldErrors.ref && <span className="lp-err">{fieldErrors.ref}</span>}
              </div>
            </div>
            <div className="row" style={{ marginTop: 12 }}>
              <label className="check">
                <input
                  type="checkbox"
                  checked={resumeFlag}
                  onChange={(e) => setResumeFlag(e.target.checked)}
                />
                Resume from existing stage outputs (<code>--resume</code>)
              </label>
              <label className="check">
                <input
                  type="checkbox"
                  checked={skipCache}
                  onChange={(e) => setSkipCache(e.target.checked)}
                />
                Bypass LLM prompt cache (<code>--skip-llm-cache</code>)
              </label>
            </div>
          </form>
          {runResult && (
            <div style={{ marginTop: 14 }}>
              <div className="row">
                <span className={'pill ' + (runResult.running ? 'blocked' : runResult.returncode === 0 ? 'ok' : 'bad')}>
                  {runResult.running ? 'RUNNING' : `Exit code ${runResult.returncode}`}
                </span>
                {runResult.job_id && (
                  <span className="mono mut">
                    Job {runResult.job_id} · {runResult.repo_url}
                    {runResult.ref ? ` (${runResult.ref})` : ''}
                  </span>
                )}
              </div>
              {runResult.error && <div className="lp-err" style={{ marginTop: 8 }}>{runResult.error}</div>}
              {(runResult.stdout || runResult.stderr) && (
                <pre>{`${runResult.stdout || ''}\n${runResult.stderr || ''}`.trim()}</pre>
              )}
            </div>
          )}
        </section>
      )}

      {d?.baseline ? (
        <section className="card">
          <h3>Baseline Test Run</h3>
          <pre>{JSON.stringify(d.baseline.snapshot || d.baseline, null, 2)}</pre>
        </section>
      ) : (
        <Empty what="baseline test run" hint="No baseline recorded yet (validation_results/baseline.json)." />
      )}

      {d?.manifest ? (
        <section className="card">
          <h3>Run Manifest</h3>
          <pre>{JSON.stringify(d.manifest, null, 2)}</pre>
        </section>
      ) : (
        <Empty what="run manifest" hint="No run manifest populated yet (run_manifest.json)." />
      )}
    </>
  )
}

function RepoAnalysis({ d }) {
  const [query, setQuery] = useState('')
  const ast = d?.ast_index
  const modules = ast?.modules || []
  const top15 = useMemo(
    () =>
      [...modules]
        .sort((a, b) => b.classes + b.functions - (a.classes + a.functions))
        .slice(0, 15),
    [modules]
  )
  const maxSym = Math.max(...top15.map((m) => m.classes + m.functions), 1)
  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase()
    if (!q) return modules
    return modules.filter(
      (m) => m.module.toLowerCase().includes(q) || m.path.toLowerCase().includes(q)
    )
  }, [modules, query])

  if (!ast) {
    return (
      <>
        <h2>Repository Analysis</h2>
        <Empty what="AST index" hint="No AST index recorded yet (validation_results/ast_index.json)." />
      </>
    )
  }

  return (
    <>
      <h2>Repository Analysis</h2>
      <div className="stats">
        <Stat k="Modules" v={ast.total_modules} />
        <Stat k="Classes" v={ast.total_classes} />
        <Stat k="Functions" v={ast.total_functions} />
      </div>

      <section className="card">
        <h3>Top 15 Modules by AST Symbols</h3>
        {top15.map((m) => {
          const total = m.classes + m.functions
          return (
            <div className="chart-row" key={m.path}>
              <span className="mono">{m.module}</span>
              <div className="bar">
                <i style={{ width: `${(total / maxSym) * 100}%` }} />
              </div>
              <span className="mono mut">{total}</span>
            </div>
          )
        })}
      </section>

      <input
        className="input"
        placeholder="Filter modules or paths…"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
      />
      <Table h={['Module', 'Path', 'Classes', 'Functions', 'Imports']}>
        {filtered.map((m) => (
          <tr key={m.path}>
            <td className="mono">{m.module}</td>
            <td className="mono">{m.path}</td>
            <td>{m.classes}</td>
            <td>{m.functions}</td>
            <td>{m.imports}</td>
          </tr>
        ))}
      </Table>
    </>
  )
}

function GapAtlas({ d }) {
  const groups = d?.gap || []
  const raw = d?.gap_evidence || []
  const [selectedIdx, setSelectedIdx] = useState(0)
  const byType = useMemo(() => {
    const counts = {}
    const items = raw.length ? raw : groups.flatMap((g) => g.evidence || [])
    for (const item of items) {
      const t = item.evidence_type || item.type || 'unknown'
      counts[t] = (counts[t] || 0) + 1
    }
    return Object.entries(counts).sort((a, b) => b[1] - a[1])
  }, [raw, groups])

  if (!groups.length) {
    return (
      <>
        <h2>Gap Atlas</h2>
        <Empty what="Gap Atlas" hint="No mined gap evidence found yet (validation_results/gap_evidence.json)." />
      </>
    )
  }

  const maxTypeCount = Math.max(...byType.map(([, c]) => c), 1)
  const selected = groups[selectedIdx] || groups[0]

  return (
    <>
      <h2>Gap Atlas</h2>
      <section className="card">
        <h3>Mined Evidence by Type ({raw.length || selected.evidence?.length || 0} total)</h3>
        {byType.map(([type, count]) => (
          <div className="chart-row" key={type}>
            <span className="mono">{type}</span>
            <div className="bar">
              <i style={{ width: `${(count / maxTypeCount) * 100}%` }} />
            </div>
            <span className="mono mut">{count}</span>
          </div>
        ))}
      </section>

      <div className="tiles">
        {groups.map((m, idx) => (
          <button
            key={m.module}
            className={'tile' + (idx === selectedIdx ? ' on' : '')}
            style={{ '--d': m.density }}
            onClick={() => setSelectedIdx(idx)}
          >
            <b className="mono">{m.module}</b>
            <small>
              {(m.evidence || []).length} evidence · {Math.round(m.density * 100)}% relative density
            </small>
          </button>
        ))}
      </div>

      <Table h={['Type', 'Location', 'Symbol', 'Why it matters']}>
        {(selected.evidence || []).map((e, k) => (
          <tr key={k}>
            <td className="mono">{e.type}</td>
            <td className="mono">
              {e.file}:{e.line}
            </td>
            <td className="mono">{e.symbol || '—'}</td>
            <td>{e.reason}</td>
          </tr>
        ))}
      </Table>
    </>
  )
}

function Discovery({ d }) {
  const disc = d?.discovery
  const sampleCand = d?.candidates
  if (!disc && !sampleCand?.length) {
    return (
      <>
        <h2>Feature Discovery</h2>
        <Empty what="feature discovery" hint="No feature discovery output found yet (validation_results/discovery.json)." />
      </>
    )
  }

  const selected = disc?.selected || sampleCand?.filter((c) => c.status === 'selected') || []
  const rejected = disc?.rejected || sampleCand?.filter((c) => c.status === 'rejected') || []
  const totalGen = disc?.total_generated ?? sampleCand?.length ?? 0
  const cats = disc?.categories_covered || [...new Set(selected.map((s) => s.category))]
  const matrix = disc?.similarity_matrix || d?.similarity?.matrix
  const labels = disc?.similarity_labels || d?.similarity?.labels

  return (
    <>
      <h2>Feature Discovery</h2>
      <div className="stats">
        <Stat k="Generated Candidates" v={totalGen} />
        <Stat k="Selected Features" v={selected.length} />
        <Stat k="Categories Covered" v={cats.length} />
      </div>

      <h3>Selected Features</h3>
      <Table h={['ID', 'Title', 'Category', 'Target Modules']}>
        {selected.map((c) => (
          <tr key={c.candidate_id || c.id}>
            <td className="mono">{c.candidate_id || c.id}</td>
            <td>{c.title}</td>
            <td>
              <span className="pill selected">{c.category}</span>
            </td>
            <td className="mono">{(c.target_modules || []).join(', ') || '—'}</td>
          </tr>
        ))}
      </Table>

      {matrix && labels && (
        <>
          <h3>Selected Feature Similarity Matrix</h3>
          <div
            className="hm"
            style={{ gridTemplateColumns: `auto repeat(${labels.length}, 1fr)` }}
          >
            <i />
            {labels.map((l) => (
              <small key={l} className="mono">
                {l}
              </small>
            ))}
            {matrix.flatMap((r, i) => [
              <small key={'l' + i} className="mono">
                {labels[i]}
              </small>,
              ...r.map((v, j) => (
                <span key={`${i}-${j}`} style={{ '--d': v }}>
                  {Number(v).toFixed(2)}
                </span>
              )),
            ])}
          </div>
        </>
      )}

      {rejected.length > 0 && (
        <>
          <h3>Rejected Candidates</h3>
          <Table h={['Candidate ID', 'Title', 'Rejection Reason']}>
            {rejected.map((r, idx) => {
              const cand = r.candidate || r
              return (
                <tr key={cand.candidate_id || cand.id || idx}>
                  <td className="mono">{cand.candidate_id || cand.id}</td>
                  <td>{cand.title}</td>
                  <td>{r.rejection_reason || r.reason}</td>
                </tr>
              )
            })}
          </Table>
        </>
      )}
    </>
  )
}

function Tasks({ d }) {
  const tasks = d?.tasks || []
  const [openDoc, setOpenDoc] = useState({})
  if (!tasks.length) {
    return (
      <>
        <h2>Generated Tasks</h2>
        <Empty what="tasks" hint="No generated task directories found under generated_tasks/." />
      </>
    )
  }

  const toggle = (id, kind) =>
    setOpenDoc((prev) => ({
      ...prev,
      [id]: prev[id] === kind ? null : kind,
    }))

  return (
    <>
      <h2>Generated Tasks</h2>
      {tasks.map((t) => (
        <section className="card" key={t.id}>
          <header>
            <h3>
              {t.id} · {t.title}
            </h3>
            <div className="row">
              <span className="pill">{t.category}</span>
              {!SAMPLE && (
                <a className="btn" href={`/api/tasks/${t.id}/zip`}>
                  Download {t.id}.zip
                </a>
              )}
            </div>
          </header>
          <p className="mono mut">{(t.modules || []).join(' · ')}</p>

          {(t.ref_validation || t.stage_statuses) && (
            <div className="row" style={{ marginBottom: 12 }}>
              <span className="mut">Ref Sol:</span>
              <StatusPill status={t.ref_validation?.status || t.stage_statuses?.reference_solution_validation} />
              {t.ref_validation && (
                <span className="mono mut">
                  (before={String(t.ref_validation.before_passed)}, after={String(t.ref_validation.after_passed)})
                </span>
              )}
              <span className="mut">Mutation:</span>
              <StatusPill status={t.stage_statuses?.mutation_testing || (t.mutation ? (t.mutation.passed ? 'PASSED' : 'FAILED') : 'NOT RUN')} />
              <span className="mut">Harbor Pkg:</span>
              <StatusPill status={t.stage_statuses?.harbor_packaging || (t.harbor_package?.structurally_valid ? 'PASSED' : 'NOT RUN')} />
              <span className="mut">NOP:</span>
              <StatusPill status={t.validation?.nop_status} />
              <span className="mut">Oracle:</span>
              <StatusPill status={t.validation?.oracle_status} />
            </div>
          )}

          <Table h={['Req', 'Title', 'Requirement']}>
            {(t.requirements || []).map((r) => (
              <tr key={r.id}>
                <td className="mono">{r.id}</td>
                <td>{r.title || '—'}</td>
                <td>{r.text}</td>
              </tr>
            ))}
          </Table>

          <div className="row">
            {t.passport_md && (
              <button className="btn ghost" onClick={() => toggle(t.id, 'passport')}>
                {openDoc[t.id] === 'passport' ? 'Hide PASSPORT.md' : 'View PASSPORT.md'}
              </button>
            )}
            {t.instruction_md && (
              <button className="btn ghost" onClick={() => toggle(t.id, 'instruction')}>
                {openDoc[t.id] === 'instruction' ? 'Hide instruction.md' : 'View instruction.md'}
              </button>
            )}
          </div>
          {openDoc[t.id] === 'passport' && <pre>{t.passport_md}</pre>}
          {openDoc[t.id] === 'instruction' && <pre>{t.instruction_md}</pre>}
        </section>
      ))}
    </>
  )
}

function Gauntlet({ d }) {
  const reports = d?.mutation_reports || []
  const sampleTasks = (d?.tasks || []).filter((x) => x.gauntlet)

  if (!reports.length && !sampleTasks.length) {
    return (
      <>
        <h2>Mutant Gauntlet</h2>
        <Empty
          what="mutation check reports"
          hint="No mutation check reports found yet (validation_results/*_mutation.json)."
        />
      </>
    )
  }

  if (reports.length) {
    return (
      <>
        <h2>Mutant Gauntlet</h2>
        <Table h={['Feature ID', 'Kill Rate', 'Killed / Evaluated', 'Invalid', 'Oracle Identical', 'Status']}>
          {reports.map((m) => (
            <tr key={m.feature_id}>
              <td className="mono">{m.feature_id}</td>
              <td>{m.kill_rate != null ? `${Math.round(m.kill_rate * 100)}%` : '—'}</td>
              <td>
                {m.killed_mutants} / {m.evaluated_mutants ?? m.total_mutants}
              </td>
              <td>{m.invalid_mutants ?? 0}</td>
              <td>
                <Mark v={m.oracle_check?.identical_results} />
              </td>
              <td>
                <StatusPill status={m.passed ? 'PASSED' : 'FAILED'} />
              </td>
            </tr>
          ))}
        </Table>
        {reports.map((m) => (
          <section className="card" key={m.feature_id}>
            <header>
              <h3>{m.feature_id} · Mutant Execution & Traceability</h3>
              <span className="mono mut">{m.kill_rate_formula || 'killed / evaluated'}</span>
            </header>
            {m.mutant_results?.length > 0 && (
              <Table h={['Mutant', 'Req', 'Type', 'Status', 'Exit', 'Killing Tests']}>
                {m.mutant_results.map((mr) => (
                  <tr key={mr.mutant_id}>
                    <td className="mono">{mr.mutant_id}</td>
                    <td className="mono">{mr.req_id}</td>
                    <td className="mono">{mr.mutation_type}</td>
                    <td>
                      <StatusPill
                        status={mr.status === 'killed' ? 'PASSED' : mr.status === 'invalid' ? 'BLOCKED' : 'FAILED'}
                      />
                    </td>
                    <td>{mr.exit_code}</td>
                    <td className="mono">{(mr.killing_tests || []).join(', ') || '—'}</td>
                  </tr>
                ))}
              </Table>
            )}
            {m.traceability_matrix?.length > 0 && (
              <Table h={Object.keys(m.traceability_matrix[0])}>
                {m.traceability_matrix.map((row, idx) => (
                  <tr key={idx}>
                    {Object.values(row).map((val, j) => (
                      <td key={j} className="mono">
                        {Array.isArray(val) ? val.join(', ') : String(val)}
                      </td>
                    ))}
                  </tr>
                ))}
              </Table>
            )}
          </section>
        ))}
      </>
    )
  }

  return (
    <>
      <h2>Mutant Gauntlet</h2>
      {sampleTasks.map((k) => {
        const g = k.gauntlet
        const r = g.rows.filter((x) => x.killed).length / g.rows.length
        return (
          <section className="card" key={k.id}>
            <header>
              <h3>
                {k.id} · {k.title}
              </h3>
              <span className={'pill ' + (r >= 0.8 ? 'ok' : 'bad')}>
                {Math.round(r * 100)}% killed
              </span>
            </header>
            <div className="bar">
              <i style={{ width: r * 100 + '%' }} />
            </div>
            <Table h={['Requirement', 'Tests', 'Mutant', 'Killed']}>
              {g.rows.map((x) => (
                <tr key={x.req}>
                  <td className="mono">{x.req}</td>
                  <td className="mono">{(x.tests || []).join(', ') || '—'}</td>
                  <td>{x.mutant}</td>
                  <td>
                    <Mark v={x.killed} />
                  </td>
                </tr>
              ))}
            </Table>
            <small className="mut">Flakiness (3 Oracle runs): {g.flaky}</small>
          </section>
        )
      })}
    </>
  )
}

function Validation({ d }) {
  const tasks = d?.tasks || []
  if (!tasks.length) {
    return (
      <>
        <h2>Harbor Validation (NOP & Oracle)</h2>
        <Empty
          what="Harbor validation results"
          hint="No Harbor packaging or validation results recorded yet."
        />
      </>
    )
  }
  return (
    <>
      <h2>Harbor Validation (NOP & Oracle)</h2>
      <Table h={['Task', 'Harbor Pkg', 'NOP Status', 'NOP Reward', 'Oracle Status', 'Oracle Reward', 'Notes / Errors']}>
        {tasks.map((k) => {
          const v = k.validation || {}
          const pkg = k.harbor_package
          const pkgStatus = pkg ? (pkg.structurally_valid ? 'PASSED' : 'FAILED') : k.stage_statuses?.harbor_packaging || 'NOT RUN'
          const notes = [...(v.errors || []), ...(pkg?.error ? [pkg.error] : [])].join(' | ')
          return (
            <tr key={k.id}>
              <td>
                {k.id} · {k.title}
              </td>
              <td>
                <StatusPill status={pkgStatus} />
              </td>
              <td>
                <StatusPill status={v.nop_status} />
              </td>
              <td>{v.nop ?? '—'}</td>
              <td>
                <StatusPill status={v.oracle_status} />
              </td>
              <td>{v.oracle ?? '—'}</td>
              <td className="mono mut">{notes || '—'}</td>
            </tr>
          )
        })}
      </Table>
    </>
  )
}

function Ledger({ d, ledgerStatus, onVerify }) {
  const L = d?.ledger || []
  const ver = d?.ledger_verification
  if (!L.length) {
    return (
      <>
        <h2>Evidence Ledger</h2>
        <Empty what="ledger entries" hint="Ledger is empty (ledger/ledger.jsonl)." />
      </>
    )
  }

  const isOk = ver ? ver.valid : ledgerStatus ? ledgerStatus.length === 0 : null

  return (
    <>
      <h2>Evidence Ledger</h2>
      <div className="row" style={{ marginBottom: 16 }}>
        <button className="btn" onClick={onVerify}>
          Verify Ledger Integrity
        </button>
        {ver ? (
          <span className={ver.valid ? 'ok' : 'bad'}>
            {ver.valid
              ? `Ledger VALID: ${ver.entries_checked} entries verified (head=${ver.head_hash.slice(0, 12)}…)`
              : `Ledger INVALID: ${ver.error}`}
          </span>
        ) : (
          <span className={isOk == null ? '' : isOk ? 'ok' : 'bad'}>
            {isOk == null
              ? 'Not verified'
              : isOk
              ? `All ${L.length} entries verified`
              : `Mismatch at entries: ${ledgerStatus.join(', ')}`}
          </span>
        )}
      </div>

      <Table h={['Index', 'Timestamp', 'Command', 'Exit', 'Prev Hash', 'Hash']}>
        {L.map((e) => (
          <tr key={e.id ?? e.index}>
            <td>{e.index ?? e.id}</td>
            <td className="mono">{e.timestamp || e.ts}</td>
            <td className="mono">{e.command}</td>
            <td>{e.exit_code}</td>
            <td className="mono">{(e.prev_hash || '').slice(0, 12)}…</td>
            <td className="mono">{(e.hash || '').slice(0, 12)}…</td>
          </tr>
        ))}
      </Table>
    </>
  )
}

function CostTiming({ d }) {
  const rows = d?.cost_rows || []
  if (!rows.length) {
    return (
      <>
        <h2>Cost and Timing</h2>
        <Empty
          what="LLM cost entries"
          hint="No LLM cost entries recorded in the ledger yet."
        />
      </>
    )
  }
  return (
    <>
      <h2>Cost and Timing</h2>
      <Table h={['Index', 'Timestamp', 'Command', 'Cumulative Cost (USD)']}>
        {rows.map((r) => (
          <tr key={r.index}>
            <td>{r.index}</td>
            <td className="mono">{r.timestamp}</td>
            <td className="mono">{r.command}</td>
            <td className="mono">${r.cumulative_cost_usd.toFixed(4)}</td>
          </tr>
        ))}
      </Table>
    </>
  )
}

function Reports({ d }) {
  const md = d?.report_md
  const json = d?.report_json
  return (
    <>
      <h2>Reports and Downloads</h2>
      <div className="cards">
        {!SAMPLE ? (
          <>
            <a className="card" href="/api/reports/REPORT.md">
              <b>Download REPORT.md</b>
              <br />
              <small className="mono">/api/reports/REPORT.md</small>
            </a>
            <a className="card" href="/api/reports/report.json">
              <b>Download report.json</b>
              <br />
              <small className="mono">/api/reports/report.json</small>
            </a>
          </>
        ) : (
          <>
            <a className="card" href="/sample/report.md">
              <b>Markdown report</b>
              <br />
              <small className="mono">/sample/report.md</small>
            </a>
            <a className="card" href="/sample/report.json">
              <b>JSON report</b>
              <br />
              <small className="mono">/sample/report.json</small>
            </a>
          </>
        )}
      </div>

      {md ? (
        <section className="card">
          <h3>REPORT.md</h3>
          <pre>{md}</pre>
        </section>
      ) : (
        <Empty what="Markdown report" hint="No Markdown report generated yet (validation_results/REPORT.md)." />
      )}

      {json && (
        <section className="card">
          <h3>report.json</h3>
          <pre>{JSON.stringify(json, null, 2)}</pre>
        </section>
      )}
    </>
  )
}

function UpgradePage({ user, onNavigate }) {
  return (
    <>
      <div className="pf-section-head">
        <h2>ProofForge Plans & Editions</h2>
      </div>
      <section className="card">
        <div className="row" style={{ justifyContent: 'space-between', marginBottom: 12 }}>
          <div>
            <h3>Current Plan: {user?.plan || 'Free (Local Edition)'}</h3>
            <p className="mut" style={{ margin: '4px 0 0', fontSize: 13.5 }}>
              You are running the self-hosted ProofForge pipeline with full local access to AST analysis, gap mining,
              mutation testing, Harbor validation, and the SHA-256 evidence ledger.
            </p>
          </div>
          <span className="pill ok">ACTIVE</span>
        </div>
        <div className="pf-alert info" style={{ marginTop: 12 }}>
          Hosted team billing and paid subscription tiers are not enabled on this local ProofForge server. No
          subscription charge or external checkout is active.
        </div>
        <div className="row" style={{ marginTop: 16 }}>
          <button type="button" className="btn" onClick={() => onNavigate('/overview')}>
            Back to Overview
          </button>
        </div>
      </section>
    </>
  )
}

function PersonalizationPage({ theme, onToggleTheme, sidebarCollapsed, onToggleSidebar }) {
  return (
    <>
      <div className="pf-section-head">
        <h2>Personalization</h2>
      </div>
      <div className="pf-settings-grid">
        <section className="card">
          <h3>Appearance</h3>
          <p className="mut" style={{ margin: '0 0 14px', fontSize: 13 }}>
            Choose your preferred dashboard color theme. Saved locally in your browser.
          </p>
          <div className="row">
            <button
              type="button"
              className={'btn' + (theme === 'dark' ? '' : ' ghost')}
              onClick={() => theme !== 'dark' && onToggleTheme()}
            >
              Dark (#0D0F12)
            </button>
            <button
              type="button"
              className={'btn' + (theme === 'light' ? '' : ' ghost')}
              onClick={() => theme !== 'light' && onToggleTheme()}
            >
              Light
            </button>
          </div>
        </section>

        <section className="card">
          <h3>Sidebar Layout</h3>
          <p className="mut" style={{ margin: '0 0 14px', fontSize: 13 }}>
            Control whether the left navigation rail is expanded or compact on desktop.
          </p>
          <div className="row">
            <button
              type="button"
              className={'btn' + (!sidebarCollapsed ? '' : ' ghost')}
              onClick={() => sidebarCollapsed && onToggleSidebar()}
            >
              Expanded Sidebar
            </button>
            <button
              type="button"
              className={'btn' + (sidebarCollapsed ? '' : ' ghost')}
              onClick={() => !sidebarCollapsed && onToggleSidebar()}
            >
              Compact Icon Rail
            </button>
          </div>
        </section>
      </div>
    </>
  )
}

function HelpPage({ onNavigate }) {
  return (
    <>
      <div className="pf-section-head">
        <h2>Help & Documentation</h2>
      </div>
      <section className="card">
        <h3>Pipeline CLI Reference</h3>
        <p className="mut" style={{ margin: '0 0 10px', fontSize: 13 }}>
          Run the ProofForge pipeline, baseline checks, or ledger verification directly from the workspace root:
        </p>
        <pre>{`python main.py run\npython main.py run --resume --task 1\npython main.py baseline\npython main.py verify-ledger\npython -m pytest -v`}</pre>
      </section>
      <section className="card">
        <h3>Environment & Harbor Prerequisites</h3>
        <p className="mut" style={{ margin: '0 0 10px', fontSize: 13 }}>
          Ensure <code className="mono">.env</code> contains <code className="mono">OPENAI_API_KEY</code> or{' '}
          <code className="mono">GEMINI_API_KEY</code>, Docker is running for Harbor <code className="mono">0.25.x</code>{' '}
          NOP/Oracle validation, and optional <code className="mono">SMTP_*</code> variables are set if password reset
          emails are needed.
        </p>
        <div className="row">
          <button type="button" className="btn ghost" onClick={() => onNavigate('/reports')}>
            View Reports & Downloads
          </button>
          <button type="button" className="btn ghost" onClick={() => onNavigate('/ledger')}>
            Inspect Evidence Ledger
          </button>
        </div>
      </section>
    </>
  )
}

function routeFromLocation() {
  const path = location.pathname.replace(/^\/+|\/+$/g, '')
  if (path) return path
  const hash = location.hash.replace(/^#\/?/, '')
  return hash && hash !== 'landing' ? hash : 'landing'
}

export default function App() {
  const [pageKey, setPageKey] = useState(routeFromLocation)
  const [nextPath, setNextPath] = useState('/overview')
  const [pendingVerifyEmail, setPendingVerifyEmail] = useState('')
  const [pendingEmailConfigured, setPendingEmailConfigured] = useState(true)
  const [user, setUser] = useState(SAMPLE ? { email: 'sample@proofforge.local', name: 'Sample User', plan: 'Free' } : undefined)
  const [data, setData] = useState(null)
  const [ledgerBad, setLedgerBad] = useState(null)
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false)
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false)
  const [theme, setTheme] = useState(() => {
    try {
      return localStorage.getItem('pf-theme') === 'light' ? 'light' : 'dark'
    } catch {
      return 'dark'
    }
  })

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme)
    try {
      localStorage.setItem('pf-theme', theme)
    } catch {
      // ignore storage errors
    }
  }, [theme])

  const toggleTheme = useCallback(() => {
    setTheme((prev) => (prev === 'dark' ? 'light' : 'dark'))
  }, [])

  const navigate = useCallback((to) => {
    const clean = to === '/' ? '/' : `/${to.replace(/^\/+/, '')}`
    const nextKey = clean === '/' ? 'landing' : clean.slice(1)
    if (location.pathname !== clean) {
      history.pushState({}, '', clean + (SAMPLE ? '?sample=1' : ''))
    }
    setPageKey(nextKey)
    setMobileMenuOpen(false)
    window.scrollTo(0, 0)
  }, [])

  const handleNewAnalysis = useCallback(() => {
    navigate('/overview')
    setTimeout(() => {
      const el = document.getElementById('pipeline-control')
      if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' })
      const input = document.getElementById('ov-repo-url')
      if (input) input.focus({ preventScroll: true })
    }, 60)
  }, [navigate])

  const requireLogin = useCallback(
    (returnTo = '/overview') => {
      setNextPath(returnTo)
      navigate('/login')
    },
    [navigate]
  )

  const handleLogout = useCallback(async () => {
    try {
      await fetch('/api/auth/logout', {
        method: 'POST',
        credentials: 'include',
        headers: csrfHeaders(),
      })
    } catch {
      // ignore network errors on logout
    }
    setCsrfToken('')
    setUser(null)
    setData(null)
    navigate('/')
  }, [navigate])

  useEffect(() => {
    if (SAMPLE) return
    fetch('/api/auth/me', { credentials: 'include' })
      .then((r) => (r.ok ? r.json() : { authenticated: false, user: null }))
      .then((res) => {
        setCsrfToken(res.csrf_token || '')
        setUser(res.authenticated ? res.user : null)
      })
      .catch(() => {
        setCsrfToken('')
        setUser(null)
      })
  }, [])

  useEffect(() => {
    if (location.hash) {
      const h = location.hash.replace(/^#\/?/, '')
      if (h && h !== 'landing') {
        history.replaceState({}, '', '/' + h + (SAMPLE ? '?sample=1' : ''))
        setPageKey(h)
      }
    }
    const onPop = () => setPageKey(routeFromLocation())
    addEventListener('popstate', onPop)
    return () => removeEventListener('popstate', onPop)
  }, [])

  const loadData = useCallback(async () => {
    if (SAMPLE) {
      try {
        const res = await fetch('/sample/pipeline.json')
        setData(await res.json())
      } catch {
        setData(null)
      }
      return
    }
    if (!user) {
      setData(null)
      return
    }
    try {
      const res = await fetch('/api/dashboard', { credentials: 'include' })
      if (res.ok) {
        setData(await res.json())
        return
      }
    } catch {
      // fall through
    }
    setData(null)
  }, [user])

  useEffect(() => {
    loadData()
  }, [loadData])

  const handleVerifyLedger = useCallback(async () => {
    if (!SAMPLE) {
      try {
        const res = await fetch('/api/verify-ledger', {
          method: 'POST',
          credentials: 'include',
          headers: csrfHeaders(),
        })
        if (res.ok) {
          const ver = await res.json()
          setData((prev) => (prev ? { ...prev, ledger_verification: ver } : prev))
          return
        }
      } catch {
        // fall through to browser verification
      }
    }
    if (data?.ledger) {
      setLedgerBad(await verifyBrowserLedger(data.ledger))
    }
  }, [data])

  useEffect(() => {
    if (SAMPLE && data?.ledger) {
      verifyBrowserLedger(data.ledger).then(setLedgerBad)
    }
  }, [data])

  const pages = {
    overview: <Overview d={data} ledgerStatus={ledgerBad} onRefresh={loadData} />,
    repo: <RepoAnalysis d={data} />,
    gap: <GapAtlas d={data} />,
    discovery: <Discovery d={data} />,
    tasks: <Tasks d={data} />,
    gauntlet: <Gauntlet d={data} />,
    validation: <Validation d={data} />,
    ledger: <Ledger d={data} ledgerStatus={ledgerBad} onVerify={handleVerifyLedger} />,
    cost: <CostTiming d={data} />,
    reports: <Reports d={data} />,
    profile: (
      <Profile
        user={user}
        data={data}
        onUpdateUser={setUser}
        onLogout={handleLogout}
      />
    ),
    settings: (
      <Profile
        user={user}
        data={data}
        onUpdateUser={setUser}
        onLogout={handleLogout}
      />
    ),
    upgrade: <UpgradePage user={user} onNavigate={navigate} />,
    personalization: (
      <PersonalizationPage
        theme={theme}
        onToggleTheme={toggleTheme}
        sidebarCollapsed={sidebarCollapsed}
        onToggleSidebar={() => setSidebarCollapsed((c) => !c)}
      />
    ),
    help: <HelpPage onNavigate={navigate} />,
  }

  if (pageKey === 'landing') {
    return (
      <>
        <Landing
          data={data}
          user={user}
          onNavigate={(to) => {
            if (!SAMPLE && !user && to !== '/' && to !== '/login') {
              requireLogin(to)
              return
            }
            navigate(to)
          }}
          onRequireLogin={requireLogin}
          onRefresh={loadData}
        />
        {SAMPLE && <div className="sample">SAMPLE DATA — UI preview only</div>}
      </>
    )
  }

  if (pageKey === 'login' || pageKey === 'register') {
    return (
      <Login
        initialMode={pageKey === 'register' ? 'register' : 'login'}
        nextPath={nextPath}
        onLogin={(u) => setUser(u)}
        onNeedsVerification={(em, configured) => {
          setPendingVerifyEmail(em)
          setPendingEmailConfigured(configured)
        }}
        onNavigate={navigate}
      />
    )
  }

  if (pageKey === 'verify-email') {
    return (
      <VerifyEmail
        email={pendingVerifyEmail}
        emailConfigured={pendingEmailConfigured}
        onVerified={(u) => setUser(u)}
        onNavigate={navigate}
      />
    )
  }

  if (pageKey === 'forgot-password') {
    return <ForgotPassword onNavigate={navigate} />
  }

  if (pageKey === 'reset-password') {
    return <ResetPassword onNavigate={navigate} />
  }

  if (!SAMPLE && user === undefined) {
    return (
      <div className="pf-auth-page" style={{ justifyContent: 'center', alignItems: 'center' }}>
        <div className="row">
          <span className="pf-spinner" aria-hidden="true" />
          <span className="mono mut">Checking session…</span>
        </div>
      </div>
    )
  }

  if (!SAMPLE && !user) {
    return (
      <Login
        initialMode="login"
        nextPath={'/' + pageKey}
        onLogin={(u) => setUser(u)}
        onNeedsVerification={(em, configured) => {
          setPendingVerifyEmail(em)
          setPendingEmailConfigured(configured)
        }}
        onNavigate={navigate}
      />
    )
  }

  const extraTitles = {
    settings: 'Settings',
    upgrade: 'Plans & Editions',
    personalization: 'Personalization',
    help: 'Help & Documentation',
  }
  const activeNav = NAV.find(([k]) => k === pageKey)
  const headerTitle = activeNav ? activeNav[1] : extraTitles[pageKey] || NAV[0][1]
  const shellClass =
    'pf-shell' +
    (sidebarCollapsed ? ' is-collapsed' : '') +
    (mobileMenuOpen ? ' is-mobile-open' : '')

  return (
    <div className={shellClass}>
      <Sidebar
        navItems={NAV}
        pageKey={pageKey}
        user={user}
        collapsed={sidebarCollapsed}
        onToggleCollapse={() => setSidebarCollapsed((c) => !c)}
        onNavigate={navigate}
        onNewAnalysis={handleNewAnalysis}
        onLogout={handleLogout}
        onCloseMobile={() => setMobileMenuOpen(false)}
        isSample={SAMPLE}
      />

      <div
        className="pf-backdrop"
        onClick={() => setMobileMenuOpen(false)}
        aria-hidden="true"
      />

      <div className="pf-workspace">
        <Header
          title={headerTitle}
          repo={data?.summary?.repo}
          baseTag={data?.summary?.base_tag}
          user={user}
          theme={theme}
          onToggleTheme={toggleTheme}
          onOpenMobileMenu={() => setMobileMenuOpen(true)}
          onNavigate={navigate}
          onLogout={handleLogout}
          isSample={SAMPLE}
        />

        <main className="pf-main">{pages[pageKey] || pages.overview}</main>
      </div>

      {SAMPLE && <div className="sample">SAMPLE DATA — UI preview only</div>}
    </div>
  )
}
