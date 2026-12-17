"""Argus - trusted spare-part network with forensic verification (Junction 2027, Problem 2)."""
import hashlib, html, json, os, random, re, secrets, sqlite3, statistics, string, time
import urllib.error, urllib.request
import threading
from fastapi import FastAPI, HTTPException, Header
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel
from rapidfuzz import fuzz

DB = os.environ.get("DB_PATH", "argus.db")
app = FastAPI(title="Argus")
GST_RE = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
BATCH_RE = re.compile(r"^[A-Z]{2}\d{5}$")  # demo rule: real brand batch-code checks plug in here
UDYAM_RE = re.compile(r"^UDYAM-[A-Z]{2}-\d{2}-\d{7}$")
A36 = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
def gst_cd(b14): return A36[(36 - sum((lambda v: v // 36 + v % 36)(A36.index(ch) * (1 + i % 2)) for i, ch in enumerate(b14)) % 36) % 36]
MANUAL_HOURS = 48  # assumed baseline: days of phone calls to find a part (stated in README)

# part -> (aliases / cross-references, brand, base price INR)
CATALOG = {
    "6205 deep groove bearing": (["6205", "6205-2rs", "6205 zz", "ball bearing 6205", "bearing"], "SKF", 320),
    "inductive proximity sensor": (["proximity sensor", "lj12a3", "pnp sensor", "npn sensor", "inductive sensor", "sensor"], "Autonics", 650),
    "v-belt b52": (["b52 belt", "v belt", "vbelt", "belt b52", "belt"], "Gates", 280),
    "solenoid valve 24v": (["solenoid valve", "24v valve", "pneumatic valve", "valve"], "Festo", 1450),
    "contactor 32a": (["32a contactor", "contactor", "power contactor", "lc1d32"], "Schneider", 1900),
    "hydraulic seal kit": (["seal kit", "cylinder seal", "oil seal kit", "hydraulic seal"], "Parker", 980),
    "timing belt htd 5m": (["htd belt", "htd 5m", "timing belt", "5m belt"], "Gates", 540),
    "plc relay 24v": (["relay 24v", "plc relay", "control relay", "relay"], "Omron", 410),
}
PARTS = list(CATALOG)

def db():
    c = sqlite3.connect(DB); c.row_factory = sqlite3.Row; return c

def seed(c):
    c.executescript("""
    DROP TABLE IF EXISTS sellers; DROP TABLE IF EXISTS stock; DROP TABLE IF EXISTS ledger; DROP TABLE IF EXISTS cases;
    CREATE TABLE sellers(id INTEGER PRIMARY KEY, name, kind, area, km REAL, gstin, udyam INT, years REAL, fulfilled INT, resp_min INT);
    CREATE TABLE stock(id INTEGER PRIMARY KEY, seller_id INT, part, price REAL, qty INT, batch, image_hash);
    CREATE TABLE ledger(id INTEGER PRIMARY KEY, case_id, ts REAL, event, payload, prev_hash, hash);
    CREATE TABLE cases(case_id PRIMARY KEY, created REAL, query, ordered_stock INT);""")
    r = random.Random(7)
    names = ["Vidarbha Bearings", "Nagpur Industrial Supplies", "Hingna Auto Components", "Butibori Tools & Spares",
             "Orange City Hydraulics", "MIHAN Precision Works", "Kalmeshwar Engg", "Sitabuldi Bearing House",
             "Ambazari Pneumatics", "Wardha Rd Electricals", "Central India Seals", "Maharaj Bagh Motors",
             "Bhandara Rd Automation", "Vayusena Spares", "Nandanvan Repairs", "Cotton Market Traders",
             "Khapri Fasteners", "Mankapur Gears", "Zingabai Fluid Power", "Kamptee Rd Drives",
             "Hingna Repair Hub", "Trimurti Sensors", "Shivaji Electricals", "Dharampeth Tool Mart"]
    areas = ["MIDC Hingna", "MIHAN", "Butibori", "Kalmeshwar", "Bhandara Rd"]
    ids = []
    for n in names:
        gst = "27" + "".join(r.choices(string.ascii_uppercase, k=5)) + str(r.randint(1000, 9999)) + r.choice(string.ascii_uppercase) + "1Z"
        gst += gst_cd(gst)
        cur = c.execute("INSERT INTO sellers(name,kind,area,km,gstin,udyam,years,fulfilled,resp_min) VALUES(?,?,?,?,?,?,?,?,?)",
                        (n, r.choice(["factory", "dealer", "repair"]), r.choice(areas), round(r.uniform(2, 38), 1), gst,
                         int(r.random() < .8), round(r.uniform(1, 15), 1), r.randint(15, 400), r.randint(5, 60)))
        ids.append(cur.lastrowid)
    # two fraudulent sellers: invalid GSTIN, brand new, below-market prices, reused stock photo
    fakes = []
    for n, km in [("QuickParts Express (new)", 4.0), ("Genuine SKF Wholesale", 6.5)]:
        cur = c.execute("INSERT INTO sellers(name,kind,area,km,gstin,udyam,years,fulfilled,resp_min) VALUES(?,?,?,?,?,?,?,?,?)",
                        (n, "dealer", "MIDC Hingna", km, "27FAKE12345X", 0, 0.1, 0, 2))
        fakes.append(cur.lastrowid)
    def add(sid, part, price, img, batch=None):
        batch = batch or "".join(r.choices(string.ascii_uppercase, k=2)) + str(r.randint(10000, 99999))
        c.execute("INSERT INTO stock(seller_id,part,price,qty,batch,image_hash) VALUES(?,?,?,?,?,?)", (sid, part, price, r.randint(2, 40), batch, img))
    for sid in ids:
        for p in r.sample(PARTS, r.randint(3, 5)):
            add(sid, p, round(CATALOG[p][2] * r.uniform(.88, 1.18), 0), f"img_{sid}_{p[:4]}")
    for p in PARTS:  # guarantee every part has >= 4 genuine sellers
        have = {x[0] for x in c.execute("SELECT seller_id FROM stock WHERE part=?", (p,))}
        for sid in [s for s in ids if s not in have][:max(0, 4 - len(have))]:
            add(sid, p, round(CATALOG[p][2] * r.uniform(.9, 1.15), 0), f"img_{sid}_{p[:4]}")
    for sid in fakes:
        for p in PARTS[:3]:
            add(sid, p, round(CATALOG[p][2] * .38, 0), "img_STOCKPHOTO_01", "XX-000")
    c.commit()

@app.on_event("startup")
def startup():
    c = db()
    c.executescript("""CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, name, email UNIQUE, pw, salt, role, company, gstin, udyam, vstatus, created REAL);
    CREATE TABLE IF NOT EXISTS sessions(token PRIMARY KEY, user_id INT, exp REAL);""")
    if not c.execute("SELECT name FROM sqlite_master WHERE name='sellers'").fetchone(): seed(c)

# ---------- Forensic ledger: SHA-256 hash chain per case ----------
def h(prev, ts, event, payload): return hashlib.sha256(f"{prev}|{ts}|{event}|{payload}".encode()).hexdigest()

def log(c, case_id, event, data):
    last = c.execute("SELECT hash FROM ledger WHERE case_id=? ORDER BY id DESC LIMIT 1", (case_id,)).fetchone()
    prev, ts, payload = (last["hash"] if last else "GENESIS"), time.time(), json.dumps(data, sort_keys=True)
    c.execute("INSERT INTO ledger(case_id,ts,event,payload,prev_hash,hash) VALUES(?,?,?,?,?,?)", (case_id, ts, event, payload, prev, h(prev, ts, event, payload)))
    c.commit()

def verify(c, case_id):
    rows = c.execute("SELECT * FROM ledger WHERE case_id=? ORDER BY id", (case_id,)).fetchall()
    prev = "GENESIS"
    for i, x in enumerate(rows):
        if x["prev_hash"] != prev or x["hash"] != h(prev, x["ts"], x["event"], x["payload"]):
            return {"valid": False, "broken_at": i + 1, "events": len(rows)}
        prev = x["hash"]
    return {"valid": True, "broken_at": None, "events": len(rows)}

# ---------- Agents ----------
def trust_score(s):
    sc = 40 * bool(GST_RE.match(s["gstin"])) + 15 * s["udyam"] + min(25, s["fulfilled"] / 8) + max(0, 10 - s["resp_min"] / 6) + min(10, s["years"] * 2)
    return round(min(100, sc))

def request_agent(text):
    q = text.lower()
    m = re.search(r"(\d+)\s*(pcs|nos|units|piece|pieces)", q)
    urgent = bool(re.search(r"urgent|line down|emergency|turant|jaldi|stopped|breakdown|ruk", q))
    scored = sorted(((max(fuzz.partial_ratio(a, q) for a in [p] + CATALOG[p][0] if len(a) >= 4), p) for p in PARTS), reverse=True)
    hits = [(s, p) for s, p in scored if s >= 80][:2]
    if any(n != "6205" for n in re.findall(r"\b6[023]\d\d\b", q)): hits = [(x, p) for x, p in hits if "bearing" not in p]
    return {"qty": int(m.group(1)) if m else 1, "urgent": urgent, "parts": [p for _, p in hits], "conf": hits[0][0] if hits else 0}

def fraud_agent(c, row, s, median):
    f = []
    if not GST_RE.match(s["gstin"]): f.append(("high", "GSTIN format invalid"))
    if row["price"] < .6 * median: f.append(("high", f"Price Rs{row['price']:.0f} is {100 - row['price'] / median * 100:.0f}% below market median Rs{median:.0f} (counterfeit risk)"))
    elif row["price"] > 1.5 * median: f.append(("medium", "Price far above market median (possible gouging)"))
    if not BATCH_RE.match(row["batch"]): f.append(("high", f"Batch code '{row['batch']}' fails brand format check"))
    if c.execute("SELECT COUNT(DISTINCT seller_id) n FROM stock WHERE image_hash=?", (row["image_hash"],)).fetchone()["n"] > 1: f.append(("high", "Same product photo reused across sellers"))
    if s["years"] < 1 and s["fulfilled"] == 0: f.append(("medium", "New seller with no fulfilled orders"))
    if not s["udyam"]: f.append(("medium", "No Udyam registration on file"))
    return f

class Req(BaseModel): text: str
class Order(BaseModel): case_id: str; stock_id: int

# ---------- Accounts and verification ----------
def gst_check(g):
    g = (g or "").strip().upper(); fmt = bool(GST_RE.match(g)); ck = [("Format: 15 characters in the GSTIN pattern", fmt)]
    if fmt:
        st = int(g[:2]); ck += [("State code is valid", 1 <= st <= 38 or st in (97, 99)), ("PAN is embedded correctly", bool(re.match(r"^[A-Z]{5}\d{4}[A-Z]$", g[2:12]))), ("Check digit matches", g[14] == gst_cd(g[:14]))]
    ok = all(x[1] for x in ck); c = db(); s = c.execute("SELECT * FROM sellers WHERE gstin=?", (g,)).fetchone()
    net = {"seller": s["name"], "trust": trust_score(s), "years": s["years"], "fulfilled": s["fulfilled"]} if s else None
    return {"gstin": g, "valid": ok, "checks": ck, "network": net,
            "unverified": ok, "verdict": ("Format and check digit pass. Registration NOT confirmed with the GST portal" + (f". Registered seller in Argus: {s['name']}, trust {trust_score(s)}/100." if s else ". Not yet a Argus seller.")) if ok else "Do not trust: this GSTIN fails verification."}

# ---------- Live registry lookup (gstinapi.in). Key lives in the GSTIN_API_KEY env var, never in code ----------
CACHE = {}
def live(path):
    key = os.environ.get("GSTIN_API_KEY")
    if not key: return None, None
    if path in CACHE and time.time() - CACHE[path][0] < 86400: return CACHE[path][1]
    try:
        q = urllib.request.Request("https://www.gstinapi.in/v1/" + path, headers={"x-api-key": key, "User-Agent": "Argus/1.0"})
        with urllib.request.urlopen(q, timeout=15) as r: d = json.load(r)
        out = (200, d.get("data") or d)
    except urllib.error.HTTPError as e: out = (e.code, None)
    except Exception: return 0, None
    if out[0] in (200, 404): CACHE[path] = (time.time(), out)
    return out

def apply_live(res, path, kind):
    code, d = live(path)
    if code is None: return res
    if code == 200 and d.get("found") is not False:
        p = d.get("profile") or d
        name = p.get("enterprise_name") or p.get("legal_name")
        if name:
            status = p.get("status") or p.get("enterprise_type") or ""
            ok = kind == "udyam" or status == "Active"
            res.update(valid=ok, unverified=False, verdict=f"LIVE CHECK: registered to {name} ({status}).")
            res["checks"] = list(res["checks"]) + [("Found in live registry", True)]
    elif code in (200, 404):
        res.update(valid=False, unverified=False, verdict="LIVE CHECK: the lookup service found no registration for this number. Confirm on the official portal.")
        res["checks"] = list(res["checks"]) + [("Found in live registry", False)]
    else:
        res["verdict"] += " (Live lookup unavailable right now.)"
    return res

@app.get("/api/verify/gstin/{g}")
def v_gstin(g: str):
    res = gst_check(g)
    return apply_live(res, "gstin/" + res["gstin"], "gstin") if res["valid"] else res

@app.get("/api/verify/udyam/{u}")
def v_udyam(u: str):
    u = u.strip().upper(); fmt = bool(UDYAM_RE.match(u))
    states = "AN AP AR AS BR CG CH DL DN GA GJ HP HR JH JK KA KL LA LD MH ML MN MP MZ NL OD PB PY RJ SK TN TR TS UK UP WB".split()
    st = fmt and u[6:8] in states; ok = bool(st)
    res = {"udyam": u, "valid": False, "unverified": ok, "checks": [("Format UDYAM-XX-00-0000000", fmt), ("State code exists", st)],
            "verdict": "NOT VERIFIED: the format looks right, but Argus cannot tell whether this number is registered. Check it on the official Udyam portal." if ok else "Not a valid Udyam number."}
    return apply_live(res, "udyam/" + u, "udyam") if ok else res

class Signup(BaseModel): name: str; email: str; password: str; role: str = "buyer"; company: str = ""; gstin: str = ""; udyam: str = ""
class Login(BaseModel): email: str; password: str
def hp(pw, salt): return hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), 120000).hex()
def user_of(c, auth):
    return c.execute("SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=? AND s.exp>?", ((auth or "").replace("Bearer ", ""), time.time())).fetchone()
def pub(u): return {k: u[k] for k in ("id", "name", "email", "role", "company", "gstin", "udyam", "vstatus")}
def session(c, u):
    t = secrets.token_hex(24); c.execute("INSERT INTO sessions VALUES(?,?,?)", (t, u["id"], time.time() + 7 * 86400)); c.commit()
    return {"token": t, "user": pub(u)}
def make_user(c, d):
    salt = secrets.token_hex(8); gs = d.gstin.strip().upper()
    vs = "verified" if gs and gst_check(gs)["valid"] else "unverified"
    c.execute("INSERT INTO users(name,email,pw,salt,role,company,gstin,udyam,vstatus,created) VALUES(?,?,?,?,?,?,?,?,?,?)",
              (d.name.strip(), d.email.strip().lower(), hp(d.password, salt), salt, d.role if d.role in ("buyer", "seller") else "buyer", d.company.strip(), gs, d.udyam.strip().upper(), vs, time.time())); c.commit()
    return c.execute("SELECT * FROM users WHERE email=?", (d.email.strip().lower(),)).fetchone()

@app.post("/api/signup")
def signup(d: Signup):
    c = db()
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", d.email): raise HTTPException(400, "Enter a valid email address")
    if len(d.password) < 6: raise HTTPException(400, "Password needs at least 6 characters")
    if not d.name.strip(): raise HTTPException(400, "Enter your name")
    if d.gstin.strip() and not gst_check(d.gstin)["valid"]: raise HTTPException(400, "This GSTIN failed verification. Fix it or leave it empty to sign up unverified")
    if c.execute("SELECT 1 FROM users WHERE email=?", (d.email.strip().lower(),)).fetchone(): raise HTTPException(409, "This email already has an account. Log in instead")
    return session(c, make_user(c, d))

@app.post("/api/login")
def login(d: Login):
    c = db(); u = c.execute("SELECT * FROM users WHERE email=?", (d.email.strip().lower(),)).fetchone()
    if not u or not secrets.compare_digest(u["pw"], hp(d.password, u["salt"])): raise HTTPException(401, "Email or password is wrong")
    return session(c, u)

@app.post("/api/demo")
def demo():
    c = db(); u = c.execute("SELECT * FROM users WHERE email='demo@argus.in'").fetchone()
    if not u: u = make_user(c, Signup(name="Demo Buyer", email="demo@argus.in", password=secrets.token_hex(8), company="Demo Works Pvt Ltd", gstin="27AAPFU0939F1ZV"))
    return session(c, u)

@app.get("/api/me")
def me(authorization: str = Header(None)):
    u = user_of(db(), authorization)
    if not u: raise HTTPException(401, "Not logged in")
    return pub(u)

@app.post("/api/logout")
def logout(authorization: str = Header(None)):
    c = db(); c.execute("DELETE FROM sessions WHERE token=?", ((authorization or "").replace("Bearer ", ""),)); c.commit(); return {"ok": True}

# ---------- Messy stock notes ----------
FIX = [("brg","bearing"),("bering","bearing"),("sol valve","solenoid valve"),("prox.","proximity"),("b-52","b52"),("vdc","v"),("24 v","24v")]
QTY = re.compile(r"(?:\bx\s*(\d+)\b|\((\d+)\)|\b(\d+)\s*(?:pcs|nos|no\b|units?)\.?|\.{2,}\s*(\d+))")
def clean_line(line):
    t = line.lower()
    for a, b in FIX: t = t.replace(a, b)
    m = QTY.search(t); qty = int(next(g for g in m.groups() if g)) if m else None
    t = QTY.sub(" ", t)
    score, part = max((fuzz.partial_ratio(a, t), p) for p in PARTS for a in [p] + CATALOG[p][0] if len(a) >= 4)
    if score < 80: part = None
    other = [n for n in re.findall(r"\b6[023]\d\d\b", t) if n != "6205"]
    if other: part, status = f"bearing {other[0]}", "Not in catalogue, call to confirm"
    elif not part: status = "Unclear, call to confirm"
    else: status = "Ready" if qty else "Quantity missing"
    return {"raw": line.strip(), "part": part or "-", "qty": qty, "status": status}

class Notes(BaseModel): text: str
@app.post("/api/parse-stock")
def parse_stock(n: Notes): return [clean_line(l) for l in n.text[:3000].splitlines() if l.strip()][:50]

@app.api_route("/health", methods=["GET", "HEAD"])
def health(): return {"ok": True}

# Keep-alive for Render Free: a free service sleeps after 15 min without inbound traffic.
# While awake, the app pings its own public URL every 8 min so it never goes idle.
# (This cannot wake a service that is already asleep; use UptimeRobot for that. Set KEEPALIVE=0 to disable.)
def _keepalive():
    url = os.environ.get("RENDER_EXTERNAL_URL")
    if not url or os.environ.get("KEEPALIVE") == "0": return
    def loop():
        time.sleep(60)
        while True:
            try: urllib.request.urlopen(url.rstrip("/") + "/health", timeout=20).read()
            except Exception: pass
            time.sleep(480)
    threading.Thread(target=loop, daemon=True).start()
@app.on_event("startup")
def _start_keepalive(): _keepalive()

@app.post("/api/request")
def request(req: Req):
    c = db(); case_id = "AR-" + hashlib.sha1(f"{time.time()}{req.text}".encode()).hexdigest()[:8].upper()
    c.execute("INSERT INTO cases VALUES(?,?,?,NULL)", (case_id, time.time(), req.text))
    parsed = request_agent(req.text); log(c, case_id, "REQUEST_PARSED", {"text": req.text, **parsed})
    results, flagged = [], 0
    for part in parsed["parts"]:
        rows = c.execute("SELECT st.*, s.name sname, s.kind, s.area, s.km, s.gstin, s.udyam, s.years, s.fulfilled, s.resp_min FROM stock st JOIN sellers s ON s.id=st.seller_id WHERE st.part=?", (part,)).fetchall()
        med = statistics.median(r["price"] for r in rows if GST_RE.match(r["gstin"]))
        for r in rows:
            flags, t = fraud_agent(c, r, r, med), trust_score(r)
            risk = "BLOCK" if any(x[0] == "high" for x in flags) else "CAUTION" if flags else "OK"
            flagged += risk == "BLOCK"
            eta = round(r["km"] / 30 + (.5 if parsed["urgent"] else 2), 1)
            rank = .35 * (100 if part in parsed["parts"][:1] else 80) + .35 * t + .3 * max(0, 100 - r["km"] * 2.5) - (100 if risk == "BLOCK" else 0)
            results.append({"stock_id": r["id"], "part": part, "seller": r["sname"], "kind": r["kind"], "area": r["area"], "km": r["km"], "price": r["price"], "qty": r["qty"],
                            "trust": t, "risk": risk, "flags": [{"level": a, "msg": b} for a, b in flags], "eta_h": eta, "rank": round(rank, 1), "gstin": r["gstin"]})
    results.sort(key=lambda x: -x["rank"])
    log(c, case_id, "MATCHES_RANKED", {"listings": len(results), "top": [x["stock_id"] for x in results[:3]]})
    log(c, case_id, "FRAUD_SCREEN", {"blocked": flagged, "screened": len(results)})
    trace = [f"Request Agent: part(s) = {', '.join(parsed['parts']) or 'none'}, qty {parsed['qty']}, {'URGENT' if parsed['urgent'] else 'normal'} (confidence {parsed['conf']:.0f}%)",
             f"Search Agent: {len(results)} listings from nearby factories, dealers, repair shops",
             f"Trust Agent: {flagged} listings blocked for fraud risk",
             "Dispatch Agent: best verified seller ready to confirm"]
    return {"case_id": case_id, "parsed": parsed, "trace": trace, "results": [x for x in results if x["risk"] != "BLOCK"][:8] + [x for x in results if x["risk"] == "BLOCK"]}

@app.post("/api/order")
def order(o: Order, authorization: str = Header(None)):
    c = db(); u = user_of(c, authorization)
    if not u: raise HTTPException(401, "Log in to place an order")
    r = c.execute("SELECT st.*, s.name sname FROM stock st JOIN sellers s ON s.id=st.seller_id WHERE st.id=?", (o.stock_id,)).fetchone()
    if not r: raise HTTPException(404, "Listing not found")
    c.execute("UPDATE cases SET ordered_stock=? WHERE case_id=?", (o.stock_id, o.case_id))
    code = f"{secrets.randbelow(10000):04d}"
    log(c, o.case_id, "ORDER_PLACED", {"handover_hash": hashlib.sha256(code.encode()).hexdigest()[:16], "seller": r["sname"], "part": r["part"], "price": r["price"], "batch": r["batch"], "buyer": u["email"], "buyer_verified": u["vstatus"] == "verified"})
    return {"ok": True, "code": code, "seller": r["sname"], "verify": verify(c, o.case_id)}

@app.get("/api/ledger/{case_id}")
def ledger(case_id: str):
    c = db(); rows = [dict(x) for x in c.execute("SELECT * FROM ledger WHERE case_id=? ORDER BY id", (case_id,))]
    return {"events": rows, "verify": verify(c, case_id)}

@app.post("/api/ledger/{case_id}/tamper")
def tamper(case_id: str):
    c = db(); r = c.execute("SELECT id, payload FROM ledger WHERE case_id=? ORDER BY id LIMIT 1", (case_id,)).fetchone()
    if not r: raise HTTPException(404, "No ledger")
    c.execute("UPDATE ledger SET payload=? WHERE id=?", (r["payload"].replace("}", ', "edited": true}', 1) if '"edited"' not in r["payload"] else r["payload"], r["id"])); c.commit()
    return verify(c, case_id)

@app.post("/api/ledger/{case_id}/restore")
def restore(case_id: str):
    c = db(); r = c.execute("SELECT id, payload FROM ledger WHERE case_id=? ORDER BY id LIMIT 1", (case_id,)).fetchone()
    c.execute("UPDATE ledger SET payload=? WHERE id=?", (r["payload"].replace(', "edited": true', ""), r["id"])); c.commit()
    return verify(c, case_id)

@app.get("/api/metrics")
def metrics():
    c = db(); n = c.execute("SELECT COUNT(*) n FROM cases").fetchone()["n"]; o = c.execute("SELECT COUNT(*) n FROM cases WHERE ordered_stock IS NOT NULL").fetchone()["n"]
    b = c.execute("SELECT COUNT(DISTINCT seller_id) n FROM stock WHERE price < 0.6*(SELECT AVG(price) FROM stock s2 WHERE s2.part=stock.part)").fetchone()["n"]
    return {"requests": n, "orders": o, "fraud_sellers_in_network": b, "manual_hours": MANUAL_HOURS, "hours_saved_per_order": round(MANUAL_HOURS - 3, 1), "sellers": c.execute("SELECT COUNT(*) n FROM sellers").fetchone()["n"]}

@app.get("/api/evidence/{case_id}", response_class=HTMLResponse)
def evidence(case_id: str):
    c = db(); cs = c.execute("SELECT * FROM cases WHERE case_id=?", (case_id,)).fetchone()
    if not cs: raise HTTPException(404, "Case not found")
    v = verify(c, case_id); rows = c.execute("SELECT * FROM ledger WHERE case_id=? ORDER BY id", (case_id,)).fetchall()
    tr = "".join(f"<tr><td>{i+1}</td><td>{time.strftime('%d-%m-%Y %H:%M:%S', time.gmtime(x['ts']))} UTC</td><td>{x['event']}</td><td><code>{html.escape(x['payload'])}</code></td><td><code>{x['hash'][:20]}...</code></td></tr>" for i, x in enumerate(rows))
    return f"""<html><head><title>Evidence {case_id}</title><style>body{{font:14px Georgia,serif;max-width:900px;margin:30px auto;padding:0 16px}}table{{border-collapse:collapse;width:100%}}td,th{{border:1px solid #999;padding:5px;font-size:12px;vertical-align:top}}.ok{{color:#0a6}}.bad{{color:#c00}}code{{font-size:11px;word-break:break-all}}</style></head><body>
<h2>Argus Digital Evidence Report</h2><p>Case <b>{case_id}</b> | Request: "{html.escape(cs['query'])}"<br>Chain integrity: <b class="{'ok' if v['valid'] else 'bad'}">{'VERIFIED - no tampering detected' if v['valid'] else 'BROKEN at event ' + str(v['broken_at'])}</b> ({v['events']} events, SHA-256 hash chain)</p>
<table><tr><th>#</th><th>Timestamp</th><th>Event</th><th>Data</th><th>Hash</th></tr>{tr}</table>
<h3>Certificate under Section 63, Bharatiya Sakshya Adhiniyam, 2023 (template)</h3>
<p><b>Part A (to be filled by the party/producer):</b> I, ____________, hold the position of ____________ and state that the electronic record above was produced from the computer/system Argus, which was in regular use and operating properly; the record was stored in the ordinary course of activity. Hash value (SHA-256) of chain head: <code>{rows[-1]['hash'] if rows else '-'}</code>. Signature: ________ Date: ________</p>
<p><b>Part B (to be filled by an expert):</b> I, ____________, expert, certify the hash verification above was independently re-run and matches. Signature: ________</p>
<h3>Draft complaint basis (for lawyer review)</h3><p>If a delivered part is found counterfeit: Consumer Protection Act, 2019 (defective goods / unfair trade practice), Sale of Goods Act, 1930 (implied condition as to quality), and BNS, 2023 s.318 (cheating). This is a draft aid, not legal advice.</p></body></html>"""

@app.post("/api/reset")
def reset(): seed(db()); return {"ok": True}

@app.get("/")
def home(): return FileResponse(os.path.join(os.path.dirname(os.path.abspath(__file__)), "index.html"))
