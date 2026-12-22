"""Database and workflow rules. The web layer just calls these functions."""
from contextlib import closing
from datetime import datetime, timezone, date, timedelta
from decimal import Decimal, InvalidOperation, localcontext
import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def rows(db, sql, params=()):
    return [dict(row) for row in db.execute(sql, params)]


def one(db, sql, params=()):
    row = db.execute(sql, params).fetchone()
    if row is None:
        raise ValueError("Record not found.")
    return dict(row)


def required(value, name, limit=500):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
        raise ValueError(f"{name} must contain 1 to {limit} characters.")
    return value.strip()


def number(value, name, optional=False):
    if optional and value in (None, ""):
        return None
    try:
        n = Decimal(str(value))
        if not n.is_finite() or abs(n) > Decimal("1000000000") or n.as_tuple().exponent < -8:
            raise ValueError()
        return n
    except (InvalidOperation, ValueError):
        raise ValueError(f"{name} must be a finite number (up to 8 decimal places).") from None


def user(db, actor, roles=None):
    u = one(db, "SELECT * FROM users WHERE id=?", (actor,))
    if roles and u["role"] not in roles:
        raise ValueError("Switch to the appropriate demo role for this action.")
    return u


def audit(db, actor, event, entity, entity_id, detail):
    db.execute("INSERT INTO audit_log(at,actor_id,event,entity,entity_id,detail) VALUES(?,?,?,?,?,?)",
               (now(), actor, event, entity, entity_id, json.dumps(detail, ensure_ascii=False)))


def insert(db, sql, params):
    return db.execute(sql, params).lastrowid


def validate_steps(steps):
    if not isinstance(steps, list) or not 2 <= len(steps) <= 20:
        raise ValueError("A workflow needs 2 to 20 steps.")
    cleaned = []
    for step in steps:
        if not isinstance(step, dict) or step.get("kind") not in {"check", "equipment", "measurement", "review"}:
            raise ValueError("Unknown step type.")
        cleaned.append((step["kind"], required(step.get("label"), "Step name", 80),
                        required(step.get("instructions"), "Instructions", 500)))
    kinds = [s[0] for s in cleaned]
    if kinds.count("measurement") != 1 or kinds.count("review") != 1 or kinds[-1] != "review":
        raise ValueError("Use exactly one measurement and one final review step.")
    return cleaned


def validate_spec(data):
    low = number(data.get("lower_limit"), "Lower limit", True)
    high = number(data.get("upper_limit"), "Upper limit", True)
    if low is None and high is None:
        raise ValueError("At least one limit is required.")
    if low is not None and high is not None and low > high:
        raise ValueError("Lower limit cannot exceed upper limit.")
    factor = number(data.get("factor"), "Factor")
    offset = number(data.get("offset"), "Offset")
    if factor <= 0:
        raise ValueError("Calculation factor must be positive.")
    return (None if low is None else str(low), None if high is None else str(high),
            required(data.get("unit"), "Unit", 20), str(factor), str(offset))


def evaluate(raw, spec):
    # Compare the unrounded decimal result with the stored limits.
    with localcontext() as ctx:
        ctx.prec = 50
        value = number(raw, "Raw result") * Decimal(spec["factor"]) + Decimal(spec["offset"])
    low = spec["lower_limit"]
    high = spec["upper_limit"]
    passed = (low is None or value >= Decimal(low)) and (high is None or value <= Decimal(high))
    return format(value, "f"), "WITHIN" if passed else "OUTSIDE"


def create_sample(db, actor, data):
    user(db, actor, {"analyst"})
    batch = one(db, "SELECT * FROM batches WHERE id=?", (data.get("batch_id"),))
    code = required(data.get("code"), "Sample code", 50)
    method_ids = data.get("methods")
    if not isinstance(method_ids, list) or not method_ids or len(set(method_ids)) != len(method_ids):
        raise ValueError("Choose one or more distinct tests.")
    # Pin the current approved versions at registration, not when a result arrives.
    versions = []
    for method in method_ids:
        spec = one(db, """SELECT sv.id FROM specifications s JOIN specification_versions sv ON sv.specification_id=s.id
                         WHERE s.product_id=? AND s.method_id=? AND sv.state='active'""",
                   (batch["product_id"], method))
        wf = one(db, """SELECT wv.id FROM workflows w JOIN workflow_versions wv ON wv.workflow_id=w.id
                       WHERE w.method_id=? AND wv.state='active'""", (method,))
        versions.append((method, wf["id"], spec["id"]))
    sample = insert(db, "INSERT INTO samples(batch_id,code,received_at,received_by) VALUES(?,?,?,?)",
                    (batch["id"], code, now(), actor))
    runs = []
    for method, wf, spec in versions:
        run = insert(db, """INSERT INTO test_runs(sample_id,method_id,workflow_version_id,specification_version_id,created_at)
                            VALUES(?,?,?,?,?)""", (sample, method, wf, spec, now()))
        runs.append(run)
        audit(db, actor, "test assigned", "test", run, {"workflow_version_id":wf,"specification_version_id":spec})
    audit(db, actor, "sample registered", "sample", sample, {"code":code,"batch":batch["code"]})
    return runs


def run_detail(db, run_id):
    info = one(db, "SELECT * FROM test_overview WHERE run_id=?", (run_id,))
    run = one(db, "SELECT * FROM test_runs WHERE id=?", (run_id,))
    steps = rows(db, """SELECT ws.*,sr.completed_at,sr.note,u.name AS completed_by,i.name AS instrument
                      FROM workflow_steps ws LEFT JOIN step_records sr ON sr.step_id=ws.id AND sr.run_id=?
                      LEFT JOIN users u ON u.id=sr.actor_id LEFT JOIN instruments i ON i.id=sr.instrument_id
                      WHERE ws.version_id=? ORDER BY ws.position""", (run_id,run["workflow_version_id"]))
    spec = one(db, "SELECT * FROM specification_versions WHERE id=?", (run["specification_version_id"],))
    result = rows(db, "SELECT * FROM results WHERE run_id=?", (run_id,))
    return {"info":info, "steps":steps, "spec":spec, "result":result[0] if result else None}


def finish_step(db, actor, run_id, data):
    detail = run_detail(db, run_id)
    step = next((s for s in detail["steps"] if s["completed_at"] is None), None)
    if not step or step["id"] != data.get("step_id"):
        raise ValueError("Complete the next pending step in order.")
    kind = step["kind"]
    user(db, actor, {"qa"} if kind=="review" else {"analyst"})
    note = required(data.get("note"), "Observation or review note")
    instrument = None
    if kind == "equipment":
        instrument = one(db, "SELECT * FROM instruments WHERE id=?", (data.get("instrument_id"),))
        if instrument["calibration_due"] < date.today().isoformat():
            raise ValueError("Selected equipment is overdue for calibration.")
    elif kind == "measurement":
        raw = number(data.get("raw_value"), "Raw result")
        value, outcome = evaluate(raw, detail["spec"])
        db.execute("""INSERT INTO results(run_id,raw_value,calculated_value,outcome,entered_by,entered_at)
                      VALUES(?,?,?,?,?,?)""", (run_id,str(raw),value,outcome,actor,now()))
        audit(db, actor, "result entered", "test", run_id, {"raw":str(raw),"calculated":value,"outcome":outcome})
    elif kind == "review":
        if detail["result"] is None or detail["result"]["entered_by"] == actor:
            raise ValueError("Review must be independent of result entry.")
        if detail["result"]["outcome"]=="OUTSIDE" and data.get("acknowledge_oos") is not True:
            raise ValueError("Acknowledge the outside-specification result; this does not release the batch.")
        db.execute("UPDATE test_runs SET completed_at=? WHERE id=?", (now(),run_id))
    db.execute("INSERT INTO step_records VALUES(?,?,?,?,?,?)",
               (run_id, step["id"], actor, now(), note, instrument["id"] if instrument else None))
    audit(db, actor, "step completed", "test", run_id, {"step":step["label"],"note":note})
    return run_detail(db, run_id)


def propose(db, actor, data):
    user(db, actor, {"configurator"})
    kind = data.get("kind")
    reason = required(data.get("reason"), "Reason")
    impact = required(data.get("impact"), "Impact assessment")
    risk = data.get("risk")
    if risk not in {"low","medium","high"}:
        raise ValueError("Select a risk level.")
    target = data.get("target_id")
    if kind == "workflow":
        base = one(db, "SELECT * FROM workflow_versions WHERE workflow_id=? AND state='active'", (target,))
        if data.get("base_id") != base["id"]:
            raise ValueError("The active workflow has changed. Reload the configuration.")
        steps = validate_steps(data.get("steps"))
        version = one(db, "SELECT MAX(version)+1 AS n FROM workflow_versions WHERE workflow_id=?", (target,))["n"]
        draft = insert(db, "INSERT INTO workflow_versions(workflow_id,version,state) VALUES(?,?,'draft')", (target,version))
        db.executemany("INSERT INTO workflow_steps(version_id,position,kind,label,instructions) VALUES(?,?,?,?,?)",
                       [(draft,i,*s) for i,s in enumerate(steps,1)])
        links = (base["id"],draft,None,None)
        cases = [("Step ordering","A test can only complete the next configured step."),
                 ("Review guard","A measurement is required and final review is separate from entry."),
                 ("Existing runs","Previously registered tests retain the original workflow version.")]
    elif kind == "specification":
        base = one(db, "SELECT * FROM specification_versions WHERE specification_id=? AND state='active'", (target,))
        if data.get("base_id") != base["id"]:
            raise ValueError("The active specification has changed. Reload the configuration.")
        spec = validate_spec(data)
        version = one(db, "SELECT MAX(version)+1 AS n FROM specification_versions WHERE specification_id=?", (target,))["n"]
        draft = insert(db, """INSERT INTO specification_versions(specification_id,version,state,lower_limit,upper_limit,unit,factor,offset)
                             VALUES(?,?,'draft',?,?,?,?,?)""", (target,version,*spec))
        links = (None,None,base["id"],draft)
        cases = [("Boundary values","Applicable lower and upper limits are inclusive."),
                 ("Outside and calculation","Calculated values beyond an applicable limit are flagged."),
                 ("Existing runs","Previously registered tests retain the original specification version.")]
    else:
        raise ValueError("Unknown change type.")
    change = insert(db, """INSERT INTO change_requests(kind,workflow_base,workflow_draft,specification_base,specification_draft,
                  reason,impact,risk,requested_by,requested_at,status) VALUES(?,?,?,?,?,?,?,?,?,?,'submitted')""",
                    (kind,*links,reason,impact,risk,actor,now()))
    db.executemany("INSERT INTO validation_checks(change_id,title,expected) VALUES(?,?,?)",
                   [(change,*c) for c in cases])
    audit(db, actor, "change submitted", "change", change, {"kind":kind,"base":base["version"],"proposed":version,"reason":reason})
    return change


def change_detail(db, change_id):
    c = one(db, """SELECT c.*,u.name AS requester,v.name AS reviewer FROM change_requests c
                 JOIN users u ON u.id=c.requested_by LEFT JOIN users v ON v.id=c.reviewed_by WHERE c.id=?""", (change_id,))
    if c["kind"]=="workflow":
        before = one(db, "SELECT * FROM workflow_versions WHERE id=?", (c["workflow_base"],))
        after = one(db, "SELECT * FROM workflow_versions WHERE id=?", (c["workflow_draft"],))
        for item in (before,after):
            item["steps"] = rows(db,"SELECT * FROM workflow_steps WHERE version_id=? ORDER BY position",(item["id"],))
    else:
        before = one(db, "SELECT * FROM specification_versions WHERE id=?", (c["specification_base"],))
        after = one(db, "SELECT * FROM specification_versions WHERE id=?", (c["specification_draft"],))
    c["before"],c["after"] = before,after
    c["checks"] = rows(db, "SELECT v.*,u.name AS tester FROM validation_checks v LEFT JOIN users u ON u.id=v.tested_by WHERE change_id=? ORDER BY v.id", (change_id,))
    return c


def record_validation(db, actor, change_id, data):
    user(db, actor, {"analyst","configurator"})
    c = change_detail(db, change_id)
    if c["status"]!="submitted":
        raise ValueError("Validation records are locked after review.")
    outcome = data.get("outcome")
    if outcome not in {"pass","fail"}:
        raise ValueError("Select pass or fail.")
    evidence = required(data.get("evidence"), "Validation evidence")
    check = one(db, "SELECT * FROM validation_checks WHERE id=? AND change_id=?", (data.get("check_id"),change_id))
    db.execute("UPDATE validation_checks SET outcome=?,evidence=?,tested_by=?,tested_at=? WHERE id=?",
               (outcome,evidence,actor,now(),check["id"]))
    audit(db, actor, "validation recorded","change",change_id,{"check":check["title"],"outcome":outcome,"evidence":evidence,
                                                              "previous_outcome":check["outcome"],"previous_evidence":check["evidence"]})


def review_change(db, actor, change_id, data):
    user(db, actor, {"qa"})
    c = change_detail(db, change_id)
    if c["status"]!="submitted" or c["requested_by"]==actor:
        raise ValueError("Only a submitted change may be independently reviewed.")
    decision = data.get("decision")
    if decision not in {"approved","rejected"}:
        raise ValueError("Select approve or reject.")
    if decision=="approved" and any(v["outcome"]!="pass" for v in c["checks"]):
        raise ValueError("Every required validation check must pass before approval.")
    note = required(data.get("note"), "Review note")
    db.execute("UPDATE change_requests SET status=?,reviewed_by=?,review_note=?,reviewed_at=? WHERE id=?",
               (decision,actor,note,now(),change_id))
    if decision=="rejected":
        table = "workflow_versions" if c["kind"]=="workflow" else "specification_versions"
        db.execute(f"UPDATE {table} SET state='rejected' WHERE id=?", (c["after"]["id"],))
    audit(db, actor, "change "+decision,"change",change_id,{"note":note})


def implement_change(db, actor, change_id):
    user(db, actor, {"configurator"})
    c = change_detail(db, change_id)
    if c["status"]!="approved":
        raise ValueError("Only approved changes can be implemented.")
    if c["before"]["state"]!="active" or c["after"]["state"]!="draft":
        raise ValueError("The base version is no longer active. Submit a new change against the current version.")
    table = "workflow_versions" if c["kind"]=="workflow" else "specification_versions"
    db.execute(f"UPDATE {table} SET state='retired' WHERE id=?", (c["before"]["id"],))
    db.execute(f"UPDATE {table} SET state='active' WHERE id=?", (c["after"]["id"],))
    db.execute("UPDATE change_requests SET status='implemented',implemented_at=? WHERE id=?", (now(),change_id))
    audit(db, actor, "change implemented","change",change_id,{"retired":c["before"]["version"],"activated":c["after"]["version"]})


REPORTS = {
    "test-register":("Test register","SELECT * FROM test_overview ORDER BY run_id DESC"),
    "outstanding":("Outstanding tests","SELECT * FROM test_overview WHERE status<>'Reviewed' ORDER BY created_at"),
    "awaiting-review":("Awaiting review","SELECT * FROM test_overview WHERE status='Awaiting review' ORDER BY created_at"),
    "outside-spec":("Outside specification","SELECT * FROM test_overview WHERE outcome='OUTSIDE' ORDER BY run_id"),
    "batch-summary":("Batch summary","SELECT * FROM batch_summary ORDER BY batch"),
    "turnaround":("Turnaround hours","SELECT * FROM turnaround ORDER BY run_id"),
    "equipment":("Equipment calibration","SELECT * FROM calibration_status ORDER BY calibration_due"),
    "changes":("Change requests","SELECT * FROM change_summary ORDER BY id DESC"),
    "audit":("Audit history","SELECT a.id,a.at,u.name AS actor,a.event,a.entity,a.entity_id,a.detail FROM audit_log a JOIN users u ON u.id=a.actor_id ORDER BY a.id DESC")
}


def report(db, key):
    if key not in REPORTS:
        raise ValueError("Unknown report.")
    title, sql = REPORTS[key]
    cursor = db.execute(sql)
    return {"name": title,"sql":sql,"columns":[d[0] for d in cursor.description],"rows":[dict(r) for r in cursor]}


def overview(db):
    workflows = rows(db, """SELECT w.*,m.name AS method,wv.id AS active_id,wv.version
                       FROM workflows w JOIN methods m ON m.id=w.method_id
                       JOIN workflow_versions wv ON wv.workflow_id=w.id AND wv.state='active' ORDER BY w.id""")
    for w in workflows:
        w["steps"] = rows(db,"SELECT * FROM workflow_steps WHERE version_id=? ORDER BY position",(w["active_id"],))
        w["versions"] = rows(db,"SELECT id,version,state FROM workflow_versions WHERE workflow_id=? ORDER BY version DESC",(w["id"],))
    specs = rows(db, """SELECT s.*,p.name AS product,m.name AS method,sv.id AS active_id,sv.version,sv.lower_limit,sv.upper_limit,sv.unit,sv.factor,sv.offset
                      FROM specifications s JOIN products p ON p.id=s.product_id JOIN methods m ON m.id=s.method_id
                      JOIN specification_versions sv ON sv.specification_id=s.id AND sv.state='active' ORDER BY p.name,m.name""")
    for s in specs:
        s["versions"] = rows(db,"SELECT * FROM specification_versions WHERE specification_id=? ORDER BY version DESC",(s["id"],))
    return {"users":rows(db,"SELECT * FROM users ORDER BY id"),"batches":rows(db,"SELECT b.*,p.name AS product FROM batches b JOIN products p ON p.id=b.product_id ORDER BY b.code"),
            "workflows":workflows,"specifications":specs,"tests":report(db,"test-register")["rows"],
            "instruments":rows(db,"SELECT i.*,cs.status FROM instruments i JOIN calibration_status cs ON cs.name=i.name ORDER BY i.id"),
            "changes":report(db,"changes")["rows"],"reports":[{"id":k,"name":v[0]} for k,v in REPORTS.items()]}


def seed(db):
    db.executemany("INSERT INTO users VALUES(?,?,?)",[(1,"Sophie (analyst)","analyst"),(2,"Alex (configuration)","configurator"),(3,"Robin (QA)","qa")])
    db.executemany("INSERT INTO products VALUES(?,?)",[(1,"Paracetamol 500 mg"),(2,"Ibuprofen 200 mg")])
    db.executemany("INSERT INTO batches VALUES(?,?,?)",[(1,1,"PAR-26001"),(2,1,"PAR-26002"),(3,2,"IBU-26001")])
    db.executemany("INSERT INTO methods VALUES(?,?)",[(1,"Assay"),(2,"Dissolution")])
    today=date.today()
    db.executemany("INSERT INTO instruments VALUES(?,?,?)",[(1,"HPLC-01",(today+timedelta(days=90)).isoformat()),
        (2,"Dissolution bath-01",(today+timedelta(days=45)).isoformat()),(3,"HPLC-02",(today-timedelta(days=4)).isoformat())])
    for method,title in [(1,"Assay workflow"),(2,"Dissolution workflow")]:
        wf = insert(db,"INSERT INTO workflows(method_id,name) VALUES(?,?)",(method,title))
        version = insert(db,"INSERT INTO workflow_versions(workflow_id,version,state) VALUES(?,1,'active')",(wf,))
        steps = [("check","Confirm sample identity","Check sample and batch labels against the work order."),
                 ("equipment","Verify equipment","Select an instrument with current calibration."),
                 ("measurement","Enter measurement","Record the fictional analytical measurement from the applicable method."),
                 ("review","Independent result review","Review the measurement, calculation, specification version and any outside-specification flag.")]
        db.executemany("INSERT INTO workflow_steps(version_id,position,kind,label,instructions) VALUES(?,?,?,?,?)",
                       [(version,i,*s) for i,s in enumerate(steps,1)])
    for product,method,lo,hi in [(1,1,"95","105"),(1,2,"80",None),(2,1,"95","105")]:
        spec = insert(db,"INSERT INTO specifications(product_id,method_id) VALUES(?,?)",(product,method))
        db.execute("INSERT INTO specification_versions(specification_id,version,state,lower_limit,upper_limit,unit,factor,offset) VALUES(?,1,'active',?,?,?,'1','0')",
                   (spec,lo,hi,"%"))
    for code,batch,raw,complete in [("S-001",1,"98.7",True),("S-002",2,"93.6",False),("S-003",3,None,False)]:
        run = create_sample(db,1,{"batch_id":batch,"code":code,"methods":[1]})[0]
        if raw is None: continue
        for step in run_detail(db,run)["steps"][:3]:
            finish_step(db,1,run,{"step_id":step["id"],"note":"Fictional demo record","instrument_id":1,"raw_value":raw})
        if complete:
            step=run_detail(db,run)["steps"][-1]
            finish_step(db,3,run,{"step_id":step["id"],"note":"Demo measurement reviewed."})


def initialise(path):
    with closing(connect(path)) as db:
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='users'").fetchone():
            return
        db.executescript((ROOT/"sql/schema.sql").read_text())
        db.executescript((ROOT/"sql/reports.sql").read_text())
        with db: seed(db)
