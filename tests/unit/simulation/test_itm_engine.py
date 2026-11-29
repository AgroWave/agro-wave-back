"""Unit tests for the Longley-Rice (ITM) link engine backed by itmlogic (INC-07, RN-36, RN-43)."""

import math
from typing import Any

import pytest

from agrowave.modules.simulation.domain.errors import PropagationEngineError
from agrowave.modules.simulation.domain.ports import SampledTerrainProfile
from agrowave.modules.simulation.infrastructure import itm_propagation_engine
from agrowave.modules.simulation.infrastructure.itm_propagation_engine import (
    ItmLongleyRiceEngine,
)

STEP_M = 30.0
# Asymmetric hill: end node (index 0) on low ground, access node (last index) on a slope.
HILL_PROFILE = tuple(
    round(3000.0 + 150.0 * math.exp(-(((i - 20) / 6.0) ** 2)) + 0.5 * i, 3) for i in range(60)
)
PARAMS: dict[str, Any] = {
    "ens0": 301.0,
    "klim": 5,
    "eps": 15.0,
    "sgm": 0.005,
    "mdvar": 11,
    "qc": 50.0,
    "qr": [10.0, 50.0, 90.0],
}
# Computed independently with the itmlogic pipeline of itm_lacalera (qlrps, qlrpfl, avar),
# with the profile ordered from the transmitter (hg[0]) to the receiver (hg[1]).
REFERENCE_LOSS_DB = {10.0: 170.965, 50.0: 170.975, 90.0: 170.981}


def _profile(elevations: tuple[float, ...]) -> SampledTerrainProfile:
    return SampledTerrainProfile(
        distances_m=tuple(i * STEP_M for i in range(len(elevations))),
        elevations_m=elevations,
        step_m=STEP_M,
    )


def _evaluate(
    elevations: tuple[float, ...], tx_height_m: float = 1.5, rx_height_m: float = 15.0
) -> dict[float, float]:
    result = ItmLongleyRiceEngine().evaluate_link(
        profile=_profile(elevations),
        frequency_mhz=915.0,
        tx_height_agl_m=tx_height_m,
        rx_height_agl_m=rx_height_m,
        polarization="VERTICAL",
        propagation_params=PARAMS,
    )
    return {q.reliability_pct: q.loss_db for q in result.quantiles}


def test_ac07_01_itmlogic_is_installed() -> None:
    """The environment built from uv.lock provides the itmlogic package."""
    import itmlogic  # noqa: F401


def test_ac07_02_link_loss_matches_reference() -> None:
    """Path loss per reliability quantile matches the independent itmlogic reference."""
    losses = _evaluate(HILL_PROFILE)

    assert set(losses) == set(REFERENCE_LOSS_DB)
    for quantile, expected in REFERENCE_LOSS_DB.items():
        assert losses[quantile] == pytest.approx(expected, abs=0.1)


def test_ac07_03_profile_orientation_is_consistent() -> None:
    """Swapping both link ends together with their heights yields the same median loss."""
    forward = _evaluate(HILL_PROFILE, tx_height_m=1.5, rx_height_m=15.0)
    backward = _evaluate(tuple(reversed(HILL_PROFILE)), tx_height_m=15.0, rx_height_m=1.5)

    assert forward[50.0] == pytest.approx(backward[50.0], abs=0.5)


def test_ac07_04_engine_failure_never_falls_back(monkeypatch: pytest.MonkeyPatch) -> None:
    """A failure inside itmlogic raises PropagationEngineError instead of returning substitutes."""

    def _broken_qlrpfl(prop: dict[str, Any]) -> dict[str, Any]:
        raise ZeroDivisionError("simulated itmlogic failure")

    monkeypatch.setattr(itm_propagation_engine, "qlrpfl", _broken_qlrpfl)

    with pytest.raises(PropagationEngineError):
        _evaluate(HILL_PROFILE)


def test_ac07_05_kwx_becomes_warning() -> None:
    """A non-zero kwx flag returned by itmlogic keeps the result and adds a warning."""
    result = ItmLongleyRiceEngine().evaluate_link(
        profile=_profile(HILL_PROFILE),
        frequency_mhz=915.0,
        tx_height_agl_m=1.5,
        rx_height_agl_m=15.0,
        polarization="VERTICAL",
        propagation_params=PARAMS,
    )

    assert len(result.quantiles) == 3
    codes = [code for code, _ in result.warnings]
    assert codes == ["KWX_4"]
    assert "ens=" in result.warnings[0][1]
