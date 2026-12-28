import os, sys, tempfile, threading
sys.path.insert(0, os.path.join(os.path.dirname(__file__),".."))
import app
from datetime import date, timedelta

def fresh():
    fd,path=tempfile.mkstemp(suffix=".db"); os.close(fd); os.unlink(path)
    app.init_db(path,seed=True); return app.connect(path),path

def test_compatibility_matrix():
    assert app.compatible("O-","AB+") and app.compatible("AB+","AB+")
    assert not app.compatible("AB+","O-") and not app.compatible("A+","A-")
    assert app.compatible("O-","O-")

def test_eligibility_cooldown_and_consent():
    base=dict(age=30,weight=70,available=1,consent=1,last_donation=None)
    assert app.eligible(base)[0]
    assert not app.eligible({**base,"consent":0})[0]
    assert not app.eligible({**base,"age":17})[0]
    recent=(date.today()-timedelta(days=10)).isoformat()
    assert not app.eligible({**base,"last_donation":recent})[0]

def test_atomic_claim_one_winner_concurrency():
    c,path=fresh(); results=[]
    def worker(org):
        cc=app.connect(path); results.append(app.claim_donor(cc,1,1,org)[0]); cc.close()
    ts=[threading.Thread(target=worker,args=(i,)) for i in (1,2,1,2,1,2)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert results.count(True)==1 and results.count(False)==5

def test_claim_incompatible_and_no_consent_blocked():
    c,_=fresh()
    assert not app.claim_donor(c,1,3,1)[0]      # A+ donor for O- request
    assert not app.claim_donor(c,2,5,1)[0]      # AB+ incompatible + no consent

def test_bag_hard_stops():
    c,_=fresh()
    assert not app.bag_transition(c,3,"release")[0]   # pending screening
    assert not app.bag_transition(c,4,"release")[0]   # reactive
    assert not app.bag_transition(c,5,"reserve")[0]   # expired
    assert not app.bag_transition(c,1,"issue")[0]     # not crossmatched
    assert app.bag_transition(c,1,"reserve","O-")[0]
    assert not app.bag_transition(c,1,"reserve","O-")[0]  # double reserve
    assert app.bag_transition(c,1,"crossmatch")[0]
    assert app.bag_transition(c,1,"issue")[0]
    assert not app.bag_transition(c,1,"issue")[0]     # double issue

def test_reserve_incompatible_blocked():
    c,_=fresh(); assert not app.bag_transition(c,2,"reserve","O-")[0]

def test_matching_exact_first_and_excludes_incompatible():
    c,_=fresh(); req=dict(c.execute("SELECT * FROM requests WHERE id=1").fetchone())
    m=app.matched_donors(c,req)
    assert m and m[0][1]["blood_group"]=="O-"
    assert all(app.compatible(d["blood_group"],"O-") for _,d,_,_ in m)

def test_password_hashing():
    h=app.hash_pw("Secret@123"); assert "Secret" not in h
    assert app.check_pw("Secret@123",h) and not app.check_pw("wrong",h)

def test_seed_roles_and_pending_orgs():
    c,_=fresh()
    roles={r[0] for r in c.execute("SELECT role FROM users")}
    assert roles=={"Admin","Hospital","Blood Bank","Donation Camp","Donor"}
    assert c.execute("SELECT COUNT(*) FROM orgs WHERE status='Pending'").fetchone()[0]==2

def test_directory_consent_excludes_withdrawn():
    c,_=fresh()
    ids=[r[0] for r in c.execute("SELECT id FROM donors WHERE consent=1")]
    assert 5 not in ids

def test_audit_written_on_claim():
    c,_=fresh(); assert app.claim_donor(c,1,2,1)[0]
    assert c.execute("SELECT COUNT(*) FROM audit WHERE action LIKE 'Claimed donor%'").fetchone()[0]==1

def test_sql_injection_stored_as_data():
    c,_=fresh(); evil="x'); DROP TABLE donors;--"
    c.execute("INSERT INTO donors(name,city,blood_group,age,weight) VALUES(?,?,?,?,?)",(evil,"Layyah","O-",30,70)); c.commit()
    assert c.execute("SELECT name FROM donors WHERE name=?",(evil,)).fetchone()[0]==evil
    assert c.execute("SELECT COUNT(*) FROM donors").fetchone()[0]>=9
