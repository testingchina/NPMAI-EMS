# NPMAI-PEMS: Predictive Electrical Monitoring System

*A device that spots a loose electrical connection weeks before it can start a fire.*

This README explains the whole project from the very beginning: the physics, the hardware, the
firmware (the code inside the device), the server, and the website. It is written so that a
student in class 9 or 10 can follow it. If a word is new, look it up in the
[glossary](#12-glossary) at the end.

**Honest status (December 2026):** all the code has been written and tested piece by piece on a
laptop-style test setup, but the **whole system has never been run on real hardware or real
servers**. Part [11](#11-what-is-finished-and-what-is-not) lists exactly what is proven and what
is not. Day-to-day progress notes live in [`PEMS_WORKLOG.md`](PEMS_WORKLOG.md).

---

## Contents

1. [The problem in one minute](#1-the-problem-in-one-minute)
2. [The physics, step by step](#2-the-physics-step-by-step)
3. [How the "physics engine" works](#3-how-the-physics-engine-works)
4. [The whole system on one page](#4-the-whole-system-on-one-page)
5. [Hardware: the sensor box](#5-hardware-the-sensor-box)
6. [Firmware: the brain inside the box](#6-firmware-the-brain-inside-the-box)
7. [Server: where the thinking happens](#7-server-where-the-thinking-happens)
8. [Frontend: what people see](#8-frontend-what-people-see)
9. [Running it](#9-running-it)
10. [Testing](#10-testing)
11. [What is finished and what is not](#11-what-is-finished-and-what-is-not)
12. [Glossary](#12-glossary)
13. [Folder map](#13-folder-map)

---

## 1. The problem in one minute

Every building has an electrical panel, the grey box with rows of switches called **breakers**.
Each breaker is connected to a wire by a **joint**: a screw that squeezes the wire against a metal
terminal.

Over months, a joint can slowly **loosen**. Heating up and cooling down again and again makes the
metal expand and shrink, and the screw works itself loose a tiny bit each time.

A loose joint is a bad squeeze. Electricity has a harder time passing through it, so that spot
gets **hotter**. Heat makes the metal expand more, which loosens it even more. It is a slow
vicious circle that can take **weeks to months**. At the end of it, the joint can get hot enough to
melt plastic and start a fire. Loose connections are a well-known cause of electrical fires.

**The catch:** a joint that is slowly going bad looks completely normal from the outside, until the
last few days. Nobody opens the panel every week with a thermal camera.

**Our idea:** put a small box in the panel that watches every breaker's wire all the time, works out
whether each joint is slowly getting worse, and sends a warning *early*, while there is still time
to call an electrician and tighten a screw.

---

## 2. The physics, step by step

You learn all of this in school. We just chain it together.

### Step 1: Current and resistance

- **Current** (symbol *I*, measured in **amps**, A) is how much electricity flows through a wire.
  Think of water flowing through a pipe.
- **Resistance** (symbol *R*, measured in **ohms**, Ω) is how hard it is for the electricity to get
  through. Think of how narrow or blocked the pipe is.

A good, tight joint has a tiny resistance (about a thousandth of an ohm). A loose joint has a
bigger one.

### Step 2: Resistance makes heat (Joule heating)

When current pushes through resistance, some electrical energy turns into heat. The heat power is:

> **Heat power (watts) = I² × R**

Note the **square** on the current: double the current and you get **four times** the heat.

*Example.* A good joint with R = 0.001 Ω carrying 10 A makes 10 × 10 × 0.001 = **0.1 watt**.
If the joint loosens to R = 0.004 Ω, the same 10 A makes **0.4 watt**: four times as much heat from
the same current.

### Step 3: Heat must escape, so the joint settles at a hotter temperature

The joint loses heat to the air around it, like a hot cup of tea cooling down. The hotter the joint
is compared to the air, the faster it loses heat. It stops getting hotter when the heat leaving
equals the heat being made.

How easily heat escapes is described by the **thermal resistance**, θ ("theta"), in kelvin per watt
(K/W; one kelvin of temperature difference is the same size as one °C). A joint with θ = 48 K/W
becomes 48 °C hotter than the air for every watt of heat it makes.

> **Temperature rise (°C) = heat power × θ = I² × R × θ**

*Continuing the example* (θ ≈ 48 K/W for a small terminal):

| Joint | Heat | Temperature above the air |
|---|---|---|
| Good (0.001 Ω) at 10 A | 0.1 W | about **5 °C** |
| Loosened (0.004 Ω) at 10 A | 0.4 W | about **19 °C** |
| Badly loose (0.006 Ω) at 10 A | 0.6 W | about **29 °C** |

### Step 4: Why temperature alone is not enough

Here is the trap that makes simple "temperature alarm" devices unreliable:

- A **healthy** joint carrying a **big** load (30 A, 0.001 Ω) makes 30 × 30 × 0.001 = 0.9 W → **44 °C** above the air.
- A **loose** joint carrying a **small** load (15 A, 0.004 Ω) makes 15 × 15 × 0.004 = 0.9 W → **44 °C** above the air.

The two thermometers show the **same temperature**, but one joint is fine and the other is
failing. A plain temperature alarm cannot tell them apart. When the building is quiet at night,
even a very loose joint can look cool because little current is flowing.

### Step 5: The trick: work out the resistance itself

We measure three things (the device does this):

- the current *I* (with a current sensor around the wire),
- the temperature of the joint (a thermistor strapped to it),
- the temperature of the air in the panel (a second thermistor).

Then we run the formula **backwards**:

> **R = (joint temperature − air temperature) ÷ (I² × θ)**

This gives the joint's resistance **no matter how much load is on it**. The healthy-at-30 A joint
and the loose-at-15 A joint now come out as 0.001 Ω and 0.004 Ω, clearly different. We call this
number **R_effective**.

### Step 6: Watch for the *trend*, not the number

A single resistance value is not the point. The point is the **direction**. If a joint's R_effective
creeps up day after day, its screw is loosening. That slow climb is called **drift**, and drift is
the warning sign we are hunting for.

---

## 3. How the "physics engine" works

The physics engine is the part of the server (Layers 3 and 4) that turns raw readings into a
verdict. It does these things for **every breaker, every minute**.

### 3.1 Learn what "healthy" means for *this* joint (the baseline)

Every joint is a bit different: its size, its wire, its position. So the engine first **learns each
joint's own normal resistance**, called **R_nominal**. It collects the first 100 good readings
(readings taken while at least 1 A flows; below that, the numbers are just noise, and the reading
is marked `low_current_skip`) and averages the resistance. Until then the joint is marked
`baseline_building`.

> **Important:** the engine assumes the joint was in good condition when learning. Install the
> device on joints that were recently checked or tightened.

### 3.2 Work out the "expected" temperature

Now, for each new reading, the engine asks: *"If this joint were still at its healthy resistance,
what temperature would it show at this current?"* It answers with the formula from Step 3
(I² × R_nominal × θ).

θ itself is not a guess. A library called **CoolProp** looks up real properties of air (how well it
conducts heat, how thick it is) at the actual temperature, and a standard textbook formula
(Churchill-Chu, for natural convection) turns them into θ. Another library, **TESPy**, solves the
"expected temperature" with a small heat-flow model. A third, **PyPSA**, builds a tiny electrical
network as a sanity check on the resistance maths; it never makes safety decisions on its own.

### 3.3 The residual: the real alarm signal

> **Residual = measured temperature − expected temperature**

A healthy joint has a residual near **0**, whatever the load. A loosening joint has a residual that
climbs. The residual is what the severity scale uses:

| Residual (°C) | Severity | What it means |
|---|---|---|
| under 1 | **healthy** | Normal. |
| 1 to 4 | **minor** | Slightly warm. Keep an eye on it. |
| 4 to 15 | **intermediate** | Drifting. Likely days to weeks of time left. |
| 15 to 40 | **serious** | Get an electrician to look soon. |
| 40 or more | **emergency** | Act now. |

(Raw temperature is deliberately never used for this scale. During testing, a perfectly healthy
joint that simply ran warm under normal load was wrongly called "serious" when raw temperature was
used.)

### 3.4 Spot the slow trend (Layer 4)

Single readings jump around a little because sensors are noisy. Layer 4 smooths and accumulates
them with three tools:

- **EWMA** (smoothing): a running average that gives newer readings a bit more weight, so noise
  calms down but real change still shows.
- **CUSUM** (a "bucket that fills up"): each time the residual is above the joint's usual noise, a
  little goes into the bucket, and it never empties on its own. Ordinary noise adds nothing; a
  *sustained* shift fills the bucket steadily. A large, growing CUSUM means a real drift.
- **Slope, dR/dt** (speed of drift): over the last 7 days, how fast is the resistance climbing, in
  ohms per day?

Then it estimates **days to critical**: the **critical resistance** is the resistance at which the
joint would reach the edge of "serious" at its full rated current. Days to critical = (critical R −
current R) ÷ (drift per day). If the resistance is not rising, the answer is "not degrading".

An extra machine-learning check (an **Isolation Forest**, retrained weekly per joint) watches for
readings that look odd compared with that joint's own history.

### 3.5 What comes out

For every joint, a row of results: **severity**, **CUSUM**, **drift per day**, and **projected days
to critical**. Everything after this (the AI explanations, the push notifications, the dashboard)
only reads these results. The AI never sees the raw sensor numbers.

---

## 4. The whole system on one page

```
  IN THE BUILDING                          IN THE CLOUD (the "server")
 ┌───────────────────────────┐           ┌──────────────────────────────────────────┐
 │ Panel with 12 breakers    │           │  MQTT broker (EMQX): the post office     │
 │  ├ 12 current sensors     │  WiFi     │        │                                 │
 │  ├ 13 thermistors         │ ───────►  │        ▼                                 │
 │  └ SENSOR BOX (ESP32-C3)  │  MQTT     │  Layer 2  Ingestion ──► database         │
 │      firmware + failsafe  │           │        │                (TimescaleDB)    │
 │      relay + buzzer       │           │        ▼ (Redis queue)                   │
 └───────────────────────────┘           │  Layer 3  Physics: R_effective, residual │
                                         │        ▼                                 │
                                         │  Layer 4  Trend: EWMA, CUSUM, days left  │
                                         │        ▼                                 │
                                         │  Layer 5  AI audits + chat (LLM)         │
                                         │        ▼                                 │
                                         │  Layer 6  Push notifications (Firebase)  │
                                         │  Layer 7  Website / dashboard            │
                                         └──────────────────────────────────────────┘
                                                      │
                                           Layers 8/9 phone and desktop apps (not built yet)
```

| Layer | Name | Job | Status |
|---|---|---|---|
| 1 | Sensor box (hardware + firmware) | Measure current and temperatures, protect locally | Code written, never run on real hardware |
| 2 | Ingestion | Receive readings, check who sent them, store them | Tested with real Postgres + Redis |
| 3 | Physics | Resistance, expected temperature, residual | Tested, libraries really installed |
| 4 | Features and risk | Smoothing, CUSUM, slope, days to critical, severity | Tested with a 300-reading simulation |
| 5 | AI audits and chat | Explain findings in plain language | Tested with a fake AI, never with the real ones |
| 6 | Notifications | Push alerts for serious/emergency | Tested with a fake Firebase |
| 7 | Website | Sign up, log in, see joints by floor | Works in tests; plain first version |
| 8/9 | Phone / desktop apps | Alerts and chat on the go | Not started |

---

## 5. Hardware: the sensor box

One box serves **one panel with up to 12 breakers**. Retail cost for the parts is about **₹1,343**.

### 5.1 What is inside and what each part does

| Part | How many | Job |
|---|---|---|
| ESP32-C3 SuperMini | 1 | The small computer (brain) with WiFi |
| ZMCT103C current transformer | 12 | A ring that goes around a breaker's wire and produces a tiny signal proportional to the current |
| Burden resistor (see note) | 12 | Turns the current transformer's tiny current into a voltage the brain can read |
| NTC 10k thermistor (B3950) | 13 | A bead whose resistance changes with temperature: 12 on the breaker joints, 1 for the panel air |
| CD74HC4067 multiplexer | 2 | A "rotary switch": lets one input of the brain read 12 or 13 sensors one after another |
| HLK-PM01 power module | 1 | Safely turns the panel's 230 V AC into 5 V for the electronics |
| MOV and fuse | 1 + 1 | Protect the power module from surges and short circuits |
| ULN2003A, relay, buzzer | 1 + 1 + 1 | The local alarm: buzzer, plus a relay that can trip an external shunt or alarm |
| Reset button, perfboard, terminals, DIN-rail box | | The rest |

**How the sensors work, in plain words**
- *Current transformer:* when AC current flows in the wire through the ring, it induces a tiny
  copy (1/1000th) of that current in a second coil. We measure it and multiply by 1000.
- *Thermistor:* an electrical part whose resistance falls as it gets hotter. Together with a fixed
  10 kΩ resistor it forms a "voltage divider", so the voltage the brain reads tells it the temperature.

### 5.2 Things to decide or do BEFORE installing (important)

These are not code problems; they need a person with the parts:

1. **Burden resistor value must match the firmware setting.** The parts list says 56 Ω (accurate up
   to about 10 A per wire). The firmware default is 33 Ω (accurate up to about 16 to 20 A).
   `CT_BURDEN_OHMS` in `NPMAI_Sensor_Node/config.h` must equal what is soldered on the board. If it
   does not, current readings are wrong.
2. **Insulate every thermistor bead** with heat-shrink and Kapton tape before it touches a 230 V
   lug. A bare glass bead is not a safe barrier against mains voltage.
3. **Small extras:** a 10 kΩ pulldown resistor on the relay pin (GPIO4) so the relay cannot twitch
   at power-up, and a 220–470 µF capacitor on the 5 V line (WiFi bursts make the voltage dip).
4. **Mains spacing on the perfboard:** keep the 230 V part well apart from the low-voltage part and
   check the board fits in the DIN-rail box.
5. **Thermistor wiring direction:** the firmware assumes 3.3 V → 10 kΩ → node → thermistor → ground.
   If wired the other way, set `NTC_ON_BOTTOM false` in `config.h`.

### 5.3 Installing

> ⚠️ **Mains electricity can kill.** The current transformers are rings, not clamps: each breaker's
> wire has to be disconnected and threaded through its ring. The panel must be switched OFF for this.
> **Have a licensed electrician do the installation.**

Rough order: switch off and lock out the panel → mount the box on the DIN rail → thread each
breaker's **single live wire** (not the whole cable) through its ring → strap one insulated
thermistor to each joint → place the air thermistor in the panel → connect power through the fuse →
power on → check Serial output (see the firmware README).

---

## 6. Firmware: the brain inside the box

The firmware is the program inside the ESP32-C3 (`NPMAI_Sensor_Node/`). Its full technical
README is in [`NPMAI_Sensor_Node/README.md`](NPMAI_Sensor_Node/README.md). In short:

**Every 10 seconds** it does a "round":
1. Reads the air thermistor.
2. For each of the 12 breakers: switches the multiplexers to that channel, measures the current for
   **100 milliseconds** (exactly 5 mains cycles, so the maths is clean), and reads the joint's thermistor.
3. Checks the **failsafe**: if any joint is above **90 °C**, the relay and buzzer switch on
   (and stay on until the temperature drops 5 °C below the limit, or someone presses the reset button).

**Every 60 seconds** it averages the last round readings per breaker and sends one message per
breaker to the server over WiFi using MQTT. (The server can also accept readings over HTTPS; the
test simulator uses that, but the firmware itself does not.) A message holds:
device ID, panel ID, breaker ID, timestamp, current, joint temperature, air temperature, WiFi signal.

**Safety behaviours, built in:**
- The **failsafe works without internet**; it does not depend on the server.
- A **watchdog timer** restarts the chip if the program ever freezes (30 seconds).
- The relay pin is forced OFF the instant the chip starts.
- If WiFi is down, unsent readings wait in memory and are sent later (they are lost if power is cut).
- A thermistor that is unplugged or shorted is reported in the log and skipped; it does **not**
  trip the failsafe, to avoid false alarms. The server will notice the data gap.
- A breaker with no valid readings in a minute is skipped rather than sending made-up numbers.

**Settings you edit** live in `config.h`: WiFi name and password, MQTT address and login, device /
panel / building IDs, the burden resistor, the breaker list, the trip temperature.

**Not yet proven:** the firmware has only been syntax-checked on a laptop. It has never been compiled
for the chip or run. Expect to fix a few small things on the first build.

---

## 7. Server: where the thinking happens

The server is a set of small programs that run together, started by Docker (section 9). Each one does one job.

| Program | What it does |
|---|---|
| **timescaledb** | The database (PostgreSQL + TimescaleDB, built for time-stamped data) |
| **emqx** | The MQTT broker: the "post office" devices send messages to |
| **redis** | A fast mailbox that hands new readings from ingestion to physics |
| **migrate** | Runs once at start: creates all database tables from `Database/001…008` |
| **ingestion** (Layer 2) | Receives readings (MQTT and HTTPS), checks they come from a registered device, saves them in batches |
| **physics** (Layer 3) | Takes each new reading, computes R_effective, expected temperature, residual |
| **features** (Layer 4) | Smoothing, CUSUM, slope, days to critical, severity; weekly anomaly model |
| **audit** (Layer 5) | At each building's set times (default 09:00, 13:45, 22:18) and whenever a joint reaches "intermediate" or worse, asks an AI to explain the situation in plain language |
| **dispatcher** (Layer 6) | Turns serious/emergency results into phone push notifications |
| **api** | Chat console and phone-token registration (needs a login token) |
| **website** | Sign up, log in, dashboard |

### 7.1 The AI layer (Layer 5), and how it is kept honest
- It only receives **processed results** (severity, CUSUM, drift, days to critical), never raw sensor numbers.
- The AI can be Anthropic, OpenAI, Gemini or Grok. One is the primary; the others are backups if it fails.
  Choose in `.env`. A provider without a key is skipped.
- A **daily spend limit** per building (default $5) stops runaway costs.
- A **grounding check** looks for joint names in the AI's chat answers that were never in the data it
  was given, and flags them. The audit code drops any entry about a joint that was not in the data.
- If the AI has no data for a question, it is told to say so instead of guessing.

### 7.2 Notifications (Layer 6)
| Severity | What happens |
|---|---|
| emergency | High-priority push |
| serious | Normal push |
| minor, intermediate | Shown in the app's alert list only (no push, so people are not nagged) |
| healthy | Nothing |

A joint is not pushed about repeatedly for the same severity.

### 7.3 Security basics in place
- Every device has its own MQTT login and its own HTTPS key (stored only as a hash on the server).
- Users log in on the website; passwords are stored hashed.
- Chat and notification requests need a signed, expiring login token; the building comes from the
  token, never from what the caller claims.
- A panel name may belong to only one building (all data is keyed by panel name).

**Known gap:** the MQTT broker does not yet restrict *which topics* a logged-in device may use.
See `PEMS_WORKLOG.md`, open item 2.

### 7.4 Database tables (in `Database/`)
`raw_telemetry` (every reading), `devices`, `derived_metrics` (Layer 3 results), `joint_baseline`,
`joint_features` and `joint_risk_score` (Layer 4), `llm_usage`, `layer5_outputs` (AI explanations),
`device_tokens` and `notification_history` (Layer 6), `users`, and a few helper tables.
Raw readings are compressed after 7 days and deleted after 180 days; the derived results are kept
long-term.

---

## 8. Frontend: what people see

**Exists today (Layer 7, in `NPMAI_Server/website/`):**
- A landing page, **register** and **login** pages.
- A **dashboard**: all joints grouped by floor, the worst severity per floor, and how many joints are flagged.
  It reads the same database the physics engine writes, so it only shows real results (or "no data yet").
- A **"seed demo"** button that fills a new account with fake joints so you can see the screen
  before real hardware is connected. Demo devices are marked inactive: they cannot send data, cost no
  AI money and never trigger notifications.

**Does not exist yet:**
- A chat page in the website (the chat *backend* exists in `api`).
- A screen showing the AI's plain-language explanations and the alert history.
- A page to add devices (today you use the `provision` command).
- The phone and desktop apps (Layers 8/9).

How the website gets a login token for the API: `POST /api/api-token` (logged-in browser, or email +
password for an app). Send the returned token as `Authorization: Bearer <token>` to the `api` service
(port 8001).

---

## 9. Running it

You need Docker with Compose. **This stack has not been run end-to-end yet**, so the first start may
need small fixes.

```bash
cp .env.example .env            # then edit .env: passwords, SECRET_KEY, at least one AI key
docker compose up -d --build
docker compose logs -f migrate emqx-init     # both should finish without errors
```

Open: website `http://localhost:5050`, EMQX dashboard `http://localhost:18083`.

**Add a device** (prints its keys once; copy them into the firmware's `config.h`):

```bash
docker compose run --rm provision --device-id esp32-2F-01 --building-id <your building id> --panel-id panel-2F-main-<site>
```
IDs: 1–23 letters, digits, `-` or `_`. The panel ID must be unique across **all** buildings.

**Flash the firmware:** open `NPMAI_Sensor_Node` in the Arduino IDE (board "ESP32C3 Dev Module", USB
CDC On Boot: Enabled) or PlatformIO. See the firmware README for the libraries.

**Fake a device for testing without hardware:** `python test/simulate_device.py` (see the file's header).

---

## 10. Testing

| What | How | Result |
|---|---|---|
| Maths (smoothing, CUSUM, physics) | `cd NPMAI_Server && python -m pytest ../test -q` | 23 checks pass (needs CoolProp, TESPy, PyPSA installed) |
| Database files, device scripts, ingestion, AI layer, website | `python test/harness/check_*.py` (see `test/harness/README.md`) | All pass on a real Postgres and Redis |
| Firmware | Syntax-checked only | **Never compiled for the chip** |
| Docker setup | Not run | **Untested** |
| Real AI providers, real Firebase, real TimescaleDB, real hardware | Not tested | **Untested** |

---

## 11. What is finished and what is not

**Done and tested in isolation:** the physics and trend maths; ingestion; the database files; device
provisioning; the AI audit/chat logic with login protection; notification logic; the website basics.

**Be aware of before relying on predictions:**
- The "learning" settings in `NPMAI_Server/app/config.py` (baseline of 100 readings, 168 for feature
  baseline, 336 for the anomaly model) were written for slower data than one reading per minute. At one
  reading a minute, the first baseline is learned in under 2 hours. Review them before trusting
  "days to critical".
- Per-breaker physics values (`breaker_thermal_config.py`, `breaker_risk_config.py`) still hold generic
  placeholders (default rated current 20 A, joint size 15 cm²). Enter real values per breaker.
- Thermistor accuracy near the 90 °C trip point is about ±2–3 °C until calibrated.

**Still to do:** the open items in `PEMS_WORKLOG.md` (broker permissions, TimescaleDB check, model names
and prices, hardware items in section 5.2), the frontend features in section 8, and the phone/desktop apps.

---

## 12. Glossary

| Word | Meaning |
|---|---|
| Amp (A) | Unit of electric current |
| Ohm (Ω) | Unit of resistance |
| Breaker | A switch in the panel that cuts power if there is too much current |
| Joint | The screwed connection between a wire and a breaker terminal |
| I²R heating (Joule heating) | Heat made by current through resistance: power = current² × resistance |
| Thermal resistance θ | How many degrees hotter than the air a joint gets per watt of heat (K/W) |
| R_effective | The joint's resistance worked out from temperatures and current |
| R_nominal | The joint's own "healthy" resistance, learned at the start |
| Residual | Measured temperature minus expected temperature: the real alarm signal |
| Drift | A slow, steady climb in resistance over days or weeks |
| EWMA | A running average that favours newer readings |
| CUSUM | A running total that only grows when readings stay above normal noise |
| Current transformer (CT) | A ring that gives a small copy of the current in the wire through it |
| Thermistor (NTC) | A part whose resistance changes with temperature |
| Multiplexer | A rotary switch for reading many sensors through one input |
| Failsafe | A protection that works even if everything else (including internet) fails |
| Watchdog | A timer that restarts the chip if the program freezes |
| Firmware | The program inside the device |
| MQTT | A light messaging system devices use to send data (a "post office") |
| Broker | The server that receives and hands out MQTT messages |
| Topic | The "address" on an MQTT message, like `building/b1/panel/p1/breaker/brk-01/telemetry` |
| LLM | "Large language model", the AI that writes the plain-language explanations |
| Docker / Compose | Tools that start all the server programs together |

---

## 13. Folder map

```
NPMAI-EMS/
├── README.md                 this file
├── PEMS_WORKLOG.md           running progress notes, open items
├── docker-compose.yml        starts the whole server stack
├── .env.example              settings template (copy to .env)
├── NPMAI_Sensor_Node/        firmware for the ESP32-C3 (has its own README)
├── Database/                 001…008 SQL files: all tables
├── Client/                   provision_device.py, mqtt_user.py: set up devices and broker logins
├── NPMAI_Server/
│   ├── app/                  Layers 2–6: ingestion, physics, features, AI, notifications, API
│   │   ├── physics/          CoolProp / TESPy / PyPSA code
│   │   ├── layer5/, llm/     AI audits, chat, provider adapters
│   │   └── layer6/, fcm/     notifications
│   └── website/              Layer 7: Flask website, pages and scripts
└── test/                     maths tests, simulators, integration harness
```
