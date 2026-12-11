import os as _o
REPO = _o.environ.get("REPO") or _o.path.abspath(_o.path.join(_o.path.dirname(_o.path.abspath(__file__)), "..", ".."))
import asyncio, glob, json, os, re, sys, tempfile, threading, warnings, types, hashlib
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
    sql = sql.replace('\r\n','\n'); sql = re.sub(r"CREATE EXTENSION IF NOT EXISTS timescaledb;","",sql)
    return re.sub(r"ALTER TABLE raw_telemetry SET \(.*?\);","",sql,flags=re.S)
srv = pgserver.get_server(tempfile.mkdtemp(), cleanup_mode='stop'); uri = srv.get_uri()
c = psycopg2.connect(uri); c.autocommit = True; cur = c.cursor(); cur.execute(STUBS)
for f in sorted(glob.glob(f'{REPO}/Database/*.sql')): cur.execute(prep(open(f).read()))

os.environ.update(DATABASE_URL=uri, REDIS_URL="redis://localhost:6399/0", SECRET_KEY="test-secret-key")
sys.path.insert(0, f"{REPO}/NPMAI_Server"); sys.path.insert(0, f"{REPO}/Client")
import asyncpg
from app.config import settings
from app.llm.base import LLMError, LLMResponse
from app.llm.openai_compatible import OpenAICompatibleProvider
from app.llm.gemini_provider import GeminiProvider
from app.llm.anthropic_provider import AnthropicProvider
from app.llm import registry
from app.layer5.output_schema import parse_diagnostic_outputs
from app.layer5.grounding_check import check_grounding

results = []
def check(name, ok, extra=""):
    results.append(bool(ok)); print(("PASS " if ok else "FAIL ") + name + (f" - {extra}" if extra else ""))

# ---------- mock LLM HTTP server ----------
rec = {}; reply = {"code": 200, "body": {}}
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0)); rec["path"] = self.path; rec["headers"] = dict(self.headers); rec["json"] = json.loads(self.rfile.read(n) or b"{}")
        self.send_response(reply["code"]); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(json.dumps(reply["body"]).encode())
httpd = HTTPServer(("127.0.0.1", 0), H); threading.Thread(target=httpd.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{httpd.server_port}"

async def providers():
    # OpenAI style
    reply["body"] = {"choices": [{"message": {"content": "hello"}}], "usage": {"prompt_tokens": 3, "completion_tokens": 4}}
    p = OpenAICompatibleProvider("openai", BASE, "k", "m", max_tokens_field="max_completion_tokens", temperature=None)
    r = await p.generate("sys", "usr", 100)
    check("OpenAI: uses max_completion_tokens, sends no temperature", "max_completion_tokens" in rec["json"] and "max_tokens" not in rec["json"] and "temperature" not in rec["json"] and r.text == "hello")
    p = OpenAICompatibleProvider("grok", BASE, "k", "m")
    await p.generate("sys", "usr", 100)
    check("Grok: keeps max_tokens + temperature", rec["json"].get("max_tokens") == 100 and rec["json"].get("temperature") == 0.2)
    reply["body"] = {"choices": [{"message": {"content": None}}], "usage": {}}
    try: await p.generate("s", "u", 10); check("OpenAI-style: empty/refused response raises LLMError", False)
    except LLMError: check("OpenAI-style: empty/refused response raises LLMError", True)
    # Gemini
    reply["body"] = {"candidates": [{"content": {"parts": [{"text": "hi"}]}}], "usageMetadata": {"promptTokenCount": 5, "candidatesTokenCount": 7, "thoughtsTokenCount": 11}}
    g = GeminiProvider("SECRETKEY123", "gemini-x", base_url=BASE)
    r = await g.generate("s", "u", 50)
    check("Gemini: API key in header, not in URL", rec["headers"].get("x-goog-api-key") == "SECRETKEY123" and "SECRETKEY123" not in rec["path"], rec["path"])
    check("Gemini: thinking tokens counted as output", r.output_tokens == 18, f"output_tokens={r.output_tokens}")
    reply["body"] = {"candidates": [{"content": {"parts": []}}], "usageMetadata": {}}
    try: await g.generate("s", "u", 50); check("Gemini: empty response raises LLMError", False)
    except LLMError: check("Gemini: empty response raises LLMError", True)
    # Anthropic
    reply["body"] = {"content": [{"type": "text", "text": ""}], "usage": {"input_tokens": 1, "output_tokens": 1}}
    a = AnthropicProvider("k", "claude-sonnet-5-5", base_url=BASE)
    try: await a.generate("s", "u", 50); check("Anthropic: empty response raises LLMError", False)
    except LLMError: check("Anthropic: empty response raises LLMError", True)

    # registry: no keys -> skipped; clear error
    for k in ("openai_api_key", "anthropic_api_key", "gemini_api_key", "grok_api_key"): setattr(settings, k, "")
    check("registry skips providers without a key", all(registry.build_provider(n) is None for n in ("openai", "anthropic", "gemini", "grok")))
    try: await registry.generate_with_failover("s", "u", 10); check("registry: no keys -> clear error", False)
    except LLMError as e: check("registry: no keys -> clear error", "API key" in str(e), str(e)[:80])
    settings.anthropic_api_key = "k"; check("registry builds a provider once a key is set", registry.build_provider("anthropic") is not None)
    check("default model ids updated", settings.anthropic_model == "claude-sonnet-5-5" and "1.5" not in settings.gemini_model)

def parsing():
    one = '{"title":"t","severity":"serious","plain_language_explanation":"e","recommended_action":"a","confidence":0.8}'
    arr = '[{"panel_id":"p1","breaker_id":"b1","title":"t","severity":"serious","plain_language_explanation":"e","recommended_action":"a","confidence":0.8},{"panel_id":"p1","breaker_id":"b2","title":"t2","severity":"minor","plain_language_explanation":"e","recommended_action":"a","confidence":0.5}]'
    check("parse: single object", len(parse_diagnostic_outputs(one)) == 1)
    check("parse: JSON array (old parser discarded this)", len(parse_diagnostic_outputs(arr)) == 2)
    check("parse: markdown fence", len(parse_diagnostic_outputs("```json\n" + arr + "\n```")) == 2)
    check("parse: text around the JSON", len(parse_diagnostic_outputs("Here you go:\n" + arr + "\nHope that helps")) == 2)
    mixed = '[' + one + ', {"title":"bad"}]'
    check("parse: keeps valid entry when a sibling is malformed", len(parse_diagnostic_outputs(mixed)) == 1)
    check("parse: garbage -> empty list, no exception", parse_diagnostic_outputs("not json at all") == [])
    known = {"panel-2F-main", "brk-04"}
    txt = "This is a long-term, high-risk, 24-hour, real-world and non-engineer friendly note about brk-04 in panel-2F-main."
    check("grounding: ordinary hyphenated words are NOT flagged", check_grounding(txt, known).is_grounded)
    r = check_grounding("Also look at brk-09 and panel-GF-incomer.", known)
    check("grounding: invented joint IDs ARE flagged", r.ungrounded_ids == ["brk-09", "panel-GF-incomer"], str(r.ungrounded_ids))
    check("grounding: panel-based / panel-level words not flagged", check_grounding("a panel-based, panel-level view", known).is_grounded)
    r = check_grounding("brk-07 looks bad", set(), {"brk-01", "panel-1F-main"})
    check("grounding: fake ID caught even when no data was retrieved", r.ungrounded_ids == ["brk-07"])

async def db_tests():
    pool = await asyncpg.create_pool(uri, min_size=1, max_size=4)
    # ---- spend cap ----
    from app.llm.usage_tracker import check_spend_cap, SpendCapExceeded
    settings.layer5_daily_spend_cap_usd = 0.10; settings.layer5_unknown_price_cost_per_call_usd = 0.05
    await check_spend_cap(pool, "bX"); check("spend cap: nothing spent -> allowed", True)
    for _ in range(2): await pool.execute("INSERT INTO llm_usage (building_id,purpose,provider,model,input_tokens,output_tokens,cost_usd) VALUES ('bX','t','gemini','unpriced',1,1,NULL)")
    try: await check_spend_cap(pool, "bX"); check("spend cap: unpriced calls now count (old code ignored them)", False)
    except SpendCapExceeded: check("spend cap: unpriced calls now count (old code ignored them)", True)
    await pool.execute("INSERT INTO llm_usage (building_id,purpose,provider,model,input_tokens,output_tokens,cost_usd,ts) VALUES ('bY','t','x','y',1,1,99, now() - interval '2 days')")
    await check_spend_cap(pool, "bY"); check("spend cap: yesterday's spend does not count", True)

    # ---- seed buildings ----
    async def seed(building, panel, device, active=True, rows=()):
        await pool.execute("INSERT INTO devices (device_id,building_id,panel_id,api_key_hash,mqtt_username,is_active) VALUES ($1,$2,$3,'h',$1,$4) ON CONFLICT DO NOTHING", device, building, panel, active)
        for b, sev in rows:
            await pool.execute("INSERT INTO joint_risk_score (ts,panel_id,breaker_id,cusum_value,dr_dt_ohms_per_day,projected_days_to_critical,severity_band,status) VALUES (now(),$1,$2,5,0.001,10,$3,'scored')", panel, b, sev)
    await seed("bldgA", "panel-1F-A", "devA", rows=[("brk-01", "serious"), ("brk-02", "healthy")])
    await seed("bldgB", "panel-1F-B", "devB", rows=[("brk-01", "minor")])
    await seed("bldgD", "panel-1F-D", "devD", active=False, rows=[("brk-01", "emergency")])

    # ---- audit service ----
    import app.layer5.audit_service as au
    arr = json.dumps([
        {"panel_id": "panel-1F-A", "breaker_id": "brk-01", "title": "Real", "severity": "serious", "plain_language_explanation": "e", "recommended_action": "a", "confidence": .9},
        {"panel_id": "panel-1F-A", "breaker_id": "brk-99", "title": "Invented", "severity": "serious", "plain_language_explanation": "e", "recommended_action": "a", "confidence": .9},
        {"panel_id": None, "breaker_id": None, "title": "Summary", "severity": "minor", "plain_language_explanation": "e", "recommended_action": "a", "confidence": .7}])
    async def fake_llm(**kw): return LLMResponse(arr, "anthropic", "m", 10, 10)
    au.generate_with_failover = fake_llm
    settings.layer5_daily_spend_cap_usd = None
    await au.run_audit_for_building(pool, "bldgA")
    rows = await pool.fetch("SELECT title,panel_id,breaker_id FROM layer5_outputs WHERE building_id='bldgA' ORDER BY title")
    check("audit: multi-joint array stored per joint, invented joint dropped", [r["title"] for r in rows] == ["Real", "Summary"] and rows[0]["breaker_id"] == "brk-01" and rows[1]["breaker_id"] is None, str([tuple(r) for r in rows]))
    await au.run_audit_for_building(pool, "bldgD")
    n = await pool.fetchval("SELECT count(*) FROM layer5_outputs WHERE building_id='bldgD' AND breaker_id IS NOT NULL")
    check("audit: deactivated/demo devices excluded from the audit data", n == 0)

    fired = []
    async def fake_fire(pool_, b, p, br): fired.append((p, br))
    au._fire_event_alert = fake_fire
    seen = {}
    await au._check_event_triggers(pool, seen); a1 = len(fired)
    await au._check_event_triggers(pool, seen); a2 = len(fired)
    check("event trigger: alerts once, not again while unchanged; inactive device ignored", a1 == 1 and a2 == 1 and fired[0] == ("panel-1F-A", "brk-01"), str(fired))
    await pool.execute("INSERT INTO joint_risk_score (ts,panel_id,breaker_id,cusum_value,dr_dt_ohms_per_day,projected_days_to_critical,severity_band,status) VALUES (now()+interval '1 min','panel-1F-A','brk-01',0,0,NULL,'healthy','scored')")
    await au._check_event_triggers(pool, seen)
    check("event trigger: recovered joint is forgotten", ("panel-1F-A", "brk-01") not in seen)
    await pool.execute("INSERT INTO joint_risk_score (ts,panel_id,breaker_id,cusum_value,dr_dt_ohms_per_day,projected_days_to_critical,severity_band,status) VALUES (now()+interval '2 min','panel-1F-A','brk-01',9,0.01,3,'serious','scored')")
    await au._check_event_triggers(pool, seen)
    check("event trigger: alerts AGAIN when it degrades again (old code stayed silent)", len(fired) == 2, f"{len(fired)} alerts")

    # ---- chat fallback must use each joint's LATEST row ----
    from app.layer5.retrieval import build_chat_context
    await pool.execute("INSERT INTO joint_risk_score (ts,panel_id,breaker_id,cusum_value,dr_dt_ohms_per_day,projected_days_to_critical,severity_band,status) VALUES (now()+interval '150 seconds','panel-1F-A','brk-01',0,0,NULL,'healthy','scored')")
    ctx = await build_chat_context(pool, "bldgA", "what is wrong right now")
    still = [(j["breaker_id"], j["severity_band"]) for j in ctx.joints]
    check("chat fallback: joint that recovered is not shown as a problem", ("brk-01", "serious") not in still and ("brk-01", "healthy") not in still, str(still))
    await pool.execute("INSERT INTO joint_risk_score (ts,panel_id,breaker_id,cusum_value,dr_dt_ohms_per_day,projected_days_to_critical,severity_band,status) VALUES (now()+interval '3 min','panel-1F-A','brk-01',9,0.01,3,'serious','scored')")
    ctx = await build_chat_context(pool, "bldgA", "what is wrong right now")
    check("chat fallback: joint shows again once it degrades", [(j["breaker_id"], j["severity_band"]) for j in ctx.joints] == [("brk-01", "serious")])

    # ---- API auth + chat + tokens ----
    from fastapi.testclient import TestClient
    from app.api_main import app as api_app
    from app.api_auth import make_token
    import app.layer5.chat_service as cs
    captured = {}
    async def fake_chat_llm(system_prompt, user_prompt, max_output_tokens):
        captured["prompt"] = user_prompt; return LLMResponse("Joint brk-01 is fine, long-term.", "anthropic", "m", 1, 1)
    cs.generate_with_failover = fake_chat_llm
    tokA = make_token("test-secret-key", 1, "bldgA"); tokB = make_token("test-secret-key", 2, "bldgB")
    def lifespan_client(): return TestClient(api_app)
    with lifespan_client() as cl:
        check("API: chat without a token -> 401", cl.post("/layer5/chat", json={"question": "hi"}).status_code == 401)
        check("API: forged token -> 401", cl.post("/layer5/chat", json={"question": "hi"}, headers={"Authorization": "Bearer abc.def"}).status_code == 401)
        check("API: token signed with another key -> 401", cl.post("/layer5/chat", json={"question": "hi"}, headers={"Authorization": "Bearer " + make_token("other", 1, "bldgA")}).status_code == 401)
        r = cl.post("/layer5/chat", json={"question": "Tell me about brk-01", "building_id": "bldgB"}, headers={"Authorization": f"Bearer {tokA}"})
        check("API: chat works; a building_id in the body is ignored (token decides)", r.status_code == 200 and "panel-1F-A" in captured["prompt"] and "panel-1F-B" not in captured["prompt"], str(r.status_code))
        check("API: chat answer with ordinary hyphenated words counts as grounded", r.json().get("grounded") is True, str(r.json()))
        r = cl.post("/layer6/device-tokens/register", json={"fcm_token": "tok-1", "platform": "android", "building_id": "bldgB", "user_id": "evil"}, headers={"Authorization": f"Bearer {tokA}"})
        row = await pool.fetchrow("SELECT building_id,user_id FROM device_tokens WHERE fcm_token='tok-1'")
        check("API: token registration uses the LOGIN's building/user, not the body's", r.status_code == 200 and row["building_id"] == "bldgA" and row["user_id"] == "1", str(dict(row)))
        check("API: registration without login -> 401", cl.post("/layer6/device-tokens/register", json={"fcm_token": "tok-2", "platform": "ios"}).status_code == 401)
        r = cl.post("/layer6/device-tokens/unregister", json={"fcm_token": "tok-1"}, headers={"Authorization": f"Bearer {tokB}"})
        still = await pool.fetchval("SELECT is_active FROM device_tokens WHERE fcm_token='tok-1'")
        check("API: another building cannot unregister my token", r.status_code == 404 and still is True)
        r = cl.post("/layer6/device-tokens/unregister", json={"fcm_token": "tok-1"}, headers={"Authorization": f"Bearer {tokA}"})
        check("API: owner can unregister", r.status_code == 200)
        settings.api_token_max_age_seconds = -1
        check("API: expired token -> 401", cl.post("/layer5/chat", json={"question": "hi"}, headers={"Authorization": f"Bearer {tokA}"}).status_code == 401)
        settings.api_token_max_age_seconds = 43200
        settings.secret_key = ""
        check("API: no SECRET_KEY configured -> fails closed (503)", cl.post("/layer5/chat", json={"question": "hi"}, headers={"Authorization": f"Bearer {tokA}"}).status_code == 503)
        settings.secret_key = "test-secret-key"

    # ---- provisioning: panel ids unique across buildings ----
    import provision_device as pdv
    conn = await asyncpg.connect(uri)
    await pdv.register_device(conn, "dev-x1", "bldgP", "panel-shared", "k1")
    try: await pdv.register_device(conn, "dev-x2", "bldgQ", "panel-shared", "k2"); check("provision: same panel_id in another building is refused", False)
    except ValueError as e: check("provision: same panel_id in another building is refused", "already used" in str(e))
    await pdv.register_device(conn, "dev-x3", "bldgP", "panel-shared", "k3"); check("provision: second device on the same building's panel is fine", True)
    await conn.close()

    # ---- website ----
    sys.path.insert(0, f"{REPO}/NPMAI_Server/website")
    import importlib.util
    spec = importlib.util.spec_from_file_location("site_app", f"{REPO}/NPMAI_Server/website/app.py"); site = importlib.util.module_from_spec(spec); spec.loader.exec_module(site)
    site.app.config["TESTING"] = True
    def acct(email):
        cl = site.app.test_client()
        r = cl.post("/api/register", json={"name": "N", "email": email, "password": "secret1"}); return cl, r
    c1, r1 = acct("John.Doe+tag@example.com")
    c2, r2 = acct("second@example.com")
    b1 = psycopg2.connect(uri).cursor(); b1.execute("SELECT building_id FROM users ORDER BY id"); ids = [x[0] for x in b1.fetchall()]
    check("website: building ids are topic-safe and short", all(re.fullmatch(r"bldg-[a-z0-9]{1,8}-[0-9a-f]{6}", i) and len(i) <= 23 for i in ids), str(ids))
    check("website: duplicate email -> 409", site.app.test_client().post("/api/register", json={"name": "N", "email": "second@example.com", "password": "secret1"}).status_code == 409)
    check("website: junk request body -> clean 400, not a crash", site.app.test_client().post("/api/register", data="[1,2]", content_type="application/json").status_code == 400)
    r = c1.post("/api/seed-demo"); r2s = c2.post("/api/seed-demo")
    check("website: demo seeding works for BOTH accounts (old code broke the second)", r.status_code == 200 and r2s.status_code == 200)
    d1 = c1.get("/api/dashboard-data").get_json(); d2 = c2.get("/api/dashboard-data").get_json()
    n1, n2 = d1["summary"]["total_joints"], d2["summary"]["total_joints"]
    check("website: each account sees only its own 32 demo joints", n1 == 32 and n2 == 32, f"{n1}/{n2}")
    act = psycopg2.connect(uri).cursor(); act.execute("SELECT count(*) FROM devices WHERE device_id LIKE 'esp32-demo-%' AND is_active"); 
    check("website: demo devices are inactive (cannot ingest, cost no LLM money)", act.fetchone()[0] == 0)
    # token from website verifies in the server
    tok = c1.post("/api/api-token").get_json()["token"]
    from app.api_auth import get_current_user
    user = await get_current_user(authorization=f"Bearer {tok}")
    check("website token is accepted by the API and carries the right building", user.building_id == ids[0], str(user))
    tok2 = site.app.test_client().post("/api/api-token", json={"email": "second@example.com", "password": "secret1"}).get_json()
    check("website: token via email+password (for the mobile app)", tok2.get("ok") is True)
    check("website: token with wrong password -> 401", site.app.test_client().post("/api/api-token", json={"email": "second@example.com", "password": "nope"}).status_code == 401)
    await pool.close()

parsing()
asyncio.run(providers())
asyncio.run(db_tests())
print("\nALL PASSED" if all(results) else f"\nSOME FAILED ({results.count(False)})"); os._exit(0 if all(results) else 1)
