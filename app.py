"""ProofForge Streamlit + Plotly dashboard (real data only, with empty states)."""

from __future__ import annotations

import io
import json
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Any

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from src.ledger import read_ledger, verify_ledger

PAGES = (
    "Overview",
    "Repository Analysis",
    "Gap Atlas",
    "Feature Discovery",
    "Generated Tasks",
    "Mutant Gauntlet",
    "Harbor Validation",
    "Evidence Ledger",
    "Cost and Timing",
    "Reports and Downloads",
)


def _load_json(path: Path) -> Any:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def _zip_directory(directory: Path) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for item in sorted(directory.rglob("*")):
            if item.is_file():
                zf.write(item, arcname=item.relative_to(directory.parent).as_posix())
    buf.seek(0)
    return buf.read()


def main() -> None:
    st.set_page_config(page_title="ProofForge Dashboard", layout="wide")
    st.title("ProofForge")
    st.caption("Automated Harbor task generation & validation pipeline for pallets/click")

    page = st.sidebar.radio("Navigation", PAGES)

    ledger_path = Path("ledger") / "ledger.jsonl"
    manifest_path = Path("run_manifest.json")
    baseline_path = Path("validation_results") / "baseline.json"
    ast_index_path = Path("validation_results") / "ast_index.json"
    gaps_path = Path("validation_results") / "gap_evidence.json"
    discovery_path = Path("validation_results") / "discovery.json"
    report_json_path = Path("validation_results") / "report.json"
    report_md_path = Path("validation_results") / "REPORT.md"
    tasks_dir = Path("generated_tasks")
    validation_dir = Path("validation_results")

    entries = read_ledger(ledger_path) if ledger_path.exists() else []
    verification = verify_ledger(ledger_path) if ledger_path.exists() else None
    manifest = _load_json(manifest_path)
    baseline = _load_json(baseline_path)
    report_data = _load_json(report_json_path)

    if page == "Overview":
        st.header("Overview")
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Ledger Entries", verification.entries_checked if verification else 0)
        c2.metric("Ledger Integrity", "VALID" if (verification and verification.valid) else "NOT VERIFIED")
        task_dirs = [p for p in tasks_dir.iterdir() if p.is_dir()] if tasks_dir.exists() else []
        c3.metric("Generated Tasks", len(task_dirs))
        base_tag = (manifest or {}).get("base_tag") or (baseline or {}).get("snapshot", {}).get("tag") or "—"
        c4.metric("Base Tag", base_tag)

        st.subheader("Pipeline Control")
        col_a, col_b = st.columns([1, 1])
        resume_flag = col_a.checkbox("Resume from existing stage outputs (--resume)", value=True)
        skip_cache_flag = col_b.checkbox("Bypass LLM prompt cache (--skip-llm-cache)", value=False)
        if st.button("Start Pipeline"):
            cmd = [sys.executable, "main.py", "run"]
            if resume_flag:
                cmd.append("--resume")
            if skip_cache_flag:
                cmd.append("--skip-llm-cache")
            with st.spinner("Running ProofForge pipeline..."):
                proc = subprocess.run(
                    cmd,
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    timeout=300,
                    check=False,
                )
            if proc.returncode == 0:
                st.success("Pipeline completed successfully.")
            else:
                st.error(f"Pipeline exited with code {proc.returncode}.")
            if proc.stdout or proc.stderr:
                st.code(f"{proc.stdout}\n{proc.stderr}".strip())

        if baseline:
            st.subheader("Baseline Test Run")
            st.json(baseline.get("snapshot", {}))
        else:
            st.info("No baseline test run recorded yet (`validation_results/baseline.json`).")

        if manifest:
            st.subheader("Run Manifest")
            st.json(manifest)
        else:
            st.info("No run manifest populated yet (`run_manifest.json`).")

    elif page == "Repository Analysis":
        st.header("Repository Analysis")
        ast_data = _load_json(ast_index_path)
        if not ast_data:
            st.info("No AST index recorded yet (`validation_results/ast_index.json`).")
        else:
            modules = ast_data.get("modules", [])
            rows = [
                {
                    "module": m["module_name"],
                    "path": m["rel_path"],
                    "classes": len(m.get("classes", [])),
                    "functions": len(m.get("functions", [])),
                    "imports": len(m.get("imports", [])),
                }
                for m in modules
            ]
            df = pd.DataFrame(rows)
            c1, c2, c3 = st.columns(3)
            c1.metric("Modules", len(modules))
            c2.metric("Classes", int(df["classes"].sum()) if not df.empty else 0)
            c3.metric("Functions", int(df["functions"].sum()) if not df.empty else 0)
            if not df.empty:
                fig = px.bar(df.sort_values("classes", ascending=False).head(15), x="module", y=["classes", "functions"], title="Top Modules by AST Symbols")
                st.plotly_chart(fig, use_container_width=True)
                st.dataframe(df, use_container_width=True)

    elif page == "Gap Atlas":
        st.header("Gap Atlas")
        gaps = _load_json(gaps_path)
        if not gaps:
            st.info("No mined gap evidence found yet (`validation_results/gap_evidence.json`).")
        else:
            df = pd.DataFrame(gaps)
            counts = df["evidence_type"].value_counts().reset_index()
            counts.columns = ["evidence_type", "count"]
            fig = px.bar(counts, x="evidence_type", y="count", title="Mined Evidence by Type")
            st.plotly_chart(fig, use_container_width=True)
            st.dataframe(df, use_container_width=True)

    elif page == "Feature Discovery":
        st.header("Feature Discovery")
        discovery = _load_json(discovery_path)
        if not discovery:
            st.info("No feature discovery output found yet (`validation_results/discovery.json`).")
        else:
            c1, c2, c3 = st.columns(3)
            c1.metric("Generated Candidates", discovery.get("total_generated", 0))
            c2.metric("Selected Features", len(discovery.get("selected", [])))
            c3.metric("Categories Covered", len(discovery.get("categories_covered", [])))

            st.subheader("Selected 5 Features")
            st.dataframe(pd.DataFrame(discovery.get("selected", [])), use_container_width=True)

            matrix = discovery.get("similarity_matrix")
            labels = discovery.get("similarity_labels")
            if matrix and labels:
                fig = go.Figure(
                    data=go.Heatmap(z=matrix, x=labels, y=labels, colorscale="Blues", zmin=0, zmax=1)
                )
                fig.update_layout(title="Selected Feature Similarity Matrix")
                st.plotly_chart(fig, use_container_width=True)

            rejected = discovery.get("rejected", [])
            if rejected:
                st.subheader("Rejected Candidates")
                rows = [
                    {
                        "candidate_id": r["candidate"]["candidate_id"],
                        "title": r["candidate"]["title"],
                        "rejection_reason": r["rejection_reason"],
                    }
                    for r in rejected
                ]
                st.dataframe(pd.DataFrame(rows), use_container_width=True)

    elif page == "Generated Tasks":
        st.header("Generated Tasks")
        task_dirs = sorted(p for p in tasks_dir.iterdir() if p.is_dir()) if tasks_dir.exists() else []
        if not task_dirs:
            st.info("No generated task directories found under `generated_tasks/`.")
        else:
            for tdir in task_dirs:
                with st.expander(tdir.name, expanded=False):
                    st.download_button(
                        label=f"Download {tdir.name}.zip",
                        data=_zip_directory(tdir),
                        file_name=f"{tdir.name}.zip",
                        mime="application/zip",
                        key=f"zip_{tdir.name}",
                    )
                    passport = tdir / "PASSPORT.md"
                    inst = tdir / "instruction.md"
                    if passport.exists():
                        st.markdown(passport.read_text(encoding="utf-8"))
                    if inst.exists():
                        st.markdown(inst.read_text(encoding="utf-8"))
                    if not passport.exists() and not inst.exists():
                        st.info(f"No `PASSPORT.md` or `instruction.md` in `{tdir}` yet.")

    elif page == "Mutant Gauntlet":
        st.header("Mutant Gauntlet")
        mut_files = sorted(validation_dir.glob("*_mutation.json")) if validation_dir.exists() else []
        if not mut_files:
            st.info("No mutation check reports found yet (`validation_results/*_mutation.json`).")
        else:
            rows = []
            trace_rows = []
            for mf in mut_files:
                data = _load_json(mf)
                if isinstance(data, dict):
                    rows.append(
                        {
                            "feature_id": data.get("feature_id"),
                            "kill_rate": data.get("kill_rate"),
                            "killed": data.get("killed_mutants"),
                            "total": data.get("total_mutants"),
                            "oracle_identical": data.get("oracle_check", {}).get("identical_results"),
                            "passed": data.get("passed"),
                        }
                    )
                    for tr in data.get("traceability_matrix", []):
                        trace_rows.append({"feature_id": data.get("feature_id"), **tr})
            df = pd.DataFrame(rows)
            fig = px.bar(df, x="feature_id", y="kill_rate", title="Mutant Kill Rate per Feature", range_y=[0, 1])
            st.plotly_chart(fig, use_container_width=True)
            st.dataframe(df, use_container_width=True)
            if trace_rows:
                st.subheader("Requirement-to-Test-to-Mutant Traceability")
                st.dataframe(pd.DataFrame(trace_rows), use_container_width=True)

    elif page == "Harbor Validation":
        st.header("Harbor Validation (NOP & Oracle)")
        tasks = (report_data or {}).get("tasks", [])
        harbor_rows = [
            {
                "task_id": t["task_id"],
                "nop_reward": t["nop_reward"],
                "oracle_reward": t["oracle_reward"],
                "nop_ledger_id": t["nop_ledger_id"],
                "oracle_ledger_id": t["oracle_ledger_id"],
            }
            for t in tasks
            if t.get("nop_reward") is not None or t.get("oracle_reward") is not None
        ]
        if not harbor_rows:
            st.info("No Harbor NOP/Oracle validation results recorded yet.")
        else:
            df = pd.DataFrame(harbor_rows)
            melted = df.melt(
                id_vars=["task_id"],
                value_vars=["nop_reward", "oracle_reward"],
                var_name="agent",
                value_name="reward",
            )
            fig = px.bar(melted, x="task_id", y="reward", color="agent", barmode="group", title="NOP vs Oracle Rewards")
            st.plotly_chart(fig, use_container_width=True)
            st.dataframe(df, use_container_width=True)

    elif page == "Evidence Ledger":
        st.header("Evidence Ledger")
        if st.button("Verify Ledger Integrity"):
            res = verify_ledger(ledger_path)
            if res.valid:
                st.success(f"Ledger VALID: {res.entries_checked} entries verified (head={res.head_hash[:12]}...)")
            else:
                st.error(f"Ledger INVALID: {res.error}")

        if not entries:
            st.info("Ledger is empty (`ledger/ledger.jsonl`).")
        else:
            c1, c2 = st.columns(2)
            c1.metric("Verified Entries", verification.entries_checked if verification else 0)
            c2.metric("Chain Status", "VALID" if (verification and verification.valid) else "INVALID")
            df = pd.DataFrame(
                [
                    {
                        "index": e.index,
                        "timestamp": e.timestamp,
                        "command": e.command,
                        "exit_code": e.exit_code,
                        "log_path": e.log_path,
                        "prev_hash": e.prev_hash[:12] + "...",
                        "hash": e.hash[:12] + "...",
                    }
                    for e in entries
                ]
            )
            st.dataframe(df, use_container_width=True)

    elif page == "Cost and Timing":
        st.header("Cost and Timing")
        cost_rows = [
            {
                "index": e.index,
                "timestamp": e.timestamp,
                "command": e.command,
                "cumulative_cost_usd": float(e.key_results["cost_usd"]),
            }
            for e in entries
            if isinstance((e.key_results or {}).get("cost_usd"), (int, float))
        ]
        if not cost_rows:
            st.info("No LLM cost entries recorded in the ledger yet.")
        else:
            df = pd.DataFrame(cost_rows)
            fig = px.line(df, x="index", y="cumulative_cost_usd", markers=True, title="Cumulative LLM Spend (USD)")
            st.plotly_chart(fig, use_container_width=True)
            st.dataframe(df, use_container_width=True)

    elif page == "Reports and Downloads":
        st.header("Reports and Downloads")
        if report_md_path.exists():
            md_text = report_md_path.read_text(encoding="utf-8")
            st.download_button("Download REPORT.md", data=md_text, file_name="REPORT.md", mime="text/markdown")
            st.subheader("REPORT.md")
            st.markdown(md_text)
        else:
            st.info("No Markdown report generated yet (`validation_results/REPORT.md`).")

        if report_data:
            st.download_button(
                "Download report.json",
                data=json.dumps(report_data, indent=2),
                file_name="report.json",
                mime="application/json",
            )
            st.subheader("report.json")
            st.json(report_data)


if __name__ == "__main__":
    main()
