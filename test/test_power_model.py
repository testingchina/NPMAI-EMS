import os, sys, pytest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "NPMAI_Server"))
from app.physics.power_model import cost_inr, energy_kwh, joint_power_loss_w, joint_voltage_drop_mv


def test_joint_numbers_match_readme_example():
    assert joint_power_loss_w(10, 0.004) == pytest.approx(0.4)
    assert joint_voltage_drop_mv(10, 0.004) == pytest.approx(40.0)


def test_energy_and_cost():
    assert energy_kwh(10, 3600, 230, 1.0) == pytest.approx(2.3)
    assert cost_inr(2.3, 8.0) == pytest.approx(18.4)
