import os as _o
REPO = _o.environ.get("REPO") or _o.path.abspath(_o.path.join(_o.path.dirname(_o.path.abspath(__file__)), "..", ".."))
import asyncio, os, re, sys, tempfile, glob, types, signal, time, warnings, json, hashlib
warnings.filterwarnings("ignore")
import pgserver, psycopg2
STUBS = """
CREATE FUNCTION by_range(col name, iv interval) RETURNS int LANGUAGE sql AS 'select 1';
CREATE FUNCTION create_hypertable(rel regclass, dim int, if_not_exists boolean default false) RETURNS void LANGUAGE sql AS 'select';
CREATE FUNCTION add_compression_policy(rel regclass, iv interval, if_not_exists boolean default false) RETURNS int LANGUAGE sql AS 'select 1';
CREATE FUNCTION add_retention_policy(rel regclass, iv interval, if_not_exists boolean default false) RETURNS int LANGUAGE sql AS 'select 1';
"""
def prep(sql):
    sql=sql.replace('\r\n','\n'); sql=re.sub(r"CREATE EXTENSION IF NOT EXISTS timescaledb;","",sql)
    return re.sub(r"ALTER TABLE raw_telemetry SET \(.*?\);","",sql,flags=re.S)
srv=pgserver.get_server(tempfile.mkdtemp(),cleanup_mode='stop'); uri=srv.get_uri()
c=psycopg2.connect(uri); c.autocommit=True; cur=c.cursor(); cur.execute(STUBS)
for f in sorted(glob.glob(REPO + '/Database/*.sql')): cur.execute(prep(open(f).read()))
os.environ["DATABASE_URL"]=uri; os.environ["REDIS_URL"]="redis://localhost:6399/0"
sys.path.insert(0,REPO + '/NPMAI_Server')
# physics libs (CoolProp/TESPy/PyPSA) are not installed here: stub the processor module
fake=types.ModuleType("app.physics_processor"); PROCESSED=[]
async def process_reading(pool, reading): PROCESSED.append(reading["breaker_id"]); return "ok"
fake.process_reading=process_reading; sys.modules["app.physics_processor"]=fake

import redis.asyncio as redis, asyncpg
from app.config import settings
from app.batch_writer import BatchWriter
from app.redis_events import TelemetryEventPublisher
from app.models import TelemetryPayload
from app.security import DeviceCache, DeviceRecord
from app import physics_service as ps

results=[]
def check(name, ok, extra=""): results.append(ok); print(("PASS " if ok else "FAIL ")+name+(f" - {extra}" if extra else ""))
def mk(brk, ts=0, panel="p1"): return TelemetryPayload(device_id="dev1",panel_id=panel,breaker_id=brk,timestamp=ts,I_rms=5.0,T_hotspot=40.0,T_ambient=25.0,wifi_rssi=-60)

async def main():
    pool=await asyncpg.create_pool(uri,min_size=1,max_size=4)
    rc=redis.from_url(settings.redis_url,decode_responses=True); await rc.flushall()
    pub=TelemetryEventPublisher(rc); await pub.ensure_consumer_group()

    # A: zero timestamps get server time, not 1970
    bw=BatchWriter(pool,pub); bw.start()
    for b in ("b1","b2","b3"): await bw.enqueue(mk(b,0))
    await asyncio.sleep(1.2)
    rows=await pool.fetch("select breaker_id, extract(epoch from ts)::float8 e from raw_telemetry")
    now=time.time()
    check("timestamp-0 readings stored with server time (not 1970)", len(rows)==3 and all(abs(r['e']-now)<30 for r in rows), str([round(r['e']) for r in rows]))

    # B: stop() drains the queue
    bw2=BatchWriter(pool,pub); bw2.start()
    for i in range(5): await bw2.enqueue(mk(f"d{i}",1_700_000_000+i))
    await bw2.stop()
    n=await pool.fetchval("select count(*) from raw_telemetry where breaker_id like 'd%'")
    check("graceful stop writes everything still queued", n==5, f"{n}/5 stored")
    await bw.stop()

    # C: building-id check on the MQTT path
    from app.mqtt_client import TelemetryMQTTSubscriber
    class Cap:
        def __init__(s): s.got=[]
        async def enqueue(s,r): s.got.append(r); return True
    cap=Cap(); cache=DeviceCache()
    cache._by_device_id={"dev1":DeviceRecord("dev1","bldg01","p1","h",True)}
    sub=TelemetryMQTTSubscriber(cap,cache)
    body=mk("b9",1_700_000_100).model_dump_json().encode()
    await sub._handle_message("building/bldg01/panel/p1/breaker/b9/telemetry",body)
    await sub._handle_message("building/OTHER/panel/p1/breaker/b9/telemetry",body)
    check("MQTT: right building accepted, wrong building dropped", len(cap.got)==1)

    # D: HTTPS route
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.routes import router
    api=FastAPI(); api.include_router(router)
    key="secret-key"; cache2=DeviceCache()
    rec=DeviceRecord("dev1","bldg01","p1",hashlib.sha256(key.encode()).hexdigest(),True)
    cache2._by_device_id={"dev1":rec}; cache2._by_api_key_hash={rec.api_key_hash:rec}
    api.state.device_cache=cache2; cap2=Cap(); api.state.batch_writer=cap2
    def post(h): return TestClient(api).post("/ingest/telemetry",content=mk("b5",1_700_000_200).model_dump_json(),headers={"content-type":"application/json",**h})
    check("HTTPS: valid key -> 202", post({"Authorization":f"Bearer {key}"}).status_code==202)
    check("HTTPS: wrong key -> 401", post({"Authorization":"Bearer nope"}).status_code==401)
    check("HTTPS: zero timestamp accepted", TestClient(api).post("/ingest/telemetry",content=mk("b6",0).model_dump_json(),headers={"content-type":"application/json","Authorization":f"Bearer {key}"}).status_code==202)

    # E: stale-message reclaim happens repeatedly, not just at startup
    for every,label in ((1000.0,"OLD behaviour (startup only)"),(1.0,"NEW behaviour (periodic)")):
        await rc.delete(settings.redis_stream_name); await rc.xgroup_create(settings.redis_stream_name,settings.redis_consumer_group,id="$",mkstream=True)
        PROCESSED.clear()
        await rc.xadd(settings.redis_stream_name,{"reading":json.dumps({"breaker_id":"stuck","panel_id":"p1","device_id":"dev1","timestamp":1,"I_rms":1,"T_hotspot":1,"T_ambient":1,"wifi_rssi":-50})})
        await rc.xreadgroup(settings.redis_consumer_group,"dead-consumer",{settings.redis_stream_name:">"},count=10)  # delivered, never acked
        ps._CLAIM_IDLE_MS=300; ps._RECLAIM_EVERY_S=every; ps._BLOCK_MS=300
        task=asyncio.create_task(ps.run()); await asyncio.sleep(3.5)
        signal.raise_signal(signal.SIGINT); await asyncio.wait_for(task,10)
        got="stuck" in PROCESSED
        check(f"orphaned message recovered - {label}", got==(every<100), f"processed={got}")
    await pool.close(); await rc.aclose()
asyncio.run(main())
print("\nALL PASSED" if all(results) else "\nSOME FAILED"); os._exit(0 if all(results) else 1)
