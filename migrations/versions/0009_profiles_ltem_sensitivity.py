"""Set the predefined LTE-M profile sensitivity to the SIM7070G-HP datasheet value.

The seed (0003) used -130 dBm for LTE-M, the same as NB-IoT, without a source. The
SIM7070G-HP hardware design (Table 27) gives a typical LTE-M sensitivity of -108.3 dBm in
band B28. Only the predefined profile changes: scenarios and simulations keep the values
they copied when they were created.

Revision ID: 0009_profiles_ltem_sensitivity
Revises: 0008_add_simulation_coverage
Create Date: 2026-11-29
"""

from collections.abc import Sequence
from uuid import UUID

import sqlalchemy as sa
from alembic import op

revision: str = "0009_profiles_ltem_sensitivity"
down_revision: str | None = "0008_add_simulation_coverage"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PROFILE_LTEM_ID = UUID("00000000-0000-0000-0000-000000000005")
LTEM_SENSITIVITY_DBM = -108.3
PREVIOUS_SENSITIVITY_DBM = -130.0


def _set_sensitivity(value_dbm: float) -> None:
    """Update the reference sensitivity of the predefined LTE-M profile, in dBm."""
    op.execute(
        sa.text(
            "UPDATE profiles_lpwan_profile SET reference_sensitivity_dbm = :value "
            "WHERE id = :id AND is_predefined"
        ).bindparams(sa.bindparam("id", PROFILE_LTEM_ID, type_=sa.Uuid), value=value_dbm)
    )


def upgrade() -> None:
    """Apply the datasheet sensitivity to the predefined LTE-M profile."""
    _set_sensitivity(LTEM_SENSITIVITY_DBM)


def downgrade() -> None:
    """Restore the previous seeded sensitivity."""
    _set_sensitivity(PREVIOUS_SENSITIVITY_DBM)
