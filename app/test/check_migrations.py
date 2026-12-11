import os as _o
REPO = _o.environ.get("REPO") or _o.path.abspath(_o.path.join(_o.path.dirname(_o.path.abspath(__file__)), "..", ".."))
import re, subprocess, sys, glob, os, tempfile, warnings
warnings.filterwarnings("ignore")
import pgserver, psycopg2

STUBS = """
CREATE FUNCTION by_range(col name, iv interval) RETURNS int LANGUAGE sql AS 'select 1';
CREATE FUNCTION create_hypertable(rel regclass, dim int, if_not_exists boolean default false) RETURNS void LANGUAGE sql AS 'select';
CREATE FUNCTION add_compression_policy(rel regclass, iv interval, if_not_exists boolean default false) RETURNS int LANGUAGE sql AS 'select 1';
CREATE FUNCTION add_retention_policy(rel regclass, iv interval, if_not_exists boolean default false) RETURNS int LANGUAGE sql AS 'select 1';
"""
def prep(sql):
    sql = sql.replace('\r\n','\n')
    sql = re.sub(r"CREATE EXTENSION IF NOT EXISTS timescaledb;", "", sql)
    sql = re.sub(r"ALTER TABLE raw_telemetry SET \(.*?\);", "", sql, flags=re.S)
    return sql

def fresh():
    d = tempfile.mkdtemp()
    srv = pgserver.get_server(d, cleanup_mode='stop')
    conn = psycopg2.connect(srv.get_uri()); conn.autocommit = True
    conn.cursor().execute(STUBS)
    return srv, conn

def run(conn, name, sql):
    try:
        conn.cursor().execute(prep(sql)); return None
    except Exception as e:
        return f"{name}: {str(e).splitlines()[0]}"

mode = sys.argv[1]
if mode == "old":
    names = sorted(subprocess.check_output(["git","ls-tree","--name-only","HEAD","Database/"],cwd=REPO,text=True).split())
    files = [(n, subprocess.check_output(["git","show",f"HEAD:{n}"],cwd=REPO,text=True)) for n in names if n.endswith(".sql")]
else:
    files = [(f, open(f).read()) for f in sorted(glob.glob(REPO + "/Database/*.sql"))]
srv, conn = fresh()
for rnd in (1,2):
    errs = [e for e in (run(conn, os.path.basename(n), s) for n,s in files) if e]
    print(f"[{mode}] run #{rnd}: {len(errs)} error(s)"); [print("   ", e) for e in errs]
cur = conn.cursor(); cur.execute("select count(*) from information_schema.tables where table_schema='public'"); print("   tables created:", cur.fetchone()[0])
