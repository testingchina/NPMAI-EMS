import os as _o
REPO = _o.environ.get("REPO") or _o.path.abspath(_o.path.join(_o.path.dirname(_o.path.abspath(__file__)), "..", ".."))
import json, os, re, subprocess, sys, tempfile, threading, warnings, glob
from http.server import BaseHTTPRequestHandler, HTTPServer
warnings.filterwarnings("ignore")
import pgserver, psycopg2

STUBS = """
CREATE FUNCTION by_range(col name, iv interval) RETURNS int LANGUAGE sql AS 'select 1';
CREATE FUNCTION create_hypertable(rel regclass, dim int, if_not_exists boolean default false) RETURNS void LANGUAGE sql AS 'select';
CREATE FUNCTION add_compression_policy(rel regclass, iv interval, if_not_exists boolean default false) RETURNS int LANGUAGE sql AS 'select 1';
CREATE FUNCTION add_retention_policy(rel regclass, iv interval, if_not_exists boolean default false) RETURNS int LANGUAGE sql AS 'select 1';
"""
def prep(sql):
    sql = re.sub(r"CREATE EXTENSION IF NOT EXISTS timescaledb;", "", sql)
    return re.sub(r"ALTER TABLE raw_telemetry SET \(.*?\);", "", sql, flags=re.S)

srv = pgserver.get_server(tempfile.mkdtemp(), cleanup_mode='stop')
conn = psycopg2.connect(srv.get_uri()); conn.autocommit = True
cur = conn.cursor(); cur.execute(STUBS)
for f in sorted(glob.glob(REPO + '/Database/*.sql')): cur.execute(prep(open(f).read()))
DB = srv.get_uri()

# ---- mock EMQX ----
state = {"login": 200, "create": 201, "update": 204, "users": {}}
class H(BaseHTTPRequestHandler):
    def log_message(self,*a): pass
    def _send(self, code, body=None):
        self.send_response(code); self.send_header("Content-Type","application/json"); self.end_headers()
        if body is not None: self.wfile.write(json.dumps(body).encode())
    def do_POST(self):
        n=int(self.headers.get('Content-Length',0)); body=json.loads(self.rfile.read(n) or b'{}')
        if self.path.endswith('/login'):
            return self._send(state["login"], {"token":"t"} if state["login"]==200 else {"code":"BAD"})
        if self.path.endswith('/users'):
            if body["user_id"] in state["users"]: return self._send(409, {"code":"ALREADY_EXISTS"})
            if state["create"] in (200,201): state["users"][body["user_id"]]=body["password"]
            return self._send(state["create"], {})
    def do_PUT(self):
        n=int(self.headers.get('Content-Length',0)); body=json.loads(self.rfile.read(n) or b'{}')
        uid=self.path.rsplit('/',1)[1]
        if state["update"] in (200,204): state["users"][uid]=body["password"]
        self._send(state["update"], {})
httpd = HTTPServer(("127.0.0.1",0),H); threading.Thread(target=httpd.serve_forever,daemon=True).start()
BASE=f"http://127.0.0.1:{httpd.server_port}/api/v5"

def run(script, args=(), **env):
    e={**os.environ,"DATABASE_URL":DB,"EMQX_API_URL":BASE,"EMQX_DASHBOARD_USERNAME":"a","EMQX_DASHBOARD_PASSWORD":"b",**env}
    return subprocess.run([sys.executable,script,*args],capture_output=True,text=True,env=e,timeout=120)
P=REPO + '/Client/provision_device.py'; M=REPO + '/Client/mqtt_user.py'
def dbhash(d):
    cur.execute("select api_key_hash from devices where device_id=%s",(d,)); r=cur.fetchone(); return r[0] if r else None
res=[]
def check(name, ok, extra=""): res.append(ok); print(("PASS " if ok else "FAIL ")+name+(" - "+extra if extra else ""))

r=run(P,["--device-id","esp32-2F-01","--building-id","bldg01","--panel-id","panel-2F-main"])
check("provision new device", r.returncode==0 and dbhash("esp32-2F-01") and "esp32-2F-01" in state["users"], r.stderr[-200:])
h1=dbhash("esp32-2F-01")
r=run(P,["--device-id","esp32-2F-01","--building-id","bldg01","--panel-id","panel-2F-main"])
h2=dbhash("esp32-2F-01")
check("rotate existing device (POST 409 -> PUT)", r.returncode==0 and h1!=h2, r.stderr[-200:])
state["update"]=500
r=run(P,["--device-id","esp32-2F-01","--building-id","bldg01","--panel-id","panel-2F-main"])
check("EMQX failure rolls the database back", r.returncode==1 and dbhash("esp32-2F-01")==h2, f"rc={r.returncode}")
state["update"]=204
state["create"]=500
r=run(P,["--device-id","esp32-NEW","--building-id","bldg01","--panel-id","p1"])
check("EMQX failure on a new device leaves no database row", r.returncode==1 and dbhash("esp32-NEW") is None)
state["create"]=201
for bad in ("bad/id","x"*24,"has space","a+b"):
    r=run(P,["--device-id",bad,"--building-id","b","--panel-id","p"])
    check(f"rejects invalid id {bad!r}", r.returncode==2 and dbhash(bad) is None)
r=run(P,["--device-id","x"*23,"--building-id","b","--panel-id","p"])
check("accepts a 23-character id", r.returncode==0)

r=run(M,[],MQTT_INGESTION_USERNAME="ingest",MQTT_INGESTION_PASSWORD="pw")
check("mqtt_user creates user", r.returncode==0 and state["users"].get("ingest")=="pw", r.stderr[-200:])
r=run(M,[],MQTT_INGESTION_USERNAME="ingest",MQTT_INGESTION_PASSWORD="pw2")
check("mqtt_user updates existing user (409 -> PUT)", r.returncode==0 and state["users"]["ingest"]=="pw2")
env_missing=subprocess.run([sys.executable,M],capture_output=True,text=True,env={k:v for k,v in os.environ.items() if not k.startswith(("EMQX","MQTT"))})
check("mqtt_user missing env -> clear message, no traceback", env_missing.returncode==1 and "not set" in env_missing.stderr and "Traceback" not in env_missing.stderr)
state["login"]=401
r=run(M,[],MQTT_INGESTION_USERNAME="i2",MQTT_INGESTION_PASSWORD="pw")
check("mqtt_user bad dashboard password fails fast", r.returncode==1 and "401" in r.stderr)
print("\nALL PASSED" if all(res) else "\nSOME FAILED"); os._exit(0 if all(res) else 1)
