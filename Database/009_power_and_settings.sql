-- Joint voltage drop / heat loss (Layer 3) and per-building electricity settings (website). Safe to re-run.
ALTER TABLE derived_metrics ADD COLUMN IF NOT EXISTS joint_voltage_drop_mv double precision;
ALTER TABLE derived_metrics ADD COLUMN IF NOT EXISTS joint_power_loss_w double precision;

CREATE TABLE IF NOT EXISTS building_settings (
    building_id        text PRIMARY KEY,
    tariff_inr_per_kwh numeric(8,3),               -- NULL until the owner enters it
    nominal_voltage_v  numeric(6,1) NOT NULL DEFAULT 230,
    power_factor       numeric(4,3) NOT NULL DEFAULT 0.90,
    updated_at         timestamptz  NOT NULL DEFAULT now()
);
