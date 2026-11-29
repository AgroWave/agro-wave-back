"""Cascade the deletion of a user to its one-time and revoked tokens.

Revision 0001 created both foreign keys without an ON DELETE action, while the other
modules cascade from the owner. The models now declare CASCADE and this revision aligns
the schema.

Revision ID: 0010_identity_token_fk_cascade
Revises: 0009_profiles_ltem_sensitivity
Create Date: 2026-11-29
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0010_identity_token_fk_cascade"
down_revision: str | None = "0009_profiles_ltem_sensitivity"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TOKEN_TABLES = ("identity_one_time_token", "identity_revoked_token")


def _recreate_user_fk(ondelete: str | None) -> None:
    """Recreate the user_id foreign key of each token table with the given ON DELETE action."""
    for table in TOKEN_TABLES:
        name = f"{table}_user_id_fkey"
        op.drop_constraint(name, table, type_="foreignkey")
        op.create_foreign_key(name, table, "identity_user", ["user_id"], ["id"], ondelete=ondelete)


def upgrade() -> None:
    """Add ON DELETE CASCADE to the token foreign keys."""
    _recreate_user_fk("CASCADE")


def downgrade() -> None:
    """Restore the foreign keys without an ON DELETE action."""
    _recreate_user_fk(None)
