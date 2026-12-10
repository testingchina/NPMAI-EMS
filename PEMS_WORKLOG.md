# NPMAI-PEMS Worklog

Last updated: 2026-12-01 (round 4: README). Kept as a file (not in chat) so long conversations stay fast:
read it at the start of a new chat, update it after each work session, never delete entries.

## Where we are
Nothing has been run on real hardware or servers yet. Placeholders (passwords, WiFi, broker
address, building/device IDs) are intentional and are NOT bugs. Plan: scan every folder for
bugs, fix and finalise, then run for the first time.

Scan order and status:
1. NPMAI_Sensor_Node (firmware) - rewritten for new hardware, DONE
2. Database + Client - scanned and fixed, DONE
3. NPMAI_Server - scanned and fixed (rounds 1-3), DONE except the items under "Open items"
   - Ingestion (Layer 2), physics service (Layer 3), Layer 4, Layer 5 (LLM), Layer 6, website, physics maths: DONE
   - Missing infra files (requirements, Dockerfiles, docker-compose, .env.example) written but UNTESTED (no Docker here)
4. Next, in this order (agreed with the user): (a) TimescaleDB check, (b) frontend work, (c) first real run
   (firmware build, docker compose up) and fix what it shows. Hardware installation prep runs in parallel.
5. README.md rewritten (physics explained for a 9th/10th grader + hardware/firmware/server/frontend); the old
   firmware README moved to NPMAI_Sensor_Node/README.md.

## Locked hardware decisions (Node-v2, 12-breaker floor panel, BOM total ~₹1,343)
- ESP32-C3 SuperMini, zero-PCB perfboard build, DIN-rail ABS enclosure
- 12x ZMCT103C CTs (1000:1) -> mux 1 (GPIO0); 13x NTC 10k B3950 (12 breaker lugs + 1 ambient) -> mux 2 (GPIO1)
- Mux select lines shared: GPIO 6/7/8/10. Failsafe GPIO4 (ULN2003A -> SRD-05VDC relay + buzzer). Reset button GPIO9
- Power: HLK-PM01 + 10D471K MOV + 0.5A slow-blow fuse
- OPEN hardware decisions (no code impact except the first):
  - CT burden resistor: BOM says 56 ohm (good to ~10 A). Firmware default is 33 ohm (good to ~16-20 A).
    CT_BURDEN_OHMS in config.h MUST equal the resistor actually soldered.
  - Thermistor beads must be insulated (heat-shrink + Kapton) before touching 230V lugs
  - Add 10k pulldown on GPIO4; 220-470uF cap on 5V rail; check relay coil voltage >= 3.75V
  - Perfboard mains clearance / enclosure fit; CTs are ring type (de-energised install by electrician)
  - NTC wiring assumed: 3V3 -> 10k -> node -> NTC -> GND (else set NTC_ON_BOTTOM false)

## Fixes done
### Firmware (NPMAI_Sensor_Node)
- Replaced ADS1115/MLX90640/TCA9548A code with mux + ESP32 ADC + NTC (AnalogMux, CurrentSensor, ThermalSensor)
- True-RMS now uses mean(x^2)-mean(x)^2 over 100 ms (old offset filter could not settle)
- Watchdog (30 s), relay forced off first thing at boot, first sample runs immediately after restart
- Restart reason printed and sent once to building/{id}/panel/{id}/status
- ThermalSensor.h was missing from the repo (old code could not compile) - created
- Averaging bug: failed sensor reads were counted as zeros. Now each quantity has its own count and a
  breaker with no valid data for the minute is skipped
- MQTT socket timeout 5 s (so a dead broker cannot starve the watchdog)
- Known/accepted: a disconnected thermistor is logged and skipped, it does NOT trip the relay;
  accuracy near the 90 C trip point is about +-2-3 C until calibrated

### Database (now numbered 001-008 so they run in dependency order)
- Files had no numeric prefix; alphabetical order ran compression before the table existed
- Removed derived_metrics -> raw_telemetry foreign key (TimescaleDB does not support FKs to hypertables;
  it would also block the 180-day retention)
- Unique constraints are now added only if missing (old DROP+ADD failed on re-run)
- Verified on real Postgres with Timescale functions stubbed; real TimescaleDB not yet tested

### Client
- provision_device.py: DB change + EMQX credential are now one atomic step; IDs validated
  (1-23 chars: letters, digits, - _) because they go into MQTT topics and the firmware's 24-byte buffers
- mqtt_user.py: clear errors for missing settings and wrong dashboard password

### Server (so far)
- Folder layout: imports expect app/physics, app/layer5, app/layer6, app/llm, app/fcm -> moved those
  folders under app/ (+ __init__.py files)
- Renamed anamoly_model.py -> anomaly_model.py, derive_metrics_writer.py -> derived_metrics_writer.py,
  feature_state_score.py -> feature_state_store.py (imports pointed at the correct names)
- Readings with timestamp 0 (clock not synced) are stored with server receive time instead of 1970
- Graceful shutdown writes out readings still in the queue
- MQTT path checks topic building_id against the device's registered building
- Physics service re-checks for orphaned stream messages every 60 s (was startup-only, so quick
  restarts left messages stuck forever)

### Server round 2
- Layer 6: app/fcm/client.py was a copy of fcm/auth.py and app/layer6/dedup.py a copy of priority_mapping.py
  (copy-paste mix-up). Wrote the real FCMClient (HTTP v1, outcomes SENT/TOKEN_INVALID/RATE_LIMITED/
  TRANSIENT_ERROR/REJECTED, 3 attempts, data values stringified, never raises) and is_severity_change
  (push only if this severity has not yet been successfully delivered in the joint's current run; failed or
  no-device pushes are retried on the next result; building-wide alerts deduplicated per building)
- Dispatcher now keeps working without Firebase configured (alerts still recorded for the in-app feed,
  send_outcome='fcm_not_configured')
- Layer 4: naive epoch datetime made timezone-aware; ingestion IDs restricted to letters/digits/-/_
  (they become file names for anomaly models)
- Tested on real Postgres + mock Firebase (23 checks) and a 300-reading healthy-vs-degrading simulation
  (healthy stays "healthy", degrading reaches "serious" with a projected-days number). Real Firebase and
  real Google credentials are NOT tested.

### Server round 3 (LLM layer, Layer 5, API, website, physics, infra)
- LLM: default models updated (anthropic claude-sonnet-5-5, gemini gemini-3.5-flash; gemini-1.5-pro was retired);
  spend cap now counts calls to models with no price entry (a model rename used to switch the cap off);
  Gemini API key moved from the URL to a header (it leaked into error logs); Gemini thinking tokens counted;
  empty/refused responses now fail over to the next provider; OpenAI adapter uses max_completion_tokens and no
  temperature (newer models reject them); providers with no API key are skipped
- Layer 5 audit: the prompt allows a JSON array but the parser only accepted one object, so the whole audit was
  discarded exactly when several joints had problems. Now accepts both, stores each entry against its joint
  (output schema gained panel_id/breaker_id), drops entries about joints that were not in the data (hallucinations)
- Layer 5 queries: "latest row per joint" was taken AFTER filtering to non-healthy rows, so a joint that had
  recovered still looked "serious" forever (event alerts and the chat fallback). Fixed (latest first, then filter).
  Event alerts now fire again if a joint recovers and later degrades again. Deactivated/demo devices excluded.
- Grounding check flagged every hyphenated word ("long-term", "24-hour") as a fake joint, so nearly every chat
  answer was marked ungrounded. Now only ID-shaped tokens with the building's own ID style are flagged.
- API: chat + notification-token routes were mounted nowhere and had no login. New app/api_main.py (port 8001);
  website issues a signed token (POST /api/api-token, also email+password for the mobile app), API verifies it
  with the shared SECRET_KEY and takes building/user from the token, never from the request body.
- Website: SECRET_KEY no longer defaults to a public string (random temporary key + warning); building ids are
  topic-safe, <=20 chars and unique (old ones could contain '+' or '.', exceed 23 chars, or collide); demo seeding
  gets unique panel/device ids per building (the second account's demo used to break) and inserts INACTIVE
  devices (no LLM spend, no push alerts); SameSite cookie; debug mode off by default; clean 400 on junk bodies
- Provisioning refuses a panel_id already used by another building (all telemetry tables are keyed by panel_id
  alone, so a shared name would mix two buildings' data)
- Physics: TESPy model verified against the closed-form answer with tespy 0.12.2 (within 0.1 K) and CoolProp 8.1.
  PyPSA cross-check was wrong (ratio ~256,000,000 instead of ~1, errors on small values) - rewritten as a balanced
  three-phase check, now 1.000 for realistic values (tested on pypsa 1.4.0)
- Infra written: NPMAI_Server/requirements.txt (resolves), NPMAI_Server/Dockerfile, website/Dockerfile,
  docker-compose.yml (timescaledb, migrate, redis, emqx, emqx-init, ingestion, physics, features, audit,
  dispatcher, api, website, + `provision` tool), .env.example. Comments naming old migration files updated.
- Tests now in the repo: test/test_physics.py (pytest, 13 checks) and test/harness/check_*.py (integration)

## Open items / next
0. MQTT broker permissions (explained to the user, NOT yet implemented): devices authenticate but may publish or
   subscribe to ANY topic, and the MQTT ingestion path trusts the device_id inside the payload (it cannot see which
   login published it). A device with a stolen login could send fake readings as another panel. Fix plan:
   when provisioning, also create per-device EMQX authorization rules (publish only to building/<b>/panel/<p>/...,
   nothing else), give the ingestion login subscribe-only on the telemetry filter, default deny. Needs a real EMQX
   to test. Also TLS (port 8883).
0b. Design caution found while writing the README: learning windows in app/config.py (baseline_min_readings=100,
   feature_baseline_min_readings=168, anomaly_model_min_training_rows=336, slope_min_readings=24) assume slower
   data than 1 reading/minute (comments say hourly). At 1/min the first baseline is learned in under 2 hours, so
   it could "learn" a joint that is already loose. Review values / install on freshly tightened joints.
1. NOT verified: OpenAI (gpt-4o) and Grok (grok-4) model names, and every price in app/llm/pricing.py
   (placeholders). Gemini model name rests on Google Cloud docs only. Confirm all in each provider's dashboard.
2. docker-compose.yml never run: EMQX image tag/env var names, TimescaleDB image tag, first-start order may need
   small fixes. EMQX topic permissions are NOT configured: any device login can publish/subscribe to any topic.
   TLS for MQTT/HTTPS not set up. Real TimescaleDB behaviour (hypertables, compression) never tested.
3. Per-breaker physics config still has generic placeholders (app/breaker_thermal_config.py,
   app/breaker_risk_config.py) - projected_days_to_critical is meaningless until real breaker ratings are entered.
4. Website: no login rate limiting; minimum password length is only 6; chat console UI and the mobile/desktop apps
   (Layers 8/9) do not exist yet; the dashboard does not show the Layer 5 explanations.
5. Physics service runs CoolProp/TESPy/PyPSA inside the async loop (blocks it ~0.1-0.3 s per reading) - fine for a
   pilot; move to a thread if throughput matters.
6. Known limitation: readings that arrive late (device ring buffer flushed after an outage) have older
   timestamps than Layer 4's watermark, so Layer 4 never includes them in EWMA/CUSUM
7. Minor: if Layer 4 fails midway through a batch, residual-baseline samples already recorded are counted again
   on retry (tiny bias)
8. Improvement (not a bug): ingestion MQTT client ID changes every start and uses a clean session, so messages
   published while the server is down are lost; use a stable client ID + persistent session
9. Hardware: failsafe is MCU-only; consider a hardware backstop beyond the watchdog. Thermistor/CT hardware items
   under "Locked hardware decisions" are still open.
10. test/simulate_device.py and simulate_layer4_data.py were only skimmed, not run end-to-end.

## How testing was done (sandbox, no real hardware)
- Firmware: syntax-checked against stub Arduino headers (cannot compile for the chip here) - first real build is the real test
- SQL: run twice on real Postgres via pgserver, Timescale functions stubbed
- Client scripts: against real Postgres + a mock EMQX API (13 checks)
- Server ingestion/physics service: real Postgres + real Redis (9 checks); CoolProp/TESPy/PyPSA not installed there
- Round 3: LLM adapters against a mock HTTP server, audit/event/chat/API/website on real Postgres (53 checks);
  physics libraries really installed (CoolProp 8.1, tespy 0.12.2, pypsa 1.4.0) and pytest run (23 checks total).
  Scripts are in test/harness/ (see its README). Real Anthropic/OpenAI/Gemini/Grok/Firebase calls were NOT made.
