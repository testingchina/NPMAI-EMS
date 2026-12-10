"""
Voltage, power and energy maths (pure functions, no I/O).

Two different "voltages" live here:
  * JOINT voltage drop = I x R_effective. Real physics from data we already have: the small voltage
    lost across a loose joint. It grows as the joint degrades, and joint_power_loss_w (I^2 x R) is the
    heat (wasted energy) it turns into. Layer 3 stores both in derived_metrics.
  * SUPPLY voltage. The node has no voltage sensor, so supply power/energy is an ESTIMATE using the
    building's nominal voltage and an assumed power factor (building_settings). The website does the
    time-integration in SQL; these helpers are the reference formulas. For measured values, add a
    voltage sensor (e.g. ZMPT101B) and send V_rms in telemetry.
"""


def joint_voltage_drop_mv(i_rms: float, r_ohms: float) -> float:
    return max(i_rms, 0.0) * max(r_ohms, 0.0) * 1000.0


def joint_power_loss_w(i_rms: float, r_ohms: float) -> float:
    return max(i_rms, 0.0) ** 2 * max(r_ohms, 0.0)


def real_power_kw(i_rms: float, volts: float = 230.0, power_factor: float = 0.9) -> float:
    return max(i_rms, 0.0) * volts * power_factor / 1000.0


def energy_kwh(i_rms: float, seconds: float, volts: float = 230.0, power_factor: float = 0.9) -> float:
    return real_power_kw(i_rms, volts, power_factor) * seconds / 3600.0


def cost_inr(kwh: float, tariff_inr_per_kwh: float) -> float:
    return kwh * tariff_inr_per_kwh
