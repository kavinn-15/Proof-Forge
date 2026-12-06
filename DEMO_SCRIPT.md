# ProofForge Demo Script

## 1. Verify Environment & Integrity
```powershell
python -m compileall -q main.py app.py server.py config.py src tests
python -m pytest -q
python main.py verify-ledger
```
Expected: `61 passed` and `Ledger VALID: 84 entries verified (head=8dc0bbf67714...)`.

## 2. Bootstrap Admin & Start Dashboard
```powershell
python server.py bootstrap-admin
python server.py
npm --prefix frontend run dev
```
Open `http://localhost:5174` (or `http://localhost:5173`).

## 3. Demonstrate Authentication & Security
1. **Unauthenticated API Protection:** Show that `/api/dashboard` returns `401` before sign-in.
2. **Multi-Login Card:** Show Google, Microsoft, Apple OAuth buttons and Email/Password sign-in.
3. **Registration + 6-Digit OTP:** Register a user on `/register` (enforces 12-char mixed password policy) and show the 6-box `/verify-email` screen with countdown and resend cooldown.
4. **Forgot Password:** Walk through `/forgot-password` multi-step recovery.

## 4. Walk Through the ProofForge Workspace
1. **Overview & Pipeline Control:** Inspect repository metadata (`pallets/click`), baseline summary, and start/resume controls.
2. **Repository Analysis & Gap Atlas:** Show AST module breakdown and inheritance-aware gap evidence (`file:line`, `inheritance_analysis`, `confidence`).
3. **Feature Discovery & Generated Tasks:** Inspect the 5×5 similarity matrix, `instruction.md`, `PASSPORT.md`, and ZIP download.
4. **Mutant Gauntlet & Harbor Validation:** Inspect mutant kill rates (`>= 80%`) and NOP (`0.0`) / Oracle (`1.0`) validation records.
5. **Evidence Ledger & Account Menu:** Click **Verify Ledger Integrity**, then open the bottom-left ChatGPT-style account popup to switch themes or sign out.
