"""Longley-Rice (Irregular Terrain Model) point-to-point propagation engine adapter."""

import math
from typing import Any

from itmlogic.misc.qerfi import qerfi
from itmlogic.preparatory_subroutines.qlrpfl import qlrpfl
from itmlogic.preparatory_subroutines.qlrps import qlrps
from itmlogic.statistics.avar import avar

from agrowave.modules.simulation.domain.errors import PropagationEngineError
from agrowave.modules.simulation.domain.models import PathLossQuantile
from agrowave.modules.simulation.domain.ports import (
    EngineEvaluationResult,
    SampledTerrainProfile,
)

NEPER_TO_DB = 8.685890
ENS_VALID_RANGE_N = (250.0, 400.0)
ITM_MIN_DISTANCE_M = 1000.0
ITM_MIN_HEIGHT_M = 0.5


class ItmLongleyRiceEngine:
    """Adapter evaluating point-to-point Longley-Rice path loss with itmlogic (RN-36, RN-43).

    The terrain profile is ordered from the transmitter (end node, ``hg[0]``) to the
    receiver (access node, ``hg[1]``), as ITM requires. There is no substitute model:
    any failure of itmlogic is raised as ``PropagationEngineError``.
    """

    def evaluate_link(
        self,
        profile: SampledTerrainProfile,
        frequency_mhz: float,
        tx_height_agl_m: float,
        rx_height_agl_m: float,
        polarization: str,
        propagation_params: dict[str, Any],
    ) -> EngineEvaluationResult:
        """Evaluates path loss quantiles and reports the ITM warning flag (kwx != 0).

        Args:
            profile: Terrain elevation profile from the end node to the access node.
            frequency_mhz: Carrier frequency, in MHz.
            tx_height_agl_m: End node antenna height above ground, in meters (m).
            rx_height_agl_m: Access node antenna height above ground, in meters (m).
            polarization: Antenna polarization ('VERTICAL' or 'HORIZONTAL').
            propagation_params: Longley-Rice parameters (ens0, klim, eps, sgm, mdvar, qc, qr).

        Returns:
            EngineEvaluationResult with path loss quantiles in dB and engine warnings.

        Raises:
            PropagationEngineError: If inputs are invalid or itmlogic fails.
        """
        elevations = [float(z) for z in profile.elevations_m]
        if len(elevations) < 2:
            raise PropagationEngineError("Terrain profile requires at least 2 points")
        distance_m = float(profile.distances_m[-1] - profile.distances_m[0])
        if distance_m <= 0.0:
            raise PropagationEngineError("Link distance must be positive")

        try:
            ens0 = float(propagation_params["ens0"])
            klim = int(propagation_params.get("klim", 5))
            eps = float(propagation_params.get("eps", 15.0))
            sgm = float(propagation_params.get("sgm", 0.005))
            mdvar = int(propagation_params.get("mdvar", 11))
            qc = float(propagation_params.get("qc", 50.0))
            raw_qr = propagation_params.get("qr", [50.0])
            qr_list = sorted(float(q) for q in raw_qr) if isinstance(raw_qr, list) else [50.0]
            ipol = int(
                propagation_params.get("ipol", 0 if polarization.upper() == "HORIZONTAL" else 1)
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise PropagationEngineError(f"Invalid Longley-Rice parameters: {exc}") from exc

        try:
            n_intervals = len(elevations) - 1
            zsys = sum(elevations) / len(elevations)
            wn, gme, ens, zgnd = qlrps(frequency_mhz, zsys, ens0, ipol, eps, sgm)
            prop: dict[str, Any] = {
                "wn": wn,
                "gme": gme,
                "ens": ens,
                "zgnd": zgnd,
                "hg": [tx_height_agl_m, rx_height_agl_m],
                "klim": klim,
                "klimx": 0,
                "lvar": 5,
                "mdvarx": mdvar,
                "kwx": 0,
                "pfl": [n_intervals, distance_m / n_intervals, *elevations],
            }
            prop = qlrpfl(prop)
            free_space_db = NEPER_TO_DB * math.log(2.0 * prop["wn"] * prop["dist"])
            z_confidence = qerfi([qc / 100.0])[0]

            quantiles: list[PathLossQuantile] = []
            for reliability_pct in qr_list:
                z_reliability = qerfi([reliability_pct / 100.0])[0]
                prop["lvar"] = 5
                variability_db, prop = avar(z_reliability, 0.0, z_confidence, prop)
                loss_db = float(free_space_db + variability_db)
                if not math.isfinite(loss_db):
                    raise ValueError(f"non-finite path loss for qr={reliability_pct}")
                quantiles.append(
                    PathLossQuantile(
                        reliability_pct=reliability_pct,
                        confidence_pct=qc,
                        loss_db=round(loss_db, 2),
                    )
                )
        except PropagationEngineError:
            raise
        except Exception as exc:
            raise PropagationEngineError(f"itmlogic failed to evaluate the link: {exc}") from exc

        warnings: list[tuple[str, str]] = []
        kwx = int(prop.get("kwx", 0))
        if kwx != 0:
            warnings.append(
                (f"KWX_{kwx}", self._describe_kwx(kwx, prop, tx_height_agl_m, rx_height_agl_m))
            )
        return EngineEvaluationResult(quantiles=tuple(quantiles), warnings=tuple(warnings))

    @staticmethod
    def _describe_kwx(
        kwx: int, prop: dict[str, Any], tx_height_m: float, rx_height_m: float
    ) -> str:
        """Builds a warning message with the ITM inputs that fall outside its validity range."""
        ens = float(prop["ens"])
        dist_m = float(prop["dist"])
        causes: list[str] = []
        if not ENS_VALID_RANGE_N[0] <= ens <= ENS_VALID_RANGE_N[1]:
            causes.append("surface refractivity corrected by altitude is outside 250-400 N-units")
        if dist_m < ITM_MIN_DISTANCE_M:
            causes.append("distance is below 1 km")
        if min(tx_height_m, rx_height_m) < ITM_MIN_HEIGHT_M:
            causes.append("an antenna height is below 0.5 m")
        detail = "; ".join(causes) if causes else "see ITM validity limits"
        return (
            f"Longley-Rice returned kwx={kwx} (ens={ens:.1f} N-units, dist={dist_m:.0f} m): "
            f"{detail}."
        )
