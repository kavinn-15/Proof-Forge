# ProofForge frontend (React + Vite)
```
npm install
npm run dev        # http://localhost:5173/?sample=1 previews the UI with SAMPLE data
npm run build
```
Real data: have the pipeline write ONE file, `public/data/pipeline.json` (plus optional `report.json`, `report.md`, `tasks.zip`). Without it every page shows an empty state; nothing is faked.

Shape: `summary{repo,base_commit}`, `gap[{module,density 0-1,evidence[{type,file,line,reason}]}]`, `candidates[{id,title,category,status selected|rejected,reason}]`, `similarity{labels,matrix}`, `tasks[{id,title,category,modules,requirements[{id,text}],passport?,gauntlet{rows[{req,tests,mutant,killed}],flaky},validation{nop,oracle,ledger_id}}]`, `ledger[{id,ts,command,exit_code,prev_hash,hash,...}]`.

Ledger rule (must match ledger.py): `hash = sha256(prev_hash + canonical_json(entry without "hash"))`, canonical = `json.dumps(entry, sort_keys=True, separators=(",",":"), ensure_ascii=False)`, prev_hash is "" for the first entry; avoid floats in entries. The browser check is a convenience; `python main.py verify-ledger` stays authoritative.
