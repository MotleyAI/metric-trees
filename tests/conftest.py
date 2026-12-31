import os
import shutil
import tempfile
from pathlib import Path

import pytest
from stores import SAAS_DB_VARIABLE, Place, fixture_place, saas_database


def pytest_configure(config: pytest.Config) -> None:
    """The fixture's CSVs in a DuckDB file named by the checked-in store's datasource variable, set before collection
    so module-level fixture ledgers can read the store."""
    folder = Path(tempfile.mkdtemp(prefix="metric-trees-saas-"))
    os.environ[SAAS_DB_VARIABLE] = str(saas_database(folder / "saas.duckdb"))
    config.add_cleanup(lambda: shutil.rmtree(folder, ignore_errors=True))


@pytest.fixture(scope="session")
def saas_db() -> Path:
    """The fixture's DuckDB file."""
    return Path(os.environ[SAAS_DB_VARIABLE])


@pytest.fixture
def place(tmp_path: Path, saas_db: Path) -> Place:
    """A store with `raw_lines` over a private copy of the fixture database."""
    return fixture_place(tmp_path, database=saas_db)
