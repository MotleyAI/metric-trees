from collections.abc import Iterator
from pathlib import Path

import pytest
from stores import SAAS_DB_VARIABLE, saas_database


@pytest.fixture(scope="session")
def saas_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The fixture's CSVs in a DuckDB file."""
    return saas_database(tmp_path_factory.mktemp("saas") / "saas.duckdb")


@pytest.fixture
def fixture_store_env(saas_db: Path) -> Iterator[Path]:
    """The checked-in store's datasource variable pointed at `saas_db`."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv(SAAS_DB_VARIABLE, str(saas_db))
        yield saas_db
