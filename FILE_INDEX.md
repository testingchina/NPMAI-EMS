# File index

Every file in the repo, grouped by folder. Lines = number of lines. Empty `__init__.py` files only mark folders as Python packages.


## (repo root)

- `.env.example` (44 lines)
- `.gitignore` (6 lines)

## Client

- `mqtt_user.py` (110 lines) - One-shot startup task (run by the `emqx-init` service in docker-compose.yml): ensures EMQX's built_in_database...
- `provision_device.py` (155 lines) - Provision a new ESP32 device: generates its HTTPS API key + MQTT credential, registers it in the `devices` tab...

## Database

- `001_extension_and_hypertable.sql` (69 lines)
- `002_devices.sql` (24 lines)
- `003_compression_and_retention.sql` (46 lines)
- `004_derived_metrics.sql` (102 lines)
- `005_features_and_risk.sql` (147 lines)
- `006_llm_usage_and_config.sql` (50 lines)
- `007_layer6_notifications.sql` (50 lines)
- `008_users.sql` (12 lines)

## NPMAI_Sensor_Node

- `AnalogMux.cpp` (25 lines)
- `AnalogMux.h` (17 lines)
- `CurrentSensor.cpp` (71 lines)
- `CurrentSensor.h` (15 lines)
- `Failsafe.cpp` (38 lines)
- `Failsafe.h` (23 lines)
- `MQTTHandler.cpp` (108 lines)
- `MQTTHandler.h` (37 lines)
- `NPMAI_Sensor_Node.ino` (222 lines)
- `README.md` (95 lines)
- `Reading.h` (19 lines)
- `RingBuffer.cpp` (32 lines)
- `RingBuffer.h` (64 lines)
- `ThermalSensor.cpp` (36 lines)
- `ThermalSensor.h` (17 lines)
- `TimeSync.cpp` (25 lines)
- `TimeSync.h` (17 lines)
- `WiFiManager.cpp` (32 lines)
- `WiFiManager.h` (23 lines)
- `config.h` (119 lines)
- `platformio.ini` (16 lines)

## NPMAI_Server

- `Dockerfile` (13 lines)

## NPMAI_Server/app

- `__init__.py` (0 lines)
- `anomaly_model.py` (132 lines) - Unsupervised anomaly scoring - the ONLY option available today, since no labeled_incidents rows exist yet for ...
- `api_auth.py` (49 lines) - Authentication for the user-facing API (chat console + notification tokens).
- `api_main.py` (36 lines) - The user-facing API process: Layer 5 chat console + Layer 6 notification-token registration. Kept separate fro...
- `baseline.py` (136 lines) - Per-joint baseline tracking (requirement #5): a brand-new breaker has no prior R_effective history, so there's...
- `batch_writer.py` (185 lines)
- `breaker_risk_config.py` (54 lines) - Per-breaker risk parameters - rated current and critical temperature rise - mirroring exactly how app/breaker_...
- `breaker_thermal_config.py` (56 lines) - Per-breaker thermal-model geometry, mirroring how config.h's NODES table holds per-breaker CALIBRATION values ...
- `config.py` (206 lines)
- `db.py` (30 lines)
- `derived_metrics_writer.py` (70 lines) - Writes one row per processed reading to derived_metrics. Two entry points:

## NPMAI_Server/app/fcm

- `__init__.py` (0 lines)
- `auth.py` (58 lines) - FCM's HTTP v1 API (the ONLY current API - the legacy key-based API was deprecated in June 2023 and fully remov...
- `client.py` (205 lines) - Sends one push notification through FCM's HTTP v1 API. Auth (the OAuth2 access token) comes from fcm/auth.py; ...

## NPMAI_Server/app

- `feature_baseline.py` (128 lines) - Per-joint RESIDUAL baseline tracking - the Layer 4 counterpart to app/baseline.py's R_nominal tracking in Laye...
- `feature_math.py` (169 lines) - Pure, DB-free math for Layer 4. Every function here was verified against a 45-day synthetic healthy-vs-degradi...
- `feature_processor.py` (204 lines) - Orchestrates the full Layer 4 pipeline for ONE joint's pending readings: load persistent state -> stream EWMA/...
- `feature_service.py` (163 lines) - Layer 4 entrypoint: a standalone asyncio process (same pattern as app/physics_service.py - separate from both ...
- `feature_state_store.py` (122 lines) - Loads/saves each joint's persistent joint_feature_state row - the EWMA and CUSUM running values, plus last_pro...

## NPMAI_Server/app/layer5

- `__init__.py` (0 lines)
- `audit_scheduler.py` (60 lines) - Our own scheduling logic - no APScheduler, no cron library. Default audit times are 09:00, 13:45, 22:18 (match...
- `audit_service.py` (235 lines) - Layer 5's audit entrypoint - standalone process, same pattern as physics_service.py and feature_service.py (ne...
- `chat_service.py` (77 lines) - The interactive chat console backend - a FastAPI router meant to be mounted into a small dedicated app (or int...
- `grounding_check.py` (71 lines) - The concrete hallucination guardrail for the chat console (requirement: "if the retrieved context doesn't cont...
- `output_schema.py` (82 lines) - The structured JSON shape every audit/alert response must conform to, per Layer 6/7's consumption contract. Va...
- `prompt_templates.py` (30 lines) - Exact prompt text - kept as plain strings, reviewable/tunable directly, per the explicit request to see and ad...
- `retrieval.py` (141 lines) - "RAG" here means retrieving relevant STRUCTURED rows from Postgres, not vector-embedding-based document retrie...

## NPMAI_Server/app/layer6

- `__init__.py` (0 lines)
- `dedup.py` (61 lines) - Decides whether a push notification is worth sending, based on what this joint's notification history already ...
- `dispatcher_service.py` (171 lines) - Layer 6 entrypoint - standalone process, same polling pattern as Layers 3-5 (polls layer5_outputs WHERE NOT di...
- `priority_mapping.py` (37 lines) - Pure mapping from severity_band (Layer 4/5's output) to what kind of notification this deserves - kept as one ...
- `token_routes.py` (63 lines) - The mobile/desktop app (Layers 8/9) calls these on login/logout and whenever FCM issues a fresh token (which h...

## NPMAI_Server/app/llm

- `__init__.py` (0 lines)
- `anthropic_provider.py` (71 lines) - Anthropic's Messages API - genuinely different from the OpenAI shape in three ways that matter for this adapte...
- `base.py` (68 lines) - The core abstraction every LLM provider in this system implements. Deliberately NOT built on LangChain, LiteLL...
- `gemini_provider.py` (70 lines) - Google Gemini's generateContent API - a third distinct shape: (1) the API key goes in the URL query string (`?...
- `openai_compatible.py` (76 lines) - Covers any provider whose API follows OpenAI's /chat/completions request and response shape - which today incl...
- `pricing.py` (54 lines) - Our own cost tracking, since the whole point of not using LiteLLM is that we don't inherit its dependency, its...
- `registry.py` (96 lines) - Builds LLMProvider instances from config and tries them in order, falling to the next on any LLMError - this I...
- `usage_tracker.py` (79 lines) - Persists every LLM call's cost to llm_usage (migrations/ 006_llm_usage_and_config.sql) and enforces a per-buil...

## NPMAI_Server/app

- `main.py` (75 lines)
- `models.py` (47 lines)
- `mqtt_client.py` (133 lines)

## NPMAI_Server/app/physics

- `__init__.py` (0 lines)
- `pypsa_crosscheck.py` (98 lines) - Independent QA cross-check on R_effective (app/physics/thermal_model.py): build a trivial two-bus PyPSA networ...
- `tespy_model.py` (134 lines) - Forward model: what T_hotspot would a HEALTHY joint (R_effective = r_nominal_ohms, this joint's own learned ba...
- `thermal_model.py` (135 lines) - Layer 3 core physics: back-calculate a joint's effective contact resistance from a temperature reading, and fo...

## NPMAI_Server/app

- `physics_processor.py` (184 lines) - Orchestrates the full Layer 3 pipeline for ONE raw reading: dedup check -> theta_thermal/R_effective (CoolProp...
- `physics_service.py` (216 lines) - Layer 3 entrypoint: a standalone asyncio process (NOT bundled into the Layer 2 FastAPI app) that reads new raw...
- `redis_events.py` (98 lines)
- `routes.py` (94 lines)
- `security.py` (79 lines)

## NPMAI_Server

- `requirements.txt` (20 lines)

## NPMAI_Server/website

- `Dockerfile` (11 lines)
- `app.py` (334 lines) - NPMAI-PEMS website backend. Serves the marketing page and a dashboard backed by REAL data.
- `requirements.txt` (4 lines)

## NPMAI_Server/website/static/css

- `style.css` (259 lines)

## NPMAI_Server/website/static/js

- `dashboard.js` (140 lines)
- `main.js` (257 lines)

## NPMAI_Server/website/templates

- `auth.html` (73 lines)
- `dashboard.html` (53 lines)
- `index.html` (267 lines)

## (repo root)

- `PEMS_WORKLOG.md` (155 lines)
- `README.md` (523 lines)
- `docker-compose.yml` (189 lines)

## test/harness

- `README.md` (23 lines)
- `check_client_scripts.py` (85 lines)
- `check_layer5_6_website.py` (239 lines)
- `check_migrations.py` (42 lines)
- `check_server_ingestion.py` (98 lines)

## test

- `simulate_device.py` (145 lines) - Simulates one ESP32 device publishing/POSTing telemetry, so you can verify the Layer 2 ingestion pipeline end-...
- `simulate_layer4_data.py` (110 lines) - Generates synthetic derived_metrics rows directly into the DB, for testing the Layer 4 pipeline (feature_proce...
- `test_feature_math.py` (127 lines) - Runnable version of the same verification done by hand before writing feature_math.py - a 45-day synthetic sim...
- `test_physics.py` (62 lines) - Physics checks (CoolProp / TESPy / PyPSA). Skipped automatically when those libraries are not installed. Run: ...
