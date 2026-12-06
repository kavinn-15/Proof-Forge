import { useEffect, useState } from 'react'
import { csrfHeaders } from './authSession'
import Particles from './Particles'
import { validateRepoFields } from './repoValidation'
import './landing.css'

export default function Landing({ data, user, onNavigate, onRequireLogin, onRefresh }) {
  const defaultUrl = data?.summary?.repo_url || 'https://github.com/pallets/click.git'
  const defaultRef = data?.summary?.base_tag || '8.5.1'

  const [repoUrl, setRepoUrl] = useState(defaultUrl)
  const [ref, setRef] = useState(defaultRef)
  const [fieldErrors, setFieldErrors] = useState({})
  const [submitting, setSubmitting] = useState(false)
  const [jobState, setJobState] = useState(null)
  const [generalError, setGeneralError] = useState(null)

  useEffect(() => {
    if (data?.summary?.repo_url) setRepoUrl((prev) => prev || data.summary.repo_url)
    if (data?.summary?.base_tag) setRef((prev) => prev || data.summary.base_tag)
  }, [data])

  const go = (path) => (e) => {
    if (onNavigate) {
      e.preventDefault()
      onNavigate(path)
    }
  }

  const tasks = data?.tasks || []
  const ledgerCount = data?.ledger_verification?.entries_checked ?? data?.ledger?.length ?? 0
  const ledgerValid = data?.ledger_verification?.valid
  const baselinePassed = data?.baseline?.baseline?.passed
  const baselineCount = data?.baseline?.baseline?.summary?.passed
  const harborPassed = tasks.filter(
    (t) => t.validation?.nop === 0 && t.validation?.oracle === 1
  ).length

  const handleSubmit = async (e) => {
    e.preventDefault()
    setGeneralError(null)
    const errs = validateRepoFields(repoUrl, ref)
    setFieldErrors(errs)
    if (Object.keys(errs).length > 0) return

    if (!user && onRequireLogin) {
      onRequireLogin('/')
      return
    }

    setSubmitting(true)
    try {
      const res = await fetch('/api/pipeline/run', {
        method: 'POST',
        credentials: 'include',
        headers: csrfHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({
          repo_url: repoUrl.trim(),
          ref: ref.trim() || null,
          resume: true,
        }),
      })
      const payload = await res.json().catch(() => ({}))
      if (res.status === 401 && onRequireLogin) {
        setSubmitting(false)
        onRequireLogin('/')
        return
      }
      if (!res.ok) {
        if (payload.field) {
          setFieldErrors({ [payload.field]: payload.error || 'Invalid input.' })
        } else {
          setGeneralError(payload.error || 'Could not start analysis.')
        }
        setSubmitting(false)
        return
      }

      setJobState({
        running: true,
        job_id: payload.job_id,
        repo_url: payload.repo_url,
        ref: payload.ref,
        pipeline_stages: data?.pipeline_stages || {},
      })

      const poll = async () => {
        try {
          const sRes = await fetch('/api/pipeline/status', { credentials: 'include' })
          const sData = await sRes.json()
          setJobState(sData)
          if (sData.running) {
            setTimeout(poll, 2000)
            return
          }
          setSubmitting(false)
          if (onRefresh) onRefresh()
        } catch {
          setSubmitting(false)
          setGeneralError('Lost connection while checking pipeline status.')
        }
      }
      setTimeout(poll, 1500)
    } catch {
      setSubmitting(false)
      setGeneralError('Unable to reach the ProofForge backend API.')
    }
  }

  const stageEntries = Object.entries(jobState?.pipeline_stages || {})

  return (
    <div className="lp">
      <Particles
        className="lp-fx"
        count={150}
        speed={0.85}
        linkDist={125}
        linkAlpha={0.26}
        mouseDist={150}
        mouseForce={2.4}
        mixedSize
      />
      <header className="lp-nav">
        <a className="lp-brand" href="/" onClick={go('/')}>
          PROOF<span>FORGE</span>
        </a>
        <div className="lp-links">
          <a
            href="#lp-pipeline"
            onClick={(e) => {
              e.preventDefault()
              document.getElementById('lp-pipeline')?.scrollIntoView({ behavior: 'smooth' })
            }}
          >
            Pipeline
          </a>
          <a
            href="#lp-proof"
            onClick={(e) => {
              e.preventDefault()
              document.getElementById('lp-proof')?.scrollIntoView({ behavior: 'smooth' })
            }}
          >
            Verification
          </a>
          <a href="/tasks" onClick={go('/tasks')}>
            Tasks
          </a>
          {!user ? (
            <a className="lp-btn" href="/login" onClick={go('/login')}>
              Sign In →
            </a>
          ) : (
            <a className="lp-btn" href="/overview" onClick={go('/overview')}>
              Open Dashboard →
            </a>
          )}
        </div>
      </header>

      <section className="lp-sec">
        <div className="lp-hero-grid">
          <div>
            <p className="lp-eyebrow">Automated Harbor Task Generation &amp; Validation</p>
            <h1 className="lp-h1">
              Every coding task
              <br />
              ships its proof.
            </h1>
            <p className="lp-lead">
              Point ProofForge at a GitHub repository to mine real AST gaps, compile Harbor-ready
              challenges, kill mutants, and record every container run in a SHA-256 ledger.
            </p>

            <form className="lp-form" onSubmit={handleSubmit} noValidate>
              <div className="lp-form-grid">
                <div className="lp-field">
                  <label htmlFor="lp-repo-url">GitHub Repository URL *</label>
                  <input
                    id="lp-repo-url"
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
                  <label htmlFor="lp-ref">Branch, Tag, or Commit</label>
                  <input
                    id="lp-ref"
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

              <div className="lp-actions" style={{ marginTop: 14 }}>
                <button className="lp-btn" type="submit" disabled={submitting}>
                  {submitting ? 'Starting Analysis…' : user ? 'Start Analysis' : 'Sign In to Start Analysis'}
                </button>
                <a className="lp-btn ghost" href="/overview" onClick={go('/overview')}>
                  Open Dashboard
                </a>
                <a className="lp-btn ghost" href="/tasks" onClick={go('/tasks')}>
                  Inspect {tasks.length || 5} Tasks
                </a>
              </div>

              {generalError && (
                <div className="lp-status-box">
                  <span className="lp-err">{generalError}</span>
                </div>
              )}

              {jobState && (
                <div className="lp-status-box">
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                    <span>
                      Job <code className="mono">{jobState.job_id}</code> ·{' '}
                      <span className="mono">{jobState.repo_url}</span>
                      {jobState.ref ? ` (${jobState.ref})` : ''}
                    </span>
                    <span className={'pill ' + (jobState.running ? 'blocked' : jobState.returncode === 0 ? 'ok' : 'bad')}>
                      {jobState.running ? 'RUNNING' : jobState.returncode === 0 ? 'COMPLETED' : 'FAILED'}
                    </span>
                  </div>
                  {jobState.error && <div className="lp-err" style={{ marginTop: 8 }}>{jobState.error}</div>}
                  {stageEntries.length > 0 && (
                    <div style={{ marginTop: 10, display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                      {stageEntries.map(([name, st]) => (
                        <span
                          key={name}
                          className={
                            'pill ' +
                            (st === 'PASSED' ? 'ok' : st === 'FAILED' ? 'bad' : st === 'BLOCKED' ? 'blocked' : 'notrun')
                          }
                        >
                          {name.replace(/_/g, ' ')}: {st}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </form>
          </div>

          <div className="app-frame">
            <div className="app-frame-bar">
              <span className="mono">task_1 · src/click/exceptions.py</span>
              <span className="pill ok">NOP 0.0 → Oracle 1.0</span>
            </div>
            <div className="app-frame-body">
              <div className="diff-line diff-ctx">@@ UsageError.__init__ &amp; format_message @@</div>
              <div className="diff-line diff-add">+    sections: cabc.Sequence[tuple[str, str]] | None = None,</div>
              <div className="diff-line diff-add">+    def format_message(self) -&gt; str:</div>
              <div className="diff-line diff-add">+        parts = [super().format_message()]</div>
              <div className="diff-line diff-add">+        for title, body in self.sections: ...</div>
              <div className="diff-line diff-del">-    # Mutant cand-ev-1-mut-1: return None  →  KILLED (exit 1)</div>
              <div style={{ marginTop: 14, display: 'flex', gap: 10, flexWrap: 'wrap' }}>
                <span className="pill ok">Ref Sol: PASSED</span>
                <span className="pill ok">Mutants: 100%</span>
                <span className="pill ok">Harbor: PASSED</span>
              </div>
            </div>
          </div>
        </div>
      </section>

      <section className="lp-sec" id="lp-pipeline">
        <p className="lp-eyebrow">End-to-End Architecture</p>
        <h2 className="lp-h2">From repository AST to verified container.</h2>
        <p className="lp-sub">
          Twelve deterministic stages convert raw source gaps into isolated Docker tasks with
          zero-leakage instructions and tamper-evident provenance.
        </p>

        <div className="lp-pipeline">
          <div className="lp-node">
            <small>01 · Baseline</small>
            <b>Repo &amp; Docker</b>
            <span>Checks out the target repository and verifies the upstream pytest suite.</span>
          </div>
          <div className="lp-node">
            <small>02 · Discovery</small>
            <b>Gap Atlas</b>
            <span>Mines sibling asymmetries, TODOs, and xfails into 5 distinct task specs.</span>
          </div>
          <div className="lp-node">
            <small>03 · Ref Validation</small>
            <b>Fail → Pass</b>
            <span>Confirms tests fail on unmodified code and pass with solution.patch.</span>
          </div>
          <div className="lp-node">
            <small>04 · Gauntlet</small>
            <b>Mutation Gate</b>
            <span>Applies requirement-linked mutants and checks 3x Oracle determinism.</span>
          </div>
          <div className="lp-node">
            <small>05 · Harbor</small>
            <b>NOP &amp; Oracle</b>
            <span>Evaluates packaged tasks in Harbor 0.25.0 containers (0.0 vs 1.0).</span>
          </div>
          <div className="lp-node">
            <small>06 · Ledger</small>
            <b>SHA-256 Chain</b>
            <span>Appends every command, exit code, and reward to an auditable JSONL log.</span>
          </div>
        </div>
      </section>

      <section className="lp-sec" id="lp-proof">
        <p className="lp-eyebrow">Live Verification Snapshot</p>
        <h2 className="lp-h2">Real execution. No fabricated rewards.</h2>
        <p className="lp-sub">
          Every number below is read directly from the Flask backend, Docker baseline, Harbor
          containers, and the SHA-256 evidence ledger.
        </p>

        <div className="lp-proof-grid">
          <div className="lp-metric">
            <small>Baseline Pytest (Docker)</small>
            <strong>{baselineCount ? `${baselineCount} passed` : baselinePassed ? 'PASSED' : '—'}</strong>
          </div>
          <div className="lp-metric">
            <small>Harbor NOP / Oracle</small>
            <strong>{tasks.length ? `${harborPassed}/${tasks.length} passed` : '—'}</strong>
          </div>
          <div className="lp-metric">
            <small>Evidence Ledger</small>
            <strong>{ledgerCount ? `${ledgerCount} entries` : '—'}</strong>
          </div>
          <div className="lp-metric">
            <small>Chain Integrity</small>
            <strong>{ledgerValid === true ? 'VALID' : ledgerValid === false ? 'INVALID' : '—'}</strong>
          </div>
        </div>

        <div className="lp-actions">
          <a className="lp-btn" href="/overview" onClick={go('/overview')}>
            Explore Full Dashboard →
          </a>
          <a className="lp-btn ghost" href="/ledger" onClick={go('/ledger')}>
            Verify Ledger Chain
          </a>
          <a className="lp-btn ghost" href="/reports" onClick={go('/reports')}>
            Download Reports
          </a>
        </div>
      </section>

      <footer className="lp-footer">
        <span>ProofForge · Automated Harbor Task Generation &amp; Validation</span>
        <span className="mono">{data?.summary?.repo || 'pallets/click'} · Harbor 0.25.0 · React + Vite + Flask</span>
      </footer>
    </div>
  )
}
