"""Small localhost web server for the QC demo."""
import argparse
from contextlib import closing
import csv
import html
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
from pathlib import Path
import re
import sqlite3
from urllib.parse import urlsplit
import labflow as lf

ROOT=Path(__file__).resolve().parent
ASSETS={"/":("index.html","text/html"),"/style.css":("style.css","text/css"),"/app.js":("app.js","text/javascript")}


def result_report(db, run_id):
    d=lf.run_detail(db,run_id)
    info=d["info"]
    if info["status"]!="Reviewed":
        raise ValueError("Complete independent review before printing the summary.")
    esc=lambda x:html.escape(str(x if x is not None else "—"))
    fields=[("Sample",info["sample"]),("Batch",info["batch"]),("Product",info["product"]),("Test",info["method"]),
            ("Workflow version",info["workflow_version"]),("Specification version",info["spec_version"]),
            ("Lower limit",info["lower_limit"]),("Upper limit",info["upper_limit"]),("Raw result",d["result"]["raw_value"]),
            ("Calculation factor",d["spec"]["factor"]),("Calculation offset",d["spec"]["offset"]),
            ("Calculated result",info["result"]),("Unit",info["unit"]),("Outcome",info["outcome"]),
            ("Reviewed at",info["completed_at"])]
    field_html="".join(f"<tr><th>{esc(k)}</th><td>{esc(v)}</td></tr>" for k,v in fields)
    steps="".join(f'<tr><td>{esc(s["label"])}</td><td>{esc(s["completed_by"])}</td><td>{esc(s["completed_at"])}</td><td>{esc(s["note"])}</td></tr>' for s in d["steps"])
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Test summary {esc(info["sample"])}</title>
<style>body{{font:14px system-ui,sans-serif;color:#233647;max-width:900px;margin:32px auto;padding:0 18px}}h1{{border-bottom:2px solid #367b83;padding-bottom:14px}}table{{border-collapse:collapse;width:100%;margin:15px 0 30px}}td,th{{padding:10px;border-bottom:1px solid #dce4e7;text-align:left;overflow-wrap:anywhere}}th{{background:#f3f6f8}}p{{line-height:1.5}}@media print{{body{{margin:0}}}}</style></head><body>
<h1>LabFlow · Reviewed test summary</h1><p>Fictional QC records. This is a test-level report, not a Certificate of Analysis or a batch release decision.</p>
<table>{field_html}</table><h2>Execution record</h2><table><thead><tr><th>Step</th><th>By</th><th>Date/time (UTC)</th><th>Observation</th></tr></thead><tbody>{steps}</tbody></table>
<p>Outside-specification results require an appropriate investigation outside this demo.</p></body></html>"""


def csv_report(d):
    stream=io.StringIO(newline="")
    writer=csv.DictWriter(stream,fieldnames=d["columns"]);writer.writeheader()
    for row in d["rows"]:
        # Spreadsheet programs may treat text starting with '=' as a formula.
        safe={k:("'"+v if isinstance(v,str) and v.lstrip().startswith(("=","+","-","@")) else v) for k,v in row.items()}
        writer.writerow(safe)
    return stream.getvalue().encode("utf-8")


def handler_for(path):
    class Handler(BaseHTTPRequestHandler):
        def respond(self,status,data,kind,disposition=None):
            self.send_response(status);self.send_header("Content-Type",kind)
            self.send_header("Content-Length",str(len(data)));self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Content-Security-Policy","default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self'; object-src 'none'; frame-ancestors 'none'")
            if disposition:self.send_header("Content-Disposition",disposition)
            self.end_headers();self.wfile.write(data)

        def api(self,status,data):
            self.respond(status,json.dumps(data,allow_nan=False,ensure_ascii=False).encode("utf-8"),"application/json; charset=utf-8")

        def local(self):
            host=self.headers.get("Host","")
            return host.split(":")[0] in ("127.0.0.1","localhost") and self.headers.get("Origin") in (None,"http://"+host)

        def do_GET(self):
            if not self.local():self.api(403,{"error":"Local requests only."});return
            route=urlsplit(self.path).path
            try:
                if route in ASSETS:
                    name,kind=ASSETS[route]
                    self.respond(200,(ROOT/"web"/name).read_bytes(),kind+"; charset=utf-8");return
                with closing(lf.connect(path)) as db:
                    if route=="/api/overview":self.api(200,lf.overview(db))
                    elif re.fullmatch(r"/api/tests/\d+",route):self.api(200,lf.run_detail(db,int(route.split("/")[-1])))
                    elif re.fullmatch(r"/api/changes/\d+",route):self.api(200,lf.change_detail(db,int(route.split("/")[-1])))
                    elif re.fullmatch(r"/api/reports/[a-z-]+",route):self.api(200,lf.report(db,route.split("/")[-1]))
                    elif re.fullmatch(r"/reports/[a-z-]+\.csv",route):
                        key=route.split("/")[-1][:-4]
                        self.respond(200,csv_report(lf.report(db,key)),"text/csv; charset=utf-8",f'attachment; filename="{key}.csv"')
                    elif re.fullmatch(r"/reports/test/\d+",route):
                        self.respond(200,result_report(db,int(route.split("/")[-1])).encode(),"text/html; charset=utf-8")
                    else:self.api(404,{"error":"Not found."})
            except (ValueError,sqlite3.Error) as exc:self.api(400,{"error":str(exc)})

        def do_POST(self):
            if not self.local():self.api(403,{"error":"Local requests only."});return
            try:
                length=int(self.headers.get("Content-Length","0"))
                if self.headers.get_content_type()!="application/json" or not 0<length<=65536:
                    raise ValueError("Expected a JSON request up to 64 KiB.")
                data=json.loads(self.rfile.read(length))
                if not isinstance(data,dict):raise ValueError("Expected an object.")
                actor=data.get("actor_id")
                if type(actor) is not int:raise ValueError("Select a demo user.")
                route=urlsplit(self.path).path
                with closing(lf.connect(path)) as db,db:
                    # Serialize changes so two requests cannot activate competing versions.
                    db.execute("BEGIN IMMEDIATE")
                    if route=="/api/samples":result={"runs":lf.create_sample(db,actor,data)}
                    elif re.fullmatch(r"/api/tests/\d+/step",route):
                        result=lf.finish_step(db,actor,int(route.split("/")[3]),data)
                    elif route=="/api/changes":result={"id":lf.propose(db,actor,data)}
                    elif re.fullmatch(r"/api/changes/\d+/(validate|review|implement)",route):
                        _,_,_,change,action=route.split("/")
                        change=int(change)
                        if action=="validate":lf.record_validation(db,actor,change,data)
                        elif action=="review":lf.review_change(db,actor,change,data)
                        else:lf.implement_change(db,actor,change)
                        result=lf.change_detail(db,change)
                    else:self.api(404,{"error":"Not found."});return
                self.api(200,result)
            except (ValueError,TypeError,KeyError,sqlite3.Error) as exc:self.api(400,{"error":str(exc)})
    return Handler


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port",type=int,default=8000)
    parser.add_argument("--db",type=Path,default=ROOT/"labflow.db")
    args=parser.parse_args();lf.initialise(args.db)
    with ThreadingHTTPServer(("127.0.0.1",args.port),handler_for(args.db)) as server:
        print(f"LabFlow: http://127.0.0.1:{args.port}",flush=True)
        try:server.serve_forever()
        except KeyboardInterrupt:pass


if __name__=="__main__":main()
