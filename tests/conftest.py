from collections.abc import Iterator
from pathlib import Path

import pytest
from stores import SAAS_DB_VARIABLE, Place, fixture_place, saas_database


@pytest.fixture(scope="session")
def saas_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The fixture's CSVs in a DuckDB file."""
    return saas_database(tmp_path_factory.mktemp("saas") / "saas.duckdb")


@pytest.fixture(scope="session", autouse=True)
def saas_db_env(saas_db: Path) -> Iterator[Path]:
    """The checked-in store's datasource variable, set for every test: its queries read it, and so does every read of
    its datasets until DEV-2852 resolves it only to connect."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv(SAAS_DB_VARIABLE, str(saas_db))
        yield saas_db


@pytest.fixture
def place(tmp_path: Path, saas_db: Path) -> Place:
    """A store with `raw_lines` over a private copy of the fixture database."""
    return fixture_place(tmp_path, database=saas_db)
