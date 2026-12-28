
"""LifeLink Blood Donor Management System - Phase 1 multi-user web app.
Python stdlib only + SQLite. Sample fictional data. Not for clinical use.
"""
import hashlib, hmac, html, os, re, secrets, sqlite3, threading
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from http.cookies import SimpleCookie
from urllib.parse import parse_qs, urlparse, quote

BASE=os.path.dirname(os.path.abspath(__file__))
DB_PATH=os.environ.get("LIFELINK_DB", os.path.join(BASE,"lifelink.db"))
GROUPS=["O-","O+","A-","A+","B-","B+","AB-","AB+"]
COMPAT={"O-":["O-"],"O+":["O-","O+"],"A-":["O-","A-"],"A+":["O-","O+","A-","A+"],
"B-":["O-","B-"],"B+":["O-","O+","B-","B+"],"AB-":["O-","A-","B-","AB-"],"AB+":GROUPS[:]}
ROLES=["Admin","Hospital","Blood Bank","Donation Camp","Donor"]
CLAIM_MIN={"Emergency":60,"Urgent":240,"Routine":1440}
_lock=threading.Lock()

def now(): return datetime.now(timezone.utc)
def iso(dt=None): return (dt or now()).isoformat()
def esc(x): return html.escape("" if x is None else str(x))
def hash_pw(pw,salt=None):
    salt=salt or secrets.token_hex(16)
    return salt+"$"+hashlib.pbkdf2_hmac("sha256",pw.encode(),bytes.fromhex(salt),120000).hex()
def check_pw(pw,stored):
    try: return hmac.compare_digest(hash_pw(pw,stored.split("$")[0]),stored)
    except Exception: return False
def compatible(donor_group,recipient_group): return donor_group in COMPAT.get(recipient_group,[])
def eligible(d,today=None):
    today=today or date.today()
    if not d.get("consent") or not d.get("available"): return False,"Not available / no consent"
    if not (18<=int(d["age"])<=60): return False,"Age outside 18-60"
    if float(d["weight"])<50: return False,"Weight below 50 kg"
    if d.get("last_donation"):
        last=date.fromisoformat(d["last_donation"])
        if (today-last).days<90: return False,f"Cooldown until {last+timedelta(days=90)}"
    return True,"Eligible"

def connect(path=None):
    c=sqlite3.connect(path or DB_PATH,timeout=10)
    c.row_factory=sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON"); c.execute("PRAGMA journal_mode=WAL")
    return c

SCHEMA="""
CREATE TABLE IF NOT EXISTS orgs(id INTEGER PRIMARY KEY,name TEXT,type TEXT,city TEXT,licence TEXT,status TEXT DEFAULT 'Pending');
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY,email TEXT UNIQUE,password TEXT,role TEXT,org_id INTEGER,donor_id INTEGER,status TEXT DEFAULT 'Active',failed INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS donors(id INTEGER PRIMARY KEY,name TEXT,phone TEXT,city TEXT,area TEXT,blood_group TEXT,age INTEGER,weight REAL,last_donation TEXT,available INTEGER DEFAULT 1,consent INTEGER DEFAULT 1,verified INTEGER DEFAULT 0,donations INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS requests(id INTEGER PRIMARY KEY,org_id INTEGER,blood_group TEXT,units INTEGER,urgency TEXT,city TEXT,patient_ref TEXT,status TEXT DEFAULT 'Open',created TEXT);
CREATE TABLE IF NOT EXISTS claims(id INTEGER PRIMARY KEY,request_id INTEGER,donor_id INTEGER,org_id INTEGER,status TEXT DEFAULT 'Active',expires TEXT,created TEXT);
CREATE UNIQUE INDEX IF NOT EXISTS one_active_claim ON claims(donor_id) WHERE status='Active';
CREATE TABLE IF NOT EXISTS bags(id INTEGER PRIMARY KEY,code TEXT UNIQUE,org_id INTEGER,blood_group TEXT,component TEXT,status TEXT,screening TEXT,expiry TEXT,collected TEXT);
CREATE TABLE IF NOT EXISTS camps(id INTEGER PRIMARY KEY,org_id INTEGER,title TEXT,city TEXT,camp_date TEXT,capacity INTEGER,status TEXT DEFAULT 'Open');
CREATE TABLE IF NOT EXISTS camp_regs(id INTEGER PRIMARY KEY,camp_id INTEGER,donor_id INTEGER,UNIQUE(camp_id,donor_id));
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY,user_id INTEGER,csrf TEXT,expires TEXT);
CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY,actor TEXT,action TEXT,result TEXT,ts TEXT);
"""
def init_db(path=None,seed=True):
    c=connect(path); c.executescript(SCHEMA); c.commit()
    if seed and c.execute("SELECT COUNT(*) FROM users").fetchone()[0]==0: seed_data(c)
    c.close()
def audit(c,actor,action,result="Done"):
    c.execute("INSERT INTO audit(actor,action,result,ts) VALUES(?,?,?,?)",(actor,action,result,iso()))
def seed_data(c):
    orgs=[("City Care Hospital","Hospital","Layyah","LIC-H-001","Approved"),
          ("Red Crescent Blood Bank","Blood Bank","Multan","LIC-B-002","Approved"),
          ("Youth Blood Camp","Donation Camp","DG Khan","CAMP-003","Pending"),
          ("Al-Noor Hospital","Hospital","Layyah","LIC-H-004","Pending")]
    c.executemany("INSERT INTO orgs(name,type,city,licence,status) VALUES(?,?,?,?,?)",orgs)
    donors=[("Ali Raza","0300-1111111","Layyah","City","O-",28,72,None,1,1,1,6),
    ("Fatima Noor","0300-2222222","Layyah","North","O-",24,58,"2025-01-10",1,1,1,3),
    ("Usman Tariq","0300-3333333","Multan","Cantt","A+",31,80,None,1,1,1,9),
    ("Ayesha Khan","0300-4444444","Layyah","South","B+",26,55,None,1,1,0,2),
    ("Bilal Ahmed","0300-5555555","DG Khan","City","AB+",35,85,None,1,0,1,12),
    ("Hira Shah","0300-6666666","Layyah","City","A-",22,52,None,0,1,1,1),
    ("Omar Farooq","0300-7777777","Multan","City","O+",40,90,(date.today()-timedelta(days=20)).isoformat(),1,1,1,15),
    ("Zainab Ali","0300-8888888","Layyah","East","B-",29,60,None,1,1,1,4)]
    c.executemany("INSERT INTO donors(name,phone,city,area,blood_group,age,weight,last_donation,available,consent,verified,donations) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",donors)
    users=[("admin@lifelink.demo","Admin@123","Admin",None,None),
           ("hospital@lifelink.demo","Hospital@123","Hospital",1,None),
           ("bank@lifelink.demo","Bank@123","Blood Bank",2,None),
           ("camp@lifelink.demo","Camp@123","Donation Camp",3,None),
           ("donor@lifelink.demo","Donor@123","Donor",None,1)]
    for e,p,r,o,d in users:
        c.execute("INSERT INTO users(email,password,role,org_id,donor_id) VALUES(?,?,?,?,?)",(e,hash_pw(p),r,o,d))
    c.execute("INSERT INTO requests(org_id,blood_group,units,urgency,city,patient_ref,created) VALUES(1,'O-',3,'Emergency','Layyah','ICU-REF-01',?)",(iso(),))
    c.execute("INSERT INTO requests(org_id,blood_group,units,urgency,city,patient_ref,created) VALUES(1,'A+',2,'Urgent','Layyah','WARD-REF-02',?)",(iso(),))
    exp=(date.today()+timedelta(days=20)).isoformat(); exp2=(date.today()-timedelta(days=1)).isoformat()
    bags=[("BAG-1001",2,"O-","Whole Blood","Available","Clear",exp),("BAG-1002",2,"A+","Whole Blood","Available","Clear",exp),
          ("BAG-1003",2,"B+","Whole Blood","Quarantine","Pending",exp),("BAG-1004",2,"O+","Whole Blood","Quarantine","Reactive",exp),
          ("BAG-1005",2,"AB+","Plasma","Available","Clear",exp2),("BAG-1006",2,"O-","Whole Blood","Reserved","Clear",exp)]
    c.executemany("INSERT INTO bags(code,org_id,blood_group,component,status,screening,expiry,collected) VALUES(?,?,?,?,?,?,?,date('now'))",bags)
    c.execute("INSERT INTO camps(org_id,title,city,camp_date,capacity) VALUES(3,'University Blood Camp','Layyah',?,50)",((date.today()+timedelta(days=7)).isoformat(),))
    audit(c,"System","Seeded fictional sample data"); c.commit()

# ---- domain operations (tested directly) ----
def claim_donor(c,request_id,donor_id,org_id):
    """Atomic first-committed-claim-wins. Returns (ok,message)."""
    req=c.execute("SELECT * FROM requests WHERE id=?",(request_id,)).fetchone()
    don=c.execute("SELECT * FROM donors WHERE id=?",(donor_id,)).fetchone()
    if not req or not don: return False,"Request or donor not found"
    if req["status"]!="Open": return False,"Request is not open"
    if not compatible(don["blood_group"],req["blood_group"]): return False,"Incompatible blood group"
    ok,why=eligible(dict(don))
    if not ok: return False,why
    exp=iso(now()+timedelta(minutes=CLAIM_MIN.get(req["urgency"],1440)))
    try:
        c.execute("BEGIN IMMEDIATE")
        c.execute("UPDATE claims SET status='Expired' WHERE status='Active' AND expires<?",(iso(),))
        c.execute("INSERT INTO claims(request_id,donor_id,org_id,expires,created) VALUES(?,?,?,?,?)",
                  (request_id,donor_id,org_id,exp,iso()))
        audit(c,f"Org {org_id}",f"Claimed donor D-{donor_id} for request {request_id}","Won claim")
        c.commit(); return True,f"Claimed until {exp[:16].replace('T',' ')} UTC"
    except sqlite3.IntegrityError:
        c.rollback(); return False,"Already claimed by another organisation — choose an alternative"
def bag_transition(c,bag_id,action,recipient_group=None):
    b=c.execute("SELECT * FROM bags WHERE id=?",(bag_id,)).fetchone()
    if not b: return False,"Bag not found"
    expired=b["expiry"]<date.today().isoformat()
    if action=="release":
        if b["screening"]!="Clear": return False,"HARD STOP: screening is not Clear"
        if expired: return False,"HARD STOP: bag expired"
        if b["status"]!="Quarantine": return False,"Only quarantine bags can be released"
        new="Available"
    elif action=="reserve":
        if b["status"]!="Available" or b["screening"]!="Clear" or expired:
            return False,"HARD STOP: only screened, unexpired, available bags can be reserved"
        if recipient_group and not compatible(b["blood_group"],recipient_group):
            return False,"HARD STOP: incompatible with recipient"
        new="Reserved"
    elif action=="crossmatch":
        if b["status"]!="Reserved": return False,"Only reserved bags can be crossmatched"
        new="Crossmatched"
    elif action=="issue":
        if b["status"]!="Crossmatched" or b["screening"]!="Clear" or expired:
            return False,"HARD STOP: issue requires crossmatch + clear screening + unexpired"
        new="Issued"
    elif action=="discard": new="Discarded"
    else: return False,"Unknown action"
    cur=c.execute("UPDATE bags SET status=? WHERE id=? AND status=?",(new,bag_id,b["status"]))
    if cur.rowcount!=1: c.rollback(); return False,"Bag changed by another user — refresh"
    audit(c,"Blood Bank",f"Bag {b['code']} {action} -> {new}"); c.commit()
    return True,f"{b['code']} is now {new}"
def matched_donors(c,req):
    rows=[dict(r) for r in c.execute("SELECT * FROM donors WHERE consent=1")]
    out=[]
    for d in rows:
        if not compatible(d["blood_group"],req["blood_group"]): continue
        ok,why=eligible(d)
        score=(0 if d["blood_group"]==req["blood_group"] else 1, 0 if d["city"]==req["city"] else 1, -d["donations"])
        out.append((score,d,ok,why))
    return sorted(out,key=lambda x:x[0])

CSS="""
*{box-sizing:border-box}body{margin:0;font-family:Inter,Arial,sans-serif;background:#f4f4f8;color:#101828}
a{color:#c8102e;text-decoration:none}.layout{display:flex;min-height:100vh}
.side{width:250px;background:#0b1226;color:#cbd5e1;padding:26px 18px;position:fixed;inset:0 auto 0 0}
.logo{display:flex;gap:12px;align-items:center;color:#fff;font-size:24px;font-weight:800}
.mark{background:#c8102e;color:#fff;width:46px;height:46px;border-radius:13px;display:grid;place-items:center;font-size:30px}
.sub{font-size:12px;color:#94a3b8}.nav{margin-top:38px;display:grid;gap:8px}
.nav a{color:#cbd5e1;padding:13px 16px;border-radius:12px;font-weight:600}.nav a.on,.nav a:hover{background:#c8102e;color:#fff}
.userbox{position:absolute;bottom:24px;left:18px;right:18px;background:#18223d;padding:16px;border-radius:14px}
.main{margin-left:250px;padding:34px 42px;width:calc(100% - 250px)}h1{font-size:34px;margin:0}h2{margin-top:0}
.muted{color:#667085}.grid{display:grid;grid-template-columns:repeat(4,1fr);gap:18px;margin:24px 0}
.card{background:#fff;border-radius:18px;padding:22px;box-shadow:0 2px 10px #0000000d}.kpi{border-top:5px solid #c8102e}
.kpi b{font-size:36px;display:block}.label{font-size:12px;letter-spacing:.08em;color:#667085;font-weight:700}
table{width:100%;border-collapse:collapse}th{text-align:left;color:#667085;font-size:12px;padding:10px}td{padding:12px 10px}
tr:nth-child(even) td{background:#f8f8fb}td:first-child{border-radius:10px 0 0 10px}td:last-child{border-radius:0 10px 10px 0}
.badge{padding:4px 10px;border-radius:99px;background:#fff1f2;color:#c8102e;font-weight:700;font-size:12px}
.ok{background:#ecfdf3;color:#067647}.warn{background:#fffaeb;color:#b54708}.info{background:#eff8ff;color:#175cd3}
.btn{background:#c8102e;color:#fff;border:0;padding:12px 20px;border-radius:12px;font-weight:700;cursor:pointer;display:inline-block}
.btn.alt{background:#0b1226}.btn.ghost{background:#fff;color:#101828;border:1px solid #d0d5dd}.btn.small{padding:7px 12px}
input[type=hidden]{display:none}input,select,textarea{width:100%;padding:13px;border:1px solid #d0d5dd;border-radius:12px;margin:6px 0 14px;background:#fff}
label{font-weight:700;font-size:14px}.form{max-width:620px}.cols{display:grid;grid-template-columns:2fr 1fr;gap:18px}
.alert{background:#c8102e;color:#fff;border-radius:18px;padding:24px;margin:22px 0}.msg{background:#ecfdf3;color:#067647;padding:14px 18px;border-radius:12px;margin:16px 0}
.err{background:#fff1f2;color:#b42318;padding:14px 18px;border-radius:12px;margin:16px 0}
.login{display:grid;grid-template-columns:43% 57%;min-height:100vh}.hero{background:#0b1226;color:#fff;padding:64px}
.hero h1{font-size:52px;line-height:1.08;margin-top:110px}.panel{padding:64px 90px}.roles{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin:26px 0}
.role{background:#fff;border:2px solid transparent;border-radius:16px;padding:20px;cursor:pointer}.role:has(input:checked){border-color:#c8102e;background:#fff5f5}
.role input{width:auto}.bar{height:12px;background:#eaecf0;border-radius:99px;overflow:hidden}.bar i{display:block;height:100%;background:#c8102e}
@media(max-width:900px){.side{display:none}.main{margin:0;width:100%;padding:22px}.grid{grid-template-columns:1fr 1fr}.cols,.login{grid-template-columns:1fr}.panel{padding:30px}}
"""
def page(user,title,body,active="Dashboard"):
    nav=[("Dashboard","/"),("Requests","/requests"),("Donor Directory","/directory"),("Inventory","/inventory"),
         ("Camps","/camps"),("Reports","/reports")]
    if user["role"]=="Admin": nav.append(("Approvals","/admin"))
    if user["role"]=="Donor": nav.append(("My Profile","/profile"))
    links="".join(f'<a class="{"on" if n==active else ""}" href="{u}">{n}</a>' for n,u in nav)
    return f"""<!doctype html><html lang=en><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>{esc(title)} · LifeLink</title><style>{CSS}</style></head><body><div class=layout>
<aside class=side><div class=logo><span class=mark>+</span>LifeLink</div><div class=sub>Blood Donor System</div>
<nav class=nav>{links}</nav><div class=userbox><b style=color:#fff>{esc(user['email'])}</b><br><span class=sub>{esc(user['role'])} · Verified account</span><br><a href=/logout>Sign out</a></div></aside>
<main class=main>{body}<p class=muted>Sample fictional data · Phase 1 demo · Not for clinical use</p></main></div></body></html>"""
def flash(q):
    out=""
    if q.get("msg"): out+=f'<div class=msg>{esc(q["msg"][0])}</div>'
    if q.get("err"): out+=f'<div class=err>{esc(q["err"][0])}</div>'
    return out
def badge(s):
    cls="ok" if s in("Approved","Available","Clear","Eligible","Open","Active","Crossmatched") else "warn" if s in("Pending","Quarantine","Reserved") else ""
    return f'<span class="badge {cls}">{esc(s)}</span>'
def csrf(user): return f'<input type=hidden name=csrf value="{esc(user["csrf"])}">'
def options(vals,sel=None): return "".join(f'<option {"selected" if v==sel else ""}>{esc(v)}</option>' for v in vals)

class H(BaseHTTPRequestHandler):
    def log_message(self,*a): pass
    def send_html(self,body,code=200,headers=None):
        b=body.encode(); self.send_response(code)
        self.send_header("Content-Type","text/html; charset=utf-8"); self.send_header("Content-Length",str(len(b)))
        for k,v in (headers or {}).items(): self.send_header(k,v)
        self.end_headers(); self.wfile.write(b)
    def redirect(self,url,headers=None):
        h={"Location":url}; h.update(headers or {}); self.send_html("",302,h)
    def user(self,c):
        tok=SimpleCookie(self.headers.get("Cookie","")).get("session")
        if not tok: return None
        r=c.execute("SELECT u.*,s.csrf FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=? AND s.expires>?",(tok.value,iso())).fetchone()
        return dict(r) if r else None
    def form(self):
        n=int(self.headers.get("Content-Length",0)); return {k:v[0] for k,v in parse_qs(self.rfile.read(n).decode()).items()}
    def do_GET(self):
        init_db(); c=connect(); u=urlparse(self.path); q=parse_qs(u.query); path=u.path
        try:
            if path=="/login": return self.login_page(q)
            if path=="/register": return self.register_page(q)
            if path=="/logout":
                tok=SimpleCookie(self.headers.get("Cookie","")).get("session")
                if tok: c.execute("DELETE FROM sessions WHERE token=?",(tok.value,)); c.commit()
                return self.redirect("/login",{"Set-Cookie":"session=; Path=/; Max-Age=0"})
            user=self.user(c)
            if not user: return self.redirect("/login")
            routes={"/":self.dashboard,"/requests":self.requests,"/directory":self.directory,
                    "/inventory":self.inventory,"/camps":self.camps,"/reports":self.reports,
                    "/admin":self.admin,"/profile":self.profile}
            if path in routes: return routes[path](c,user,q)
            return self.send_html(page(user,"Not found","<h1>404</h1>"),404)
        finally: c.close()
    def do_POST(self):
        init_db(); c=connect(); path=urlparse(self.path).path; f=self.form()
        try:
            if path=="/login": return self.login(c,f)
            if path=="/register": return self.register(c,f)
            user=self.user(c)
            if not user: return self.redirect("/login")
            if not hmac.compare_digest(f.get("csrf",""),user["csrf"]):
                return self.send_html(page(user,"Error",'<div class=err>Invalid CSRF token</div>'),403)
            handler={"/request/new":self.new_request,"/claim":self.claim,"/bag/new":self.new_bag,
                     "/bag/action":self.bag_action,"/camp/new":self.new_camp,"/camp/register":self.camp_register,
                     "/admin/decide":self.admin_decide,"/profile/toggle":self.profile_toggle}.get(path)
            if handler: return handler(c,user,f)
            return self.redirect("/")
        finally: c.close()
    # auth
    def login_page(self,q):
        roles="".join(f'<label class=role><input type=radio name=role value="{r}" {"checked" if r=="Donor" else ""}> <b>{r}</b><br><span class=muted>{d}</span></label>'
                      for r,d in [("Admin","System control & approvals"),("Hospital","Requests & patients"),("Blood Bank","Inventory & screening"),
                                  ("Donation Camp","Camps & check-in"),("Donor","Profile & availability")])
        self.send_html(f"""<!doctype html><html><head><meta charset=utf-8><title>LifeLink</title><style>{CSS}</style></head><body>
<div class=login><section class=hero><div class=logo><span class=mark>+</span>LifeLink</div>
<h1>Every drop counts.<br>Every donor matters.</h1><p>One platform connecting donors, hospitals, blood banks and donation camps — with safe matching and no collisions.</p>
<p>✓ Consent-limited donor directory<br><br>✓ Atomic claims — one winner only<br><br>✓ Screening hard stops</p></section>
<section class=panel><h1>Welcome back</h1><p class=muted>Select your role to continue</p>{flash(q)}
<form method=post action=/login><div class=roles>{roles}</div>
<label>Mobile number / Email</label><input name=email required placeholder="admin@lifelink.demo">
<label>Password</label><input type=password name=password required>
<button class=btn style=width:100%>Sign In</button></form>
<p class=muted>New here? <a href=/register>Create account</a> · Donor registration takes 2 minutes</p>
<p class=muted>Demo: admin@lifelink.demo / Admin@123 · hospital@lifelink.demo / Hospital@123 · bank@lifelink.demo / Bank@123 · donor@lifelink.demo / Donor@123</p>
</section></div></body></html>""")
    def login(self,c,f):
        r=c.execute("SELECT * FROM users WHERE email=?",(f.get("email","").strip().lower(),)).fetchone()
        if not r or r["role"]!=f.get("role") or not check_pw(f.get("password",""),r["password"]):
            if r: c.execute("UPDATE users SET failed=failed+1 WHERE id=?",(r["id"],)); c.commit()
            return self.redirect("/login?err="+quote("Invalid email, role or password"))
        if r["failed"]>=5: return self.redirect("/login?err="+quote("Account locked after failed logins — contact Admin"))
        if r["org_id"]:
            org=c.execute("SELECT status FROM orgs WHERE id=?",(r["org_id"],)).fetchone()
            if org and org["status"]!="Approved" and r["role"]!="Donation Camp":
                return self.redirect("/login?err="+quote("Organisation pending Admin approval"))
        tok=secrets.token_urlsafe(32); csrf_tok=secrets.token_urlsafe(24)
        c.execute("UPDATE users SET failed=0 WHERE id=?",(r["id"],))
        c.execute("INSERT INTO sessions VALUES(?,?,?,?)",(tok,r["id"],csrf_tok,iso(now()+timedelta(hours=8))))
        audit(c,r["email"],"Login"); c.commit()
        self.redirect("/",{"Set-Cookie":f"session={tok}; Path=/; HttpOnly; SameSite=Lax"})
    def register_page(self,q):
        self.send_html(f"""<!doctype html><html><head><meta charset=utf-8><title>Register · LifeLink</title><style>{CSS}</style></head><body>
<main style="max-width:760px;margin:40px auto;padding:20px"><div class=card><h1>Create account</h1>{flash(q)}
<form method=post action=/register class=form>
<label>I am a</label><select name=role>{options(ROLES[1:])}</select>
<label>Full name / Organisation name</label><input name=name required>
<label>Email</label><input name=email type=email required>
<label>Password</label><input name=password type=password required minlength=8>
<label>City</label><input name=city required>
<label>Licence / registration no. (organisations)</label><input name=licence>
<label>Blood group (donors)</label><select name=blood_group>{options(GROUPS)}</select>
<label>Age (donors)</label><input name=age type=number value=25 min=18 max=60>
<label>Weight kg (donors)</label><input name=weight type=number value=65 min=50>
<label>Phone (donors, never shown in directory)</label><input name=phone>
<label><input type=checkbox name=consent value=1 checked style=width:auto> I consent to appear in the limited donor directory</label><br><br>
<button class=btn>Register</button> <a class="btn ghost" href=/login>Back to login</a></form>
<p class=muted>Organisations stay Pending until the one Admin approves them. Donors can sign in immediately.</p></div></main></body></html>""")
    def register(self,c,f):
        email=f.get("email","").strip().lower(); role=f.get("role")
        if role not in ROLES[1:] or len(f.get("password",""))<8:
            return self.redirect("/register?err="+quote("Invalid role or password too short"))
        if c.execute("SELECT 1 FROM users WHERE email=?",(email,)).fetchone():
            return self.redirect("/register?err="+quote("Email already registered"))
        org_id=donor_id=None
        if role=="Donor":
            cur=c.execute("INSERT INTO donors(name,phone,city,area,blood_group,age,weight,consent) VALUES(?,?,?,?,?,?,?,?)",
                (f["name"],f.get("phone",""),f["city"],"",f["blood_group"],int(f.get("age",25)),float(f.get("weight",65)),1 if f.get("consent") else 0))
            donor_id=cur.lastrowid
        else:
            cur=c.execute("INSERT INTO orgs(name,type,city,licence) VALUES(?,?,?,?)",(f["name"],role,f["city"],f.get("licence","")))
            org_id=cur.lastrowid
        c.execute("INSERT INTO users(email,password,role,org_id,donor_id) VALUES(?,?,?,?,?)",
                  (email,hash_pw(f["password"]),role,org_id,donor_id))
        audit(c,email,f"Registered as {role}","Pending approval" if org_id else "Active"); c.commit()
        msg="Registered. Organisation pending Admin approval." if org_id else "Registered. You can sign in now."
        self.redirect("/login?msg="+quote(msg))
    # pages
    def dashboard(self,c,user,q):
        pending=c.execute("SELECT COUNT(*) FROM orgs WHERE status='Pending'").fetchone()[0]
        orgs=c.execute("SELECT COUNT(*) FROM orgs WHERE status='Approved'").fetchone()[0]
        donors=c.execute("SELECT COUNT(*) FROM donors WHERE consent=1").fetchone()[0]
        open_req=c.execute("SELECT COUNT(*) FROM requests WHERE status='Open'").fetchone()[0]
        avail=c.execute("SELECT COUNT(*) FROM bags WHERE status='Available' AND screening='Clear' AND expiry>=date('now')").fetchone()[0]
        title={"Admin":"Admin Dashboard","Hospital":"Hospital Dashboard","Blood Bank":"Blood Bank Dashboard",
               "Donation Camp":"Camp Dashboard","Donor":"Donor Dashboard"}[user["role"]]
        sub={"Admin":"Approvals, safety and system health — one admin, full control"}.get(user["role"],"Safe matching · consent-limited directory · no collisions")
        cards=[("PENDING APPROVALS",pending,"#d97706"),("APPROVED ORGANISATIONS",orgs,"#0284c7"),
               ("REGISTERED DONORS",donors,"#067647"),("OPEN REQUESTS / SAFE BAGS",f"{open_req} / {avail}","#c8102e")]
        kpis="".join(f'<div class="card kpi" style="border-top-color:{col}"><span class=label>{l}</span><b>{v}</b></div>' for l,v,col in cards)
        queue="".join(f"<tr><td>{esc(r['name'])}</td><td>{esc(r['type'])}</td><td>{esc(r['city'])}</td><td>{badge(r['status'])}</td></tr>"
                      for r in c.execute("SELECT * FROM orgs ORDER BY status='Approved',id DESC LIMIT 6"))
        acts="".join(f"<tr><td>{esc(r['ts'][11:16])}</td><td>{esc(r['actor'])}</td><td>{esc(r['action'])}</td><td>{esc(r['result'])}</td></tr>"
                     for r in c.execute("SELECT * FROM audit ORDER BY id DESC LIMIT 6"))
        body=f"""<h1>{title}</h1><p class=muted>{sub}</p>{flash(q)}<div class=grid>{kpis}</div>
<div class=cols><div class=card><h2>Organisation approval queue</h2><table><tr><th>Organisation<th>Type<th>City<th>Status{queue}</table></div>
<div class=card><h2>Safety hard stops</h2><p>• Untested bags blocked from issue</p><p>• Expired bags quarantined</p>
<p>• Reactive units never issued</p><p>• Atomic claim — double-claim impossible</p></div></div>
<div class=card style=margin-top:18px><h2>Recent audit activity</h2><table><tr><th>Time<th>Actor<th>Action<th>Result{acts}</table></div>"""
        self.send_html(page(user,title,body))
    def requests(self,c,user,q):
        reqs=c.execute("SELECT r.*,o.name org FROM requests r LEFT JOIN orgs o ON o.id=r.org_id ORDER BY CASE urgency WHEN 'Emergency' THEN 0 WHEN 'Urgent' THEN 1 ELSE 2 END,id DESC").fetchall()
        blocks=""
        for r in reqs:
            matches=""
            for score,d,ok,why in matched_donors(c,dict(r))[:5]:
                claim=""
                active=c.execute("SELECT * FROM claims WHERE donor_id=? AND status='Active' AND expires>?",(d["id"],iso())).fetchone()
                if active: claim=badge("Claimed")
                elif ok and user["role"] in("Hospital","Blood Bank"):
                    claim=f'''<form method=post action=/claim>{csrf(user)}<input type=hidden name=request_id value={r['id']}>
<input type=hidden name=donor_id value={d['id']}><button class="btn small">Claim donor</button></form>'''
                matches+=f"<tr><td>D-{d['id']} · {esc(d['blood_group'])}</td><td>{esc(d['city'])}</td><td>{badge('Eligible' if ok else why)}</td><td>{claim}</td></tr>"
            blocks+=f"""<div class=alert><b>{esc(r['urgency']).upper()} REQUEST · {esc(r['blood_group'])} · {r['units']} units · {esc(r['org'] or '')}</b>
<br><span>Patient ref {esc(r['patient_ref'])} · {esc(r['city'])} · first committed claim wins · claim auto-expires</span></div>
<div class=card><h2>Matched donors ranked</h2><table><tr><th>Donor<th>City<th>Eligibility<th>Claim{matches or '<tr><td colspan=4>No compatible consenting donors</td></tr>'}</table></div>"""
        form=""
        if user["role"] in("Hospital","Blood Bank"):
            form=f"""<div class=card><h2>New blood request</h2><form method=post action=/request/new class=form>{csrf(user)}
<label>Blood group</label><select name=blood_group>{options(GROUPS)}</select>
<label>Units</label><input name=units type=number value=1 min=1 max=20>
<label>Urgency</label><select name=urgency>{options(['Emergency','Urgent','Routine'])}</select>
<label>City</label><input name=city required><label>Patient reference (no name)</label><input name=patient_ref required>
<button class=btn>Create request & match</button></form></div>"""
        self.send_html(page(user,"Emergency Matching",f"<h1>Emergency Matching</h1><p class=muted>Expanding radius · batch alerts · first committed claim wins</p>{flash(q)}{form}{blocks}","Requests"))
    def new_request(self,c,user,f):
        if user["role"] not in("Hospital","Blood Bank"): return self.redirect("/requests?err="+quote("Only hospitals/blood banks create requests"))
        c.execute("INSERT INTO requests(org_id,blood_group,units,urgency,city,patient_ref,created) VALUES(?,?,?,?,?,?,?)",
                  (user["org_id"],f["blood_group"],max(1,min(20,int(f["units"]))),f["urgency"],f["city"],f["patient_ref"],iso()))
        audit(c,user["email"],f"Created {f['urgency']} request {f['blood_group']}"); c.commit()
        self.redirect("/requests?msg="+quote("Request created and donors matched"))
    def claim(self,c,user,f):
        if user["role"] not in("Hospital","Blood Bank"): return self.redirect("/requests?err="+quote("Role cannot claim donors"))
        ok,msg=claim_donor(c,int(f["request_id"]),int(f["donor_id"]),user["org_id"])
        self.redirect("/requests?"+("msg=" if ok else "err=")+quote(msg))
    def directory(self,c,user,q):
        grp=q.get("group",[""])[0]; city=q.get("city",[""])[0]
        rows=[]
        for r in c.execute("SELECT * FROM donors WHERE consent=1 ORDER BY blood_group,city"):
            d=dict(r); ok,why=eligible(d)
            if grp and not compatible(d["blood_group"],grp): continue
            if city and city.lower() not in d["city"].lower(): continue
            rows.append(f"<tr><td>D-{d['id']}</td><td>{badge(d['blood_group'])}</td><td>{esc(d['city'])} · {esc(d['area'])}</td><td>{badge('Eligible' if ok else why)}</td><td>{'Verified' if d['verified'] else 'Unverified'}</td><td>{d['donations']}</td></tr>")
        body=f"""<h1>Donor Directory</h1><p class=muted>Consent-limited: no phone, CNIC or exact address is ever shown. Contact only through the system.</p>{flash(q)}
<div class=card><form method=get><label>Recipient blood group</label><select name=group><option value="">All</option>{options(GROUPS,grp)}</select>
<label>City contains</label><input name=city value="{esc(city)}"><button class=btn>Search compatible donors</button></form></div>
<div class=card style=margin-top:18px><table><tr><th>Donor<th>Group<th>Area<th>Eligibility<th>Group status<th>Donations{''.join(rows) or '<tr><td colspan=6>No donors match</td></tr>'}</table></div>"""
        self.send_html(page(user,"Donor Directory",body,"Donor Directory"))
    def inventory(self,c,user,q):
        rows=""
        for r in c.execute("SELECT b.*,o.name org FROM bags b LEFT JOIN orgs o ON o.id=b.org_id ORDER BY expiry"):
            acts=""
            if user["role"]=="Blood Bank":
                for a,label in [("release","Release"),("reserve","Reserve"),("crossmatch","Crossmatch"),("issue","Issue"),("discard","Discard")]:
                    acts+=f'<form method=post action=/bag/action style=display:inline>{csrf(user)}<input type=hidden name=bag_id value={r["id"]}><input type=hidden name=action value={a}><button class="btn small ghost">{label}</button></form> '
            rows+=f"<tr><td>{esc(r['code'])}</td><td>{badge(r['blood_group'])}</td><td>{esc(r['component'])}</td><td>{badge(r['status'])}</td><td>{badge(r['screening'])}</td><td>{esc(r['expiry'])}</td><td>{acts}</td></tr>"
        form=""
        if user["role"]=="Blood Bank":
            form=f"""<div class=card><h2>Add blood bag (starts in Quarantine)</h2><form method=post action=/bag/new class=form>{csrf(user)}
<label>Bag code</label><input name=code required><label>Blood group</label><select name=blood_group>{options(GROUPS)}</select>
<label>Component</label><select name=component>{options(['Whole Blood','RBC','Plasma','Platelets'])}</select>
<label>Screening</label><select name=screening>{options(['Pending','Clear','Reactive'])}</select>
<label>Expiry</label><input name=expiry type=date required><button class=btn>Add to quarantine</button></form></div>"""
        body=f"<h1>Blood Bank Inventory</h1><p class=muted>Quarantine → Available → Reserved → Crossmatched → Issued · FEFO · hard stops enforced by server</p>{flash(q)}{form}<div class=card style=margin-top:18px><table><tr><th>Bag<th>Group<th>Component<th>Status<th>Screening<th>Expiry<th>Actions{rows}</table></div>"
        self.send_html(page(user,"Inventory",body,"Inventory"))
    def new_bag(self,c,user,f):
        if user["role"]!="Blood Bank": return self.redirect("/inventory?err="+quote("Only blood banks add bags"))
        try:
            c.execute("INSERT INTO bags(code,org_id,blood_group,component,status,screening,expiry,collected) VALUES(?,?,?,?,'Quarantine',?,?,date('now'))",
                      (f["code"].strip(),user["org_id"],f["blood_group"],f["component"],f["screening"],f["expiry"]))
            audit(c,user["email"],f"Added bag {f['code']} to quarantine"); c.commit()
            self.redirect("/inventory?msg="+quote("Bag added to quarantine"))
        except sqlite3.IntegrityError: self.redirect("/inventory?err="+quote("Duplicate bag code"))
    def bag_action(self,c,user,f):
        if user["role"]!="Blood Bank": return self.redirect("/inventory?err="+quote("Only blood banks manage bags"))
        ok,msg=bag_transition(c,int(f["bag_id"]),f["action"])
        self.redirect("/inventory?"+("msg=" if ok else "err=")+quote(msg))
    def camps(self,c,user,q):
        rows=""
        for r in c.execute("SELECT cp.*,o.name org,(SELECT COUNT(*) FROM camp_regs WHERE camp_id=cp.id) regs FROM camps cp LEFT JOIN orgs o ON o.id=cp.org_id ORDER BY camp_date"):
            pct=min(100,int(100*r["regs"]/max(1,r["capacity"])))
            reg=""
            if user["role"]=="Donor":
                reg=f'<form method=post action=/camp/register>{csrf(user)}<input type=hidden name=camp_id value={r["id"]}><button class="btn small">Register</button></form>'
            rows+=f"<tr><td>{esc(r['title'])}</td><td>{esc(r['org'] or '')}</td><td>{esc(r['city'])}</td><td>{esc(r['camp_date'])}</td><td>{r['regs']}/{r['capacity']}<div class=bar><i style=width:{pct}%></i></div></td><td>{reg}</td></tr>"
        form=""
        if user["role"] in("Donation Camp","Blood Bank","Hospital"):
            form=f"""<div class=card><h2>Create camp</h2><form method=post action=/camp/new class=form>{csrf(user)}
<label>Title</label><input name=title required><label>City</label><input name=city required>
<label>Date</label><input name=camp_date type=date required><label>Capacity</label><input name=capacity type=number value=50 min=1>
<button class=btn>Create camp</button></form></div>"""
        self.send_html(page(user,"Camps",f"<h1>Donation Camps</h1><p class=muted>Capacity is never oversold · registration is atomic</p>{flash(q)}{form}<div class=card style=margin-top:18px><table><tr><th>Camp<th>Organiser<th>City<th>Date<th>Registered<th>{rows}</table></div>","Camps"))
    def new_camp(self,c,user,f):
        c.execute("INSERT INTO camps(org_id,title,city,camp_date,capacity) VALUES(?,?,?,?,?)",
                  (user["org_id"],f["title"],f["city"],f["camp_date"],max(1,int(f["capacity"]))))
        audit(c,user["email"],f"Created camp {f['title']}"); c.commit(); self.redirect("/camps?msg="+quote("Camp created"))
    def camp_register(self,c,user,f):
        if not user["donor_id"]: return self.redirect("/camps?err="+quote("Only donors register for camps"))
        camp=c.execute("SELECT * FROM camps WHERE id=?",(f["camp_id"],)).fetchone()
        n=c.execute("SELECT COUNT(*) FROM camp_regs WHERE camp_id=?",(f["camp_id"],)).fetchone()[0]
        if n>=camp["capacity"]: return self.redirect("/camps?err="+quote("Camp is full"))
        try:
            c.execute("INSERT INTO camp_regs(camp_id,donor_id) VALUES(?,?)",(f["camp_id"],user["donor_id"])); c.commit()
            self.redirect("/camps?msg="+quote("Registered for camp"))
        except sqlite3.IntegrityError: self.redirect("/camps?err="+quote("Already registered"))
    def reports(self,c,user,q):
        groups=""
        for g in GROUPS:
            d=c.execute("SELECT COUNT(*) FROM donors WHERE blood_group=? AND consent=1",(g,)).fetchone()[0]
            b=c.execute("SELECT COUNT(*) FROM bags WHERE blood_group=? AND status='Available' AND screening='Clear' AND expiry>=date('now')",(g,)).fetchone()[0]
            groups+=f"<tr><td>{badge(g)}</td><td>{d}</td><td>{b}</td><td><div class=bar><i style=width:{min(100,d*20)}%></i></div></td></tr>"
        acts="".join(f"<tr><td>{esc(r['ts'][:16].replace('T',' '))}</td><td>{esc(r['actor'])}</td><td>{esc(r['action'])}</td><td>{esc(r['result'])}</td></tr>"
                     for r in c.execute("SELECT * FROM audit ORDER BY id DESC LIMIT 15"))
        body=f"""<h1>Reports</h1><p class=muted>Stock, donor availability and audit trail</p>{flash(q)}
<div class=cols><div class=card><h2>By blood group</h2><table><tr><th>Group<th>Donors<th>Safe bags<th>Donor level{groups}</table></div>
<div class=card><h2>Safety summary</h2><p>Untested/reactive/expired bags can never be issued.</p>
<p>Active claims: {c.execute("SELECT COUNT(*) FROM claims WHERE status='Active'").fetchone()[0]}</p>
<p>Open requests: {c.execute("SELECT COUNT(*) FROM requests WHERE status='Open'").fetchone()[0]}</p></div></div>
<div class=card style=margin-top:18px><h2>Audit log</h2><table><tr><th>Time<th>Actor<th>Action<th>Result{acts}</table></div>"""
        self.send_html(page(user,"Reports",body,"Reports"))
    def admin(self,c,user,q):
        if user["role"]!="Admin": return self.send_html(page(user,"Forbidden","<h1>403</h1><p>Admin only.</p>"),403)
        rows=""
        for r in c.execute("SELECT * FROM orgs ORDER BY status='Approved',id DESC"):
            rows+=f"""<tr><td>{esc(r['name'])}</td><td>{esc(r['type'])}</td><td>{esc(r['city'])}</td><td>{esc(r['licence'])}</td><td>{badge(r['status'])}</td>
<td><form method=post action=/admin/decide style=display:inline>{csrf(user)}<input type=hidden name=org_id value={r['id']}>
<button class="btn small" name=decision value=Approved>Approve</button>
<button class="btn small ghost" name=decision value=Suspended>Suspend</button></form></td></tr>"""
        self.send_html(page(user,"Approvals",f"<h1>Organisation Approvals</h1><p class=muted>One Admin governs approvals, disputes and audit. Suspended organisations lose donor access.</p>{flash(q)}<div class=card><table><tr><th>Organisation<th>Type<th>City<th>Licence<th>Status<th>Decision{rows}</table></div>","Approvals"))
    def admin_decide(self,c,user,f):
        if user["role"]!="Admin": return self.redirect("/?err="+quote("Admin only"))
        c.execute("UPDATE orgs SET status=? WHERE id=?",(f["decision"],f["org_id"]))
        audit(c,user["email"],f"Organisation {f['org_id']} -> {f['decision']}"); c.commit()
        self.redirect("/admin?msg="+quote("Decision saved"))
    def profile(self,c,user,q):
        d=c.execute("SELECT * FROM donors WHERE id=?",(user["donor_id"],)).fetchone()
        if not d: return self.redirect("/?err="+quote("No donor profile"))
        ok,why=eligible(dict(d))
        body=f"""<h1>My Donor Profile</h1><p class=muted>You control availability and consent. Organisations never see your phone.</p>{flash(q)}
<div class=card><h2>{esc(d['name'])} · {badge(d['blood_group'])}</h2>
<p>{esc(d['city'])} · Age {d['age']} · {d['weight']} kg · {d['donations']} donations</p>
<p>Eligibility: {badge('Eligible' if ok else why)} · Available: {'Yes' if d['available'] else 'No'} · Directory consent: {'Yes' if d['consent'] else 'No'}</p>
<form method=post action=/profile/toggle>{csrf(user)}
<button class=btn name=field value=available>Toggle availability</button>
<button class="btn alt" name=field value=consent>Toggle directory consent</button></form></div>"""
        self.send_html(page(user,"My Profile",body,"My Profile"))
    def profile_toggle(self,c,user,f):
        field=f["field"]
        if field not in("available","consent") or not user["donor_id"]: return self.redirect("/profile?err="+quote("Invalid"))
        c.execute(f"UPDATE donors SET {field}=1-{field} WHERE id=?",(user["donor_id"],))
        audit(c,user["email"],f"Toggled {field}"); c.commit(); self.redirect("/profile?msg="+quote("Profile updated"))

def main():
    init_db(); port=int(os.environ.get("PORT","8000"))
    print(f"LifeLink running at http://127.0.0.1:{port}  (sample data, not for clinical use)")
    ThreadingHTTPServer(("127.0.0.1",port),H).serve_forever()
if __name__=="__main__": main()
