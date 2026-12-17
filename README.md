# Argus - Trusted Spare-Part Network with Forensic Verification
**Junction 2027 | Problem 2: The Missing Spare Part | Team Agentic Verse**

A factory line stops for one bearing. Argus finds that part in nearby factories, dealers and repair shops in seconds, blocks fraudulent or counterfeit listings, and records every step in a tamper-evident chain that can be produced as court-ready evidence.

**Why "Argus"?** In Greek myth Argus Panoptes was the hundred-eyed watchman who never fully slept. The system does the same for a factory: many eyes across nearby shops to *find* the part, eyes on every seller to *verify* it, and a tamper-evident record to *prove* what happened.

## What it does
1. **Request Agent** reads a plain request (English/Hinglish, "urgent", quantity, part name or number).
2. **Search Agent** fuzzy-matches against a part catalogue with cross-reference aliases (6205 = 6205-2RS = ball bearing 6205) and pulls stock from nearby sellers, even if their records are messy.
3. **Trust Agent** scores each seller (GSTIN validity, Udyam, history, response time) and screens each listing for fraud: price far below/above market median, invalid GSTIN, batch-code format failure, stock photo reused by multiple sellers, brand-new seller.
4. **Dispatch** ranks by match, trust and distance, shows ETA, and places the order.
5. **Forensic ledger**: every event is stored in a SHA-256 hash chain. Altering any past record breaks the chain (demo button "Simulate tampering").
6. **Evidence report** (`/api/evidence/<case>`): printable report with a template certificate under **Section 63, Bharatiya Sakshya Adhiniyam 2023** and draft legal basis (Consumer Protection Act 2019, Sale of Goods Act 1930, BNS s.318).

## Angles
- **Forensic:** digital chain of custody, tamper detection, hash-verified evidence.
- **Law:** BSA 2023 s.63 certificate, GST/GSTIN validation, consumer and sale-of-goods remedies.
- **Fraud:** counterfeit-price anomaly, fake-seller signals, duplicate-image detection.
- **Viksit Bharat:** serves MSMEs in industrial clusters (MIDC Hingna, MIHAN, Butibori), reduces idle capacity and import dependence by surfacing local stock; starts with a handful of factories and scales cluster by cluster.

## Accounts and verification
- **Sign up / Log in** (buyer or seller). Passwords are PBKDF2-hashed; sessions are tokens. A GSTIN that passes verification gives the account a **Verified business** badge.
- **Verify page section**: GSTIN check (format, state code, PAN, check digit, and lookup in the network), Udyam format check, and public re-check of any proof record by case ID.
- **Ordering needs login**; the buyer's email and verified status are written into the tamper-evident ledger.
- Honest note: GSTIN check is offline (format and check digit). A live GST portal and Udyam API lookup is the production step.

## Interactive 3D interface
A realistic scroll-driven solar system in a warm travertine, dark-wood, linen and olive palette. The sun is the factory; five lit, textured planets on elliptical orbits are the industrial clusters (MIDC Hingna, MIHAN, Butibori, Kalmeshwar, Bhandara Rd); moons orbit the planets (olive beacon = verified seller, terracotta = blocked), and dashed caravans carry parts to the sun. The asteroid belt's terracotta rocks are blocked fake listings, and the ringed planet wears a ring of hash blocks that turns red when tampered with. The camera flies between stages as you scroll and keeps diving toward a planet while the Verify and Live demo panels zoom in over it. Drag to spin and +/- to zoom on the first screen. Built with Three.js (loaded from a CDN) and Google Fonts.

## Files
`app.py` (API), `index.html` (3D UI), `requirements.txt`, `Procfile`. Keep them all in one folder.

## Run locally
```
pip install -r requirements.txt
uvicorn app:app --reload      # open http://localhost:8000
```
## Deploy (free): Render / Railway
Build: `pip install -r requirements.txt`  Start: `uvicorn app:app --host 0.0.0.0 --port $PORT`

## Honest notes
- Sellers, stock and prices are **simulated demo data** (26 sellers, 8 part types, 2 planted fraudulent sellers). Real deployment onboards factories via Udyam/GST and a simple stock upload.
- Agents are a deterministic pipeline (fuzzy matching + rules); an LLM layer for OCR of paper registers and voice requests is the planned next step.
- Batch-code check is a demo rule; production uses each brand's verification API/QR.
- "Hours saved" assumes a 48 h manual search baseline; replace with pilot data.

## API
`POST /api/request` | `POST /api/order` | `GET /api/ledger/{case}` | `POST /api/ledger/{case}/tamper` | `GET /api/evidence/{case}` | `GET /api/metrics`

## New features
- Messy stock-note cleaner (`POST /api/parse-stock`), flags unsure lines for a call.
- Voice search (Chrome), downtime cost calculator, simulated dispatch tracking with a demo handover code.
- `GET /health` for uptime monitoring.
- On Render Free, the SQLite file is reset on every spin-down, restart or redeploy.
