# What changed
Copy each file to the same path in your repo.

Physics: `Database/009_power_and_settings.sql` (run it), `app/physics/power_model.py` (new), `app/physics_processor.py`, `app/derived_metrics_writer.py`, `test/test_power_model.py`.
Website: `website/app.py` (energy, settings, live joint data, demo telemetry), `requirements.txt` (+tzdata), templates `index/auth/dashboard.html`, static `style.css`, `theme.js` (new), `main.js`, `dashboard.js`.
Env (optional): `BUILDING_TZ` (default Asia/Kolkata).
Not in this drop: CE OTP portal, certificate PDF generation, certificate links in the dashboard.
