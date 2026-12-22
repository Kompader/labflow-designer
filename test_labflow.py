import tempfile
import unittest
from pathlib import Path
from contextlib import closing
import sqlite3
import json
import threading
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from http.server import ThreadingHTTPServer

import labflow as lf
from app import handler_for, result_report


class LabFlowTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/"test.db"
        lf.initialise(self.path)
        self.db=lf.connect(self.path)

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def spec_change(self, **args):
        s=next(x for x in lf.overview(self.db)["specifications"] if x["product_id"]==1 and x["method_id"]==1)
        data={"kind":"specification","target_id":s["id"],"base_id":s["active_id"],"reason":"Demo revision",
              "impact":"Future assay tests","risk":"medium","lower_limit":"97","upper_limit":"103",
              "unit":"%","factor":"1","offset":"0",**args}
        with self.db:
            return lf.propose(self.db,2,data)

    def pass_and_approve(self,change):
        with self.db:
            for v in lf.change_detail(self.db,change)["checks"]:
                lf.record_validation(self.db,1,change,{"check_id":v["id"],"outcome":"pass","evidence":"Synthetic test observation"})
            lf.review_change(self.db,3,change,{"decision":"approved","note":"Example checks reviewed"})

    def test_initial_data(self):
        info=lf.overview(self.db)
        self.assertEqual(len(info["tests"]),3)
        self.assertEqual({x["status"] for x in info["tests"]},{"Reviewed","Awaiting review","In progress"})
        self.assertEqual(self.db.execute("PRAGMA foreign_key_check").fetchall(),[])

    def test_inclusive_limits_and_calculation(self):
        spec={"lower_limit":"95","upper_limit":"105","factor":"2","offset":"1"}
        self.assertEqual(lf.evaluate("47",spec),("95","WITHIN"))
        self.assertEqual(lf.evaluate("52",spec),("105","WITHIN"))
        self.assertEqual(lf.evaluate("52.001",spec)[1],"OUTSIDE")
        self.assertEqual(lf.evaluate("46.999",spec)[1],"OUTSIDE")

    def test_invalid_spec(self):
        for changes in ({"lower_limit":"105","upper_limit":"95"},{"lower_limit":"","upper_limit":""},{"factor":"NaN"},{"factor":"0"}):
            with self.subTest(changes=changes),self.assertRaises(ValueError):
                self.spec_change(**changes)

    def test_order_and_role(self):
        d=lf.run_detail(self.db,3)
        with self.assertRaisesRegex(ValueError,"next pending"):
            lf.finish_step(self.db,1,3,{"step_id":d["steps"][2]["id"],"note":"skip","raw_value":"98"})
        with self.assertRaisesRegex(ValueError,"role"):
            lf.finish_step(self.db,3,3,{"step_id":d["steps"][0]["id"],"note":"wrong user"})

    def test_equipment_overdue(self):
        d=lf.run_detail(self.db,3)
        with self.db:lf.finish_step(self.db,1,3,{"step_id":d["steps"][0]["id"],"note":"Checked"})
        with self.assertRaisesRegex(ValueError,"overdue"):
            lf.finish_step(self.db,1,3,{"step_id":d["steps"][1]["id"],"note":"Test","instrument_id":3})

    def test_oos_review_acknowledgement(self):
        d=lf.run_detail(self.db,2)
        with self.assertRaisesRegex(ValueError,"Acknowledge"):
            lf.finish_step(self.db,3,2,{"step_id":d["steps"][-1]["id"],"note":"Reviewed"})
        with self.db:lf.finish_step(self.db,3,2,{"step_id":d["steps"][-1]["id"],"note":"Flagged for investigation","acknowledge_oos":True})
        self.assertEqual(lf.run_detail(self.db,2)["info"]["outcome"],"OUTSIDE")
        self.assertEqual(lf.run_detail(self.db,2)["info"]["status"],"Reviewed")
        self.assertIn("not a Certificate of Analysis",result_report(self.db,2))

    def test_report_not_available_before_review(self):
        with self.assertRaisesRegex(ValueError,"review"):
            result_report(self.db,2)

    def test_change_validation_and_activation(self):
        c=self.spec_change()
        with self.assertRaisesRegex(ValueError,"must pass"):
            lf.review_change(self.db,3,c,{"decision":"approved","note":"No evidence"})
        with self.assertRaisesRegex(ValueError,"approved"):
            lf.implement_change(self.db,2,c)
        self.pass_and_approve(c)
        with self.assertRaisesRegex(ValueError,"role"):
            lf.implement_change(self.db,3,c)
        with self.db:lf.implement_change(self.db,2,c)
        self.assertEqual(lf.change_detail(self.db,c)["status"],"implemented")
        self.assertEqual(lf.change_detail(self.db,c)["before"]["state"],"retired")
        self.assertEqual(lf.change_detail(self.db,c)["after"]["state"],"active")

    def test_historical_version_is_pinned(self):
        before=lf.run_detail(self.db,1)
        c=self.spec_change(lower_limit="99",upper_limit="102")
        self.pass_and_approve(c)
        with self.db:
            lf.implement_change(self.db,2,c)
            run=lf.create_sample(self.db,1,{"batch_id":1,"code":"S-100","methods":[1]})[0]
        old=lf.run_detail(self.db,1);new=lf.run_detail(self.db,run)
        self.assertEqual(old["spec"]["id"],before["spec"]["id"])
        self.assertEqual(old["info"]["outcome"],"WITHIN")
        self.assertEqual(new["spec"]["lower_limit"],"99")
        self.assertEqual(lf.evaluate("98.7",new["spec"])[1],"OUTSIDE")

    def test_stale_approval_cannot_activate(self):
        first=self.spec_change();second=self.spec_change(lower_limit="98")
        self.pass_and_approve(first);self.pass_and_approve(second)
        with self.db:lf.implement_change(self.db,2,first)
        with self.assertRaisesRegex(ValueError,"no longer active"):
            lf.implement_change(self.db,2,second)

    def test_workflow_change_preserves_existing_steps(self):
        w=lf.overview(self.db)["workflows"][0]
        steps=[{k:r[k] for k in ("kind","label","instructions")} for r in w["steps"]]
        steps.insert(1,{"kind":"check","label":"Check worksheet","instructions":"Verify worksheet reference."})
        with self.db:
            c=lf.propose(self.db,2,{"kind":"workflow","target_id":w["id"],"base_id":w["active_id"],
                "reason":"Add check","impact":"New tests only","risk":"low","steps":steps})
        self.pass_and_approve(c)
        with self.db:
            lf.implement_change(self.db,2,c)
            run=lf.create_sample(self.db,1,{"batch_id":2,"code":"S-101","methods":[1]})[0]
        self.assertEqual(len(lf.run_detail(self.db,1)["steps"]),4)
        self.assertEqual(len(lf.run_detail(self.db,run)["steps"]),5)
        self.assertEqual(lf.run_detail(self.db,run)["steps"][1]["label"],"Check worksheet")

    def test_invalid_workflow(self):
        with self.assertRaises(ValueError):lf.validate_steps([{"kind":"review","label":"Review","instructions":"Review"}]*2)

    def test_audit_and_result_immutability(self):
        with self.assertRaises(sqlite3.IntegrityError):self.db.execute("DELETE FROM audit_log")
        self.db.rollback()
        with self.assertRaises(sqlite3.IntegrityError):self.db.execute("UPDATE results SET calculated_value='100'")
        self.db.rollback()
        with self.assertRaises(sqlite3.IntegrityError):self.db.execute("UPDATE specification_versions SET lower_limit='0'")
        self.db.rollback()

    def test_report_queries(self):
        for key in lf.REPORTS:
            r=lf.report(self.db,key)
            self.assertTrue(r["columns"])
        self.assertEqual(len(lf.report(self.db,"outside-spec")["rows"]),1)
        self.assertEqual(len(lf.report(self.db,"awaiting-review")["rows"]),1)

    def test_http_round_trip(self):
        server=ThreadingHTTPServer(("127.0.0.1",0),handler_for(self.path))
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        base=f"http://127.0.0.1:{server.server_port}"
        try:
            with urlopen(base) as r:self.assertIn(b"LabFlow",r.read())
            with urlopen(base+"/api/overview") as r:self.assertEqual(len(json.load(r)["tests"]),3)
            req=Request(base+"/api/samples",data=json.dumps({"actor_id":1,"batch_id":1,"code":"HTTP-001","methods":[1,2]}).encode(),headers={"Content-Type":"application/json"})
            with urlopen(req) as r:self.assertEqual(len(json.load(r)["runs"]),2)
            with urlopen(base+"/reports/test-register.csv") as r:self.assertIn(b"HTTP-001",r.read())
            with urlopen(base+"/reports/test/1") as r:self.assertIn(b"Reviewed test summary",r.read())
        finally:
            server.shutdown();server.server_close();thread.join()


if __name__=="__main__":unittest.main()
