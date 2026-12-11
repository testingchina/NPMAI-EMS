"""
Physics checks (CoolProp / TESPy / PyPSA). Skipped automatically when those
libraries are not installed. Run:  cd NPMAI_Server && python -m pytest ../test -q
"""
import logging
import math
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "NPMAI_Server"))
logging.disable(logging.CRITICAL)

pytest.importorskip("CoolProp")
pytest.importorskip("tespy")
pytest.importorskip("pypsa")

from app.physics.pypsa_crosscheck import cross_check_loss_ratio  # noqa: E402
from app.physics.tespy_model import PhysicsSolveError, compute_expected_t_tespy  # noqa: E402
from app.physics.thermal_model import (  # noqa: E402
    compute_r_effective, compute_theta_thermal, expected_delta_t_closed_form,
)


def test_theta_thermal_is_plausible_and_falls_with_bigger_area():
    small = compute_theta_thermal(25.0, 45.0, 0.0015, 0.02)
    big = compute_theta_thermal(25.0, 45.0, 0.003, 0.02)
    assert 10 < small < 200            # K/W, order of magnitude for a small terminal in still air
    assert big == pytest.approx(small / 2, rel=1e-6)


def test_r_effective_round_trips_through_closed_form():
    theta = compute_theta_thermal(25.0, 45.0, 0.0015, 0.02)
    r = compute_r_effective(10.0, 45.0, 25.0, theta)
    assert expected_delta_t_closed_form(10.0, r, theta) == pytest.approx(20.0, rel=1e-9)


def test_r_effective_clamped_when_not_hotter_than_ambient():
    assert compute_r_effective(10.0, 24.0, 25.0, 40.0) == 0.0


@pytest.mark.parametrize("i,r,theta,ta", [(10.0, 0.004, 48.48, 25.0), (30.0, 0.002, 30.0, 35.0), (0.5, 0.01, 60.0, 20.0)])
def test_tespy_matches_closed_form_within_a_fraction_of_a_degree(i, r, theta, ta):
    expected = ta + expected_delta_t_closed_form(i, r, theta)
    assert compute_expected_t_tespy(i, r, theta, ta) == pytest.approx(expected, abs=0.3)


def test_tespy_rejects_bad_input():
    with pytest.raises(PhysicsSolveError):
        compute_expected_t_tespy(10.0, 0.004, -1.0, 25.0)


@pytest.mark.parametrize("i,r", [(1, 0.001), (10, 0.001), (10, 0.004), (50, 0.0005), (0.5, 0.01)])
def test_pypsa_cross_check_ratio_is_about_one(i, r):
    # The first version of this check returned ~256,000,000 here.
    assert cross_check_loss_ratio(i, r) == pytest.approx(1.0, abs=0.01)


def test_pypsa_cross_check_returns_none_when_nothing_to_check():
    assert cross_check_loss_ratio(0.0, 0.001) is None
    assert cross_check_loss_ratio(10.0, 0.0) is None
