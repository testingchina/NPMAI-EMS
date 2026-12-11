"""
NPMAI-PEMS website backend. Serves the marketing page and a dashboard
backed by REAL data.

IMPORTANT — this connects to the SAME Postgres database Layers 2-4
already write to (devices, joint_risk_score - see BuildPrompts.md and
migrations/001-008 (the Database folder)). This is not a separate app with its own parallel
data model: the `users` table added here is the ONLY new table.
Everything the dashboard shows about a building's electrical health
comes from the exact tables the physics (Layer 3) and feature/risk
(Layer 4) services populate. If those services aren't running yet for a
given building, the dashboard correctly shows "no data yet" - it does
not fabricate readings to fill the screen.

Floor number is NOT a column anywhere in the real schema - panel_id is
a free-text identifier (see Layer 1's config.h: "panel-2F-main",
"panel-GF-incomer"). We parse the floor out of that naming convention
here (see parse_floor_from_panel_id) rather than inventing a new column
that the rest of the system doesn't have - if your site's panel_id
naming differs, adjust that one function only.
"""
import logging
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from functools import wraps

import psycopg2
import psycopg2.extras
from flask import Flask, g, jsonify, redirect, render_template, request, session, url_for
from itsdangerous import URLSafeTimedSerializer
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)

_secret = os.environ.get("SECRET_KEY", "")
if not _secret:
    # Never fall back to a publicly known default key: anyone who read the source
    # could forge login sessions with it. A random per-process key is safe, but
    # sessions are lost on restart and the API (which verifies tokens with the
    # SAME SECRET_KEY) will reject them - set SECRET_KEY in .env for real use.
    _secret = secrets.token_hex(32)
    logging.getLogger(__name__).warning("SECRET_KEY is not set - using a random temporary key. Set SECRET_KEY in .env.")
app.secret_key = _secret

# Cross-site requests must not carry the login cookie (basic CSRF protection for the JSON API).
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("SESSION_COOKIE_SECURE", "false").lower() == "true"

API_TOKEN_SALT = "npmai-api-token"  # must match NPMAI_Server/app/api_auth.py
API_TOKEN_MAX_AGE = int(os.environ.get("API_TOKEN_MAX_AGE_SECONDS", "43200"))

# Same DATABASE_URL convention as Layer 2/3/4's app/config.py - point
# this at the real deployment's Postgres/TimescaleDB instance.
DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/npmai")


def get_db():
    if "db" not in g:
        g.db = psycopg2.connect(DATABASE_URL, cursor_factory=psycopg2.extras.RealDictCursor)
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def parse_floor_from_panel_id(panel_id: str) -> int:
    """
    "panel-2F-main" -> 2, "panel-GF-incomer" -> 0 (ground floor, sorts
    below floor 1). Returns -1 for any panel_id that doesn't match the
    Layer 1 naming convention, rather than crashing the dashboard.
    """
    m = re.search(r"panel-(\d+)F", panel_id, re.IGNORECASE)
    if m:
        return int(m.group(1))
    if re.search(r"panel-GF", panel_id, re.IGNORECASE):
        return 0
    return -1


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login_page"))
        return view(*args, **kwargs)
    return wrapped


@app.route("/")
def home():
    return render_template("index.html", logged_in=("user_id" in session))


@app.route("/login")
def login_page():
    if "user_id" in session:
        return redirect(url_for("dashboard"))
    return render_template("auth.html", mode="login")


@app.route("/register")
def register_page():
    if "user_id" in session:
        return redirect(url_for("dashboard"))
    return render_template("auth.html", mode="register")


def _json_body() -> dict:
    data = request.get_json(force=True, silent=True)
    return data if isinstance(data, dict) else {}


def _new_building_id(cur, email: str) -> str:
    """bldg-<up to 8 safe chars of the email name>-<6 hex>  (max 20 chars).
    building_id ends up inside MQTT topics, so it may only contain letters, digits,
    '-' and '_' and must fit the firmware's 23-character limit. The old version used
    the raw email name (dots, '+', any length) and a 4-digit random number that could
    collide - two accounts sharing one building would see each other's data."""
    local = re.sub(r"[^a-z0-9]", "", email.split("@")[0])[:8] or "site"
    for _ in range(10):
        candidate = f"bldg-{local}-{secrets.token_hex(3)}"
        cur.execute("SELECT 1 FROM users WHERE building_id = %s", (candidate,))
        if cur.fetchone() is None:
            return candidate
    raise RuntimeError("could not generate a unique building id")


@app.route("/api/register", methods=["POST"])
def api_register():
    data = _json_body()
    name = (data.get("name") or "").strip()
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""
    building_name = (data.get("building_name") or "My Building").strip()

    if not name or not email or len(password) < 6:
        return jsonify({"ok": False, "error": "Name, a valid email, and a password of at least 6 characters are required."}), 400

    db = get_db()
    cur = db.cursor()
    cur.execute("SELECT id FROM users WHERE email = %s", (email,))
    if cur.fetchone():
        return jsonify({"ok": False, "error": "An account with that email already exists. Try logging in instead."}), 409

    building_id = _new_building_id(cur, email)
    password_hash = generate_password_hash(password)
    try:
        cur.execute(
            "INSERT INTO users (name, email, password_hash, building_id, building_name) VALUES (%s, %s, %s, %s, %s) RETURNING id",
            (name, email, password_hash, building_id, building_name),
        )
        user_id = cur.fetchone()["id"]
        db.commit()
    except psycopg2.errors.UniqueViolation:
        # Two sign-ups with the same email at the same instant: the check above passed for both.
        db.rollback()
        return jsonify({"ok": False, "error": "An account with that email already exists. Try logging in instead."}), 409

    session["user_id"] = user_id
    session["building_id"] = building_id
    session["name"] = name
    return jsonify({"ok": True, "redirect": url_for("dashboard")})


@app.route("/api/login", methods=["POST"])
def api_login():
    data = _json_body()
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""

    db = get_db()
    cur = db.cursor()
    cur.execute("SELECT * FROM users WHERE email = %s", (email,))
    user = cur.fetchone()
    if user is None or not check_password_hash(user["password_hash"], password):
        return jsonify({"ok": False, "error": "Incorrect email or password."}), 401

    session["user_id"] = user["id"]
    session["building_id"] = user["building_id"]
    session["name"] = user["name"]
    return jsonify({"ok": True, "redirect": url_for("dashboard")})


@app.route("/api/api-token", methods=["POST"])
def api_api_token():
    """Returns a signed, time-limited bearer token for the chat / notification API
    (NPMAI_Server/app/api_main.py). Works for a logged-in browser session, or - for
    the mobile/desktop apps - with {"email": ..., "password": ...} in the body."""
    if "user_id" in session:
        user_id, building_id = session["user_id"], session["building_id"]
    else:
        data = _json_body()
        email = (data.get("email") or "").strip().lower()
        password = data.get("password") or ""
        cur = get_db().cursor()
        cur.execute("SELECT id, password_hash, building_id FROM users WHERE email = %s", (email,))
        user = cur.fetchone()
        if user is None or not check_password_hash(user["password_hash"], password):
            return jsonify({"ok": False, "error": "Incorrect email or password."}), 401
        user_id, building_id = user["id"], user["building_id"]
    token = URLSafeTimedSerializer(app.secret_key, salt=API_TOKEN_SALT).dumps(
        {"user_id": user_id, "building_id": building_id}
    )
    return jsonify({"ok": True, "token": token, "expires_in": API_TOKEN_MAX_AGE})


@app.route("/api/logout", methods=["POST"])
def api_logout():
    session.clear()
    return jsonify({"ok": True, "redirect": url_for("home")})


@app.route("/dashboard")
@login_required
def dashboard():
    return render_template("dashboard.html", name=session.get("name"))


@app.route("/api/dashboard-data")
@login_required
def api_dashboard_data():
    db = get_db()
    building_id = session["building_id"]
    cur = db.cursor()

    cur.execute("SELECT building_name FROM users WHERE building_id = %s LIMIT 1", (building_id,))
    user_row = cur.fetchone()
    building_name = user_row["building_name"] if user_row else "My Building"

    cur.execute(
        """
        SELECT DISTINCT ON (rs.panel_id, rs.breaker_id)
            rs.panel_id, rs.breaker_id, rs.severity_band, rs.cusum_value,
            rs.dr_dt_ohms_per_day, rs.projected_days_to_critical, rs.status, rs.ts
        FROM joint_risk_score rs
        JOIN devices d ON d.panel_id = rs.panel_id
        WHERE d.building_id = %s
        ORDER BY rs.panel_id, rs.breaker_id, rs.ts DESC
        """,
        (building_id,),
    )
    joints = cur.fetchall()

    if not joints:
        return jsonify({
            "ok": True,
            "building": {"name": building_name, "building_id": building_id, "has_data": False},
            "summary": {"total_joints": 0, "flagged_count": 0},
            "floors": [],
        })

    panels = sorted({j["panel_id"] for j in joints})
    cur.execute("""
        SELECT DISTINCT ON (panel_id, breaker_id) panel_id, breaker_id, i_rms, t_hotspot, t_ambient
        FROM raw_telemetry WHERE panel_id = ANY(%s) AND ts > now() - interval '2 days'
        ORDER BY panel_id, breaker_id, ts DESC""", (panels,))
    latest = {(r["panel_id"], r["breaker_id"]): r for r in cur.fetchall()}
    cur.execute("SELECT EXISTS (SELECT 1 FROM devices WHERE building_id = %s AND device_id LIKE 'esp32-demo-%%')", (building_id,))
    is_demo = cur.fetchone()["exists"]

    floors = {}
    for j in joints:
        floor_num = parse_floor_from_panel_id(j["panel_id"])
        floors.setdefault(floor_num, []).append({
            "panel_id": j["panel_id"], "breaker_id": j["breaker_id"],
            "severity": j["severity_band"], "cusum": j["cusum_value"],
            "dr_dt_ohms_per_day": j["dr_dt_ohms_per_day"],
            "projected_days_to_critical": j["projected_days_to_critical"],
            "ts": j["ts"].isoformat() if j["ts"] else None,
            **_live(latest, j),
        })

    severity_rank = {"healthy": 0, "baselining": 0, "minor": 1, "intermediate": 2, "serious": 3, "emergency": 4}
    floor_list = []
    for floor_num in sorted(floors.keys(), reverse=True):
        joints_on_floor = floors[floor_num]
        worst = max(joints_on_floor, key=lambda x: severity_rank.get(x["severity"], 0))
        floor_list.append({"floor": floor_num, "worst_severity": worst["severity"], "joints": joints_on_floor})

    flagged = [j for j in joints if j["severity_band"] not in ("healthy", "baselining")]

    return jsonify({
        "ok": True,
        "building": {"name": building_name, "building_id": building_id, "has_data": True, "is_demo": is_demo},
        "summary": {"total_joints": len(joints), "flagged_count": len(flagged)},
        "floors": floor_list,
    })


@app.route("/api/seed-demo", methods=["POST"])
@login_required
def api_seed_demo():
    import random
    building_id = session["building_id"]
    # Panel / device IDs must be unique across ALL buildings (every telemetry table is keyed
    # by panel_id alone). The old fixed names ("panel-1F-main") made the second account's demo
    # collide with the first's: its devices were silently skipped and its dashboard stayed empty.
    suffix = building_id[-6:]
    db = get_db()
    cur = db.cursor()

    cur.execute("SELECT 1 FROM devices WHERE building_id = %s LIMIT 1", (building_id,))
    if cur.fetchone():
        return jsonify({"ok": False, "error": "This building already has device data - demo seeding is only for brand-new accounts."}), 409

    # Demo devices are inserted with is_active = FALSE: they can never ingest data, and the LLM
    # audit / alert services skip inactive devices, so fake joints cost no LLM money and never
    # trigger push notifications. The dashboard does not filter on is_active, so they still show.
    now = datetime.now(timezone.utc)
    for floor in range(1, 5):
        panel_id = f"panel-{floor}F-main-{suffix}"
        device_id = f"esp32-demo-{floor}F-{suffix}"
        cur.execute(
            """INSERT INTO devices (device_id, building_id, panel_id, api_key_hash, mqtt_username, is_active)
               VALUES (%s, %s, %s, 'demo', %s, FALSE) ON CONFLICT (device_id) DO NOTHING""",
            (device_id, building_id, panel_id, device_id),
        )
        for b in range(1, 9):
            breaker_id = f"brk-{b:02d}"
            is_flagged = (floor == 2 and b == 4)
            severity = "serious" if is_flagged else "healthy"
            cusum = 842.6 if is_flagged else round(random.uniform(0, 3), 2)
            drift = 0.0000091 if is_flagged else 0.0
            days = 6.3 if is_flagged else None
            cur.execute(
                """INSERT INTO joint_risk_score (ts, panel_id, breaker_id, cusum_value, dr_dt_ohms_per_day,
                   projected_days_to_critical, severity_band, status)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, 'scored')""",
                (now, panel_id, breaker_id, cusum, drift, days, severity),
            )
    import math
    rows = []
    for floor in range(1, 5):  # 48 h of 10-minute demo readings so the energy view has something to show
        panel_id, device_id = f"panel-{floor}F-main-{suffix}", f"esp32-demo-{floor}F-{suffix}"
        for b in range(1, 9):
            for k in range(288):
                ts = now - timedelta(minutes=10 * k)
                hr = ts.hour + ts.minute / 60
                load = (3 + 2 * b) * (0.6 + 0.4 * math.sin((hr - 6) / 24 * 2 * math.pi) ** 2)
                rows.append((ts, device_id, panel_id, f"brk-{b:02d}", round(load, 2), round(27 + load, 1), 26.0, -60))
    psycopg2.extras.execute_values(
        cur, "INSERT INTO raw_telemetry (ts, device_id, panel_id, breaker_id, i_rms, t_hotspot, t_ambient, wifi_rssi) VALUES %s ON CONFLICT DO NOTHING",
        rows, page_size=2000)
    db.commit()
    return jsonify({"ok": True})


BUILDING_TZ = os.environ.get("BUILDING_TZ", "Asia/Kolkata")
DT_CAP_S = 600  # a gap longer than 10 minutes between readings is not billed as continuous use
DEFAULT_SETTINGS = {"tariff": None, "voltage": 230.0, "pf": 0.90}


def _live(latest, j):
    r = latest.get((j["panel_id"], j["breaker_id"]))
    return {"i_rms": r["i_rms"], "t_hotspot": r["t_hotspot"], "t_ambient": r["t_ambient"]} if r else {}


def _get_settings(cur, building_id):
    cur.execute("SELECT tariff_inr_per_kwh, nominal_voltage_v, power_factor FROM building_settings WHERE building_id = %s", (building_id,))
    r = cur.fetchone()
    if not r:
        return dict(DEFAULT_SETTINGS)
    return {"tariff": float(r["tariff_inr_per_kwh"]) if r["tariff_inr_per_kwh"] is not None else None,
            "voltage": float(r["nominal_voltage_v"]), "pf": float(r["power_factor"])}


@app.route("/api/settings", methods=["GET", "POST"])
@login_required
def api_settings():
    db = get_db(); cur = db.cursor(); bid = session["building_id"]
    if request.method == "POST":
        d = _json_body()
        try:
            tariff, voltage, pf = float(d["tariff"]), float(d["voltage"]), float(d["pf"])
        except (KeyError, TypeError, ValueError):
            return jsonify({"ok": False, "error": "Enter numbers for unit price, voltage and power factor."}), 400
        if not (0 < tariff <= 100 and 100 <= voltage <= 480 and 0.5 <= pf <= 1.0):
            return jsonify({"ok": False, "error": "Unit price must be 0-100, voltage 100-480 and power factor 0.5-1."}), 400
        cur.execute(
            """INSERT INTO building_settings (building_id, tariff_inr_per_kwh, nominal_voltage_v, power_factor)
               VALUES (%s, %s, %s, %s) ON CONFLICT (building_id) DO UPDATE SET
               tariff_inr_per_kwh = EXCLUDED.tariff_inr_per_kwh, nominal_voltage_v = EXCLUDED.nominal_voltage_v,
               power_factor = EXCLUDED.power_factor, updated_at = now()""", (bid, tariff, voltage, pf))
        db.commit()
    return jsonify({"ok": True, "settings": _get_settings(cur, bid)})


@app.route("/api/energy")
@login_required
def api_energy():
    """Energy and cost per panel. There is no voltage sensor, so energy = current x the building's
    nominal voltage x power factor: an ESTIMATE, not a billing-grade meter reading."""
    days = request.args.get("days", 7, type=int)
    days = days if days in (1, 7, 30) else 7
    db = get_db(); cur = db.cursor(); bid = session["building_id"]
    st = _get_settings(cur, bid)
    tz = ZoneInfo(BUILDING_TZ)
    start = datetime.now(tz).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=days - 1)
    cur.execute("SELECT DISTINCT panel_id FROM devices WHERE building_id = %s", (bid,))
    panels = [r["panel_id"] for r in cur.fetchall()]
    p = {"p": panels, "s": start, "tz": BUILDING_TZ, "cap": DT_CAP_S}
    k = st["voltage"] * st["pf"] / 3.6e6  # amp-seconds -> kWh

    cur.execute("""
        WITH r AS (SELECT panel_id, ts, i_rms,
                   LEAST(EXTRACT(EPOCH FROM ts - LAG(ts) OVER (PARTITION BY panel_id, breaker_id ORDER BY ts)), %(cap)s) AS dt
                   FROM raw_telemetry WHERE panel_id = ANY(%(p)s) AND ts >= %(s)s)
        SELECT panel_id, (ts AT TIME ZONE %(tz)s)::date AS day, SUM(i_rms * COALESCE(dt, 0)) AS amp_s
        FROM r GROUP BY 1, 2""", p)
    per_panel, per_day = {}, {}
    for r in cur.fetchall():
        kwh = float(r["amp_s"] or 0) * k
        per_panel[r["panel_id"]] = per_panel.get(r["panel_id"], 0) + kwh
        per_day[str(r["day"])] = per_day.get(str(r["day"]), 0) + kwh

    cur.execute("""
        SELECT panel_id, SUM(i_rms) AS a FROM (
            SELECT DISTINCT ON (panel_id, breaker_id) panel_id, i_rms FROM raw_telemetry
            WHERE panel_id = ANY(%s) AND ts > now() - interval '10 minutes'
            ORDER BY panel_id, breaker_id, ts DESC) x GROUP BY panel_id""", (panels,))
    now_kw = {r["panel_id"]: float(r["a"] or 0) * st["voltage"] * st["pf"] / 1000 for r in cur.fetchall()}

    cur.execute("""
        WITH r AS (SELECT joint_power_loss_w AS w,
                   LEAST(EXTRACT(EPOCH FROM ts - LAG(ts) OVER (PARTITION BY panel_id, breaker_id ORDER BY ts)), %(cap)s) AS dt
                   FROM derived_metrics WHERE panel_id = ANY(%(p)s) AND ts >= %(s)s AND joint_power_loss_w IS NOT NULL)
        SELECT COALESCE(SUM(w * COALESCE(dt, 0)), 0) / 3.6e6 AS kwh FROM r""", p)
    loss = float(cur.fetchone()["kwh"] or 0)

    t = st["tariff"]
    cost = (lambda x: round(x * t, 2)) if t else (lambda x: None)
    daily = []
    for i in range(days):
        d = str((start + timedelta(days=i)).date())
        daily.append({"date": d, "kwh": round(per_day.get(d, 0), 3)})
    total = sum(per_panel.values())
    return jsonify({
        "ok": True, "range_days": days, "settings": st, "tariff_set": bool(t),
        "totals": {"kwh": round(total, 3), "cost": cost(total)}, "joint_loss_kwh": round(loss, 4),
        "panels": [{"panel_id": pid, "floor": parse_floor_from_panel_id(pid), "kwh": round(per_panel.get(pid, 0), 3),
                    "cost": cost(per_panel.get(pid, 0)), "now_kw": round(now_kw.get(pid, 0), 3)} for pid in sorted(panels)],
        "daily": daily,
    })


if __name__ == "__main__":
    # debug mode exposes an interactive debugger (remote code execution if reachable) - opt-in only.
    app.run(debug=os.environ.get("FLASK_DEBUG", "").lower() in ("1", "true"), port=5050)
