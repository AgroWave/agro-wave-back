"""Data migration of the predefined LTE-M profile sensitivity (INC-08, RF-02)."""

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

pytestmark = pytest.mark.integration

PROJECT_ROOT = Path(__file__).resolve().parents[2]
PROFILE_NBIOT_ID = UUID("00000000-0000-0000-0000-000000000004")
PROFILE_LTEM_ID = UUID("00000000-0000-0000-0000-000000000005")
REVISION_BEFORE = "0008_add_simulation_coverage"
REVISION_LTEM = "0009_profiles_ltem_sensitivity"


@pytest.fixture
def empty_test_database(test_database_url: str) -> Iterator[str]:
    """Reset the public schema of the test database so it starts empty."""
    engine = create_engine(test_database_url)
    with engine.begin() as connection:
        connection.execute(text("DROP SCHEMA public CASCADE"))
        connection.execute(text("CREATE SCHEMA public"))
    engine.dispose()
    yield test_database_url


def _alembic_config(database_url: str) -> Config:
    """Build an Alembic config for the project pointed at the given database."""
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(PROJECT_ROOT / "migrations"))
    config.set_main_option("sqlalchemy.url", database_url)
    return config


def _profile_sensitivity_dbm(database_url: str, profile_id: UUID) -> float:
    """Return the reference sensitivity of a profile, in dBm."""
    engine = create_engine(database_url)
    with engine.connect() as connection:
        value = connection.execute(
            text("SELECT reference_sensitivity_dbm FROM profiles_lpwan_profile WHERE id = :id"),
            {"id": profile_id},
        ).scalar_one()
    engine.dispose()
    return float(value)


def test_ac08_01_ltem_predefined_sensitivity_is_108_3(empty_test_database: str) -> None:
    command.upgrade(_alembic_config(empty_test_database), "head")

    assert _profile_sensitivity_dbm(empty_test_database, PROFILE_LTEM_ID) == -108.3, (
        "LTE-M must use the SIM7070G-HP typical B28 sensitivity"
    )
    assert _profile_sensitivity_dbm(empty_test_database, PROFILE_NBIOT_ID) == -130.0, (
        "NB-IoT sensitivity must not change"
    )


def test_ac08_02_existing_scenarios_keep_their_sensitivity(empty_test_database: str) -> None:
    config = _alembic_config(empty_test_database)
    command.upgrade(config, REVISION_BEFORE)
    now = datetime.now(UTC)
    user_id, scenario_id, access_node_id = uuid4(), uuid4(), uuid4()
    engine = create_engine(empty_test_database)
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO identity_user (id, email, name, password_hash, role, "
                "email_confirmed, created_at) VALUES (:id, 'u@example.com', 'U', 'x', 'USER', "
                "true, :now)"
            ),
            {"id": user_id, "now": now},
        )
        connection.execute(
            text(
                "INSERT INTO scenarios_scenario (id, owner_id, name, comparison_group_id, "
                "profile_id, south, west, north, east, created_at, updated_at) VALUES "
                "(:id, :owner, 'LTE-M scenario', :group, :profile, 4.0, -74.0, 4.1, -73.9, "
                ":now, :now)"
            ),
            {
                "id": scenario_id,
                "owner": user_id,
                "group": uuid4(),
                "profile": PROFILE_LTEM_ID,
                "now": now,
            },
        )
        connection.execute(
            text(
                "INSERT INTO scenarios_access_node (id, scenario_id, name, lat, lng, "
                "height_agl_m, antenna_gain_dbi, sensitivity_dbm, sensitivity_origin) VALUES "
                "(:id, :scenario, 'GW', 4.05, -73.95, 15.0, 3.0, -130.0, 'REFERENCE_TO_VERIFY')"
            ),
            {"id": access_node_id, "scenario": scenario_id},
        )

    command.upgrade(config, "head")

    with engine.connect() as connection:
        sensitivity = connection.execute(
            text("SELECT sensitivity_dbm FROM scenarios_access_node WHERE id = :id"),
            {"id": access_node_id},
        ).scalar_one()
    engine.dispose()
    assert sensitivity == -130.0, "existing access nodes must keep their sensitivity"


def test_ac08_03_downgrade_restores_previous_value(empty_test_database: str) -> None:
    config = _alembic_config(empty_test_database)
    command.upgrade(config, REVISION_LTEM)

    command.downgrade(config, REVISION_BEFORE)

    assert _profile_sensitivity_dbm(empty_test_database, PROFILE_LTEM_ID) == -130.0, (
        "downgrade must restore the previous LTE-M sensitivity"
    )
