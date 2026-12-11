"""
Independent QA cross-check on R_effective (app/physics/thermal_model.py):
build a trivial two-bus PyPSA network with a Line whose resistance is
R_effective and a Load equal to the I^2*R power it should be dissipating,
run an AC power flow, and compare PyPSA's own computed line loss back
against I^2*R. For a simple resistive branch these should agree almost
exactly (ratio close to 1.0) - divergence signals either a numerical
issue in our own R_effective calc or genuinely implausible input.

This is NOT part of the core pipeline: it doesn't gate baseline
completion, doesn't affect residual/status, and its failure never marks
a reading 'physics_failed' (see app/physics_processor.py). It's a QA
signal recorded alongside the row (derived_metrics.pypsa_cross_check_ratio)
for anyone auditing the physics later - the same spirit as the pilot's
own manual "ratio ~1.01" validation.

---- Units gotcha (tested with pypsa 1.4.0) ----

PyPSA bus voltages are in kV and all real/reactive power quantities
(p_set, s_nom, etc.) are in MW/MVAr by default - NOT kW/V. Our loss
figure starts in Watts (I_rms^2 * R_effective), so it's divided by 1e6
(W -> MW) before it goes anywhere near p_set. Skipping this conversion
is exactly what previously produced a "Matrix is exactly singular" error
in testing: PyPSA doesn't reject wrong units, it just hands the solver a
power-flow problem whose real answer requires an effectively-infinite
voltage/reactive response, and the AC power flow's admittance matrix
becomes numerically singular trying to solve it.
"""
import logging
import math

import pypsa

logger = logging.getLogger(__name__)


class CrossCheckError(Exception):
    """Raised when the PyPSA cross-check network fails to build or solve.
    Always non-fatal to the caller - see module docstring."""


def cross_check_loss_ratio(i_rms: float, r_effective_ohms, v_nom_kv: float = 0.4):
    """
    Returns (expected balanced three-phase loss 3*I^2*R) / (PyPSA's computed line loss), which should
    sit close to 1.0. Returns None when there's nothing meaningful to
    check (zero current or zero resistance) rather than raising - that's
    a legitimate "nothing to cross-check", not a failure.
    """
    if r_effective_ohms is None or r_effective_ohms <= 0 or i_rms is None or i_rms <= 0:
        return None

    # PyPSA models a BALANCED THREE-PHASE system, so both sides of the comparison
    # must be three-phase quantities:
    #   - the load must draw i_rms in every phase:  P = sqrt(3) * V_LL * I
    #   - PyPSA's line loss is therefore 3 * I^2 * R
    # The first version set the load to the joint's tiny I^2*R heat (watts), which made
    # PyPSA push almost no current through the line, so the "ratio" came out around
    # 256,000,000 instead of ~1.0 (and errored on small values). Verified against
    # PyPSA 1.4.0: this version gives 1.0000 for 1-50 A at realistic resistances.
    # (Only at extreme voltage drop - e.g. 100 A through 0.1 ohm - does it drift,
    # to ~0.91, because the voltage at the load really has fallen by then.)
    p_load_mw = math.sqrt(3.0) * v_nom_kv * i_rms / 1000.0                 # kV * A = kW, /1000 = MW
    expected_loss_mw = 3.0 * i_rms ** 2 * r_effective_ohms / 1_000_000.0   # W -> MW, see module docstring

    try:
        n = pypsa.Network()
        n.add("Bus", "source", v_nom=v_nom_kv)
        n.add("Bus", "joint", v_nom=v_nom_kv)
        n.add(
            "Line", "joint_conductor",
            bus0="source", bus1="joint",
            r=r_effective_ohms,
            # Small non-zero reactance keeps the admittance matrix
            # well-conditioned - a purely-resistive (x=0) line is a
            # common contributor to the singular-matrix failure mode
            # noted above.
            x=max(r_effective_ohms * 0.01, 1e-6),
            s_nom=1.0,
        )
        n.add("Generator", "incomer", bus="source", control="Slack")
        n.add("Load", "joint_load", bus="joint", p_set=p_load_mw, q_set=0.0)

        n.pf()

        p0 = n.lines_t.p0["joint_conductor"].iloc[0]
        p1 = n.lines_t.p1["joint_conductor"].iloc[0]
        line_loss_mw = abs(p0 + p1)

        if line_loss_mw != line_loss_mw or line_loss_mw <= 0:  # NaN check, no numpy import needed
            raise CrossCheckError("PyPSA returned a non-finite or zero line loss")

        return expected_loss_mw / line_loss_mw

    except CrossCheckError:
        raise
    except Exception as exc:
        logger.debug("PyPSA cross-check raised for i_rms=%s r_effective=%s: %s", i_rms, r_effective_ohms, exc)
        raise CrossCheckError(str(exc)) from exc
