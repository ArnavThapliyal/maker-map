import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from conftest import EXAMPLE_FILES, load_example
from maker_map_api.load import main
from maker_map_api.main import create_app


def test_loads_all_examples(db_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    exit_code = main([*map(str, EXAMPLE_FILES), "--db", str(db_path)])

    assert exit_code == 0
    assert capsys.readouterr().out.splitlines()[-1] == "3 loaded, 0 failed"
    with TestClient(create_app(db_path)) as client:
        assert len(client.get("/entities").json()) == 3


def test_reloading_is_idempotent(db_path: Path) -> None:
    args = [*map(str, EXAMPLE_FILES), "--db", str(db_path)]

    assert main(args) == 0
    assert main(args) == 0

    with TestClient(create_app(db_path)) as client:
        assert len(client.get("/entities").json()) == 3
        assert len(client.get("/flags").json()) == 1


def test_bad_files_fail_without_stopping_good_ones(
    db_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    invalid = tmp_path / "invalid.json"
    invalid.write_text(
        json.dumps(load_example("maker") | {"shipping_scope": "worldwide"})
    )
    broken = tmp_path / "broken.json"
    broken.write_text("{not json")
    missing = tmp_path / "missing.json"

    exit_code = main(
        [
            str(invalid),
            str(broken),
            str(missing),
            str(EXAMPLE_FILES[0]),
            "--db",
            str(db_path),
        ]
    )

    assert exit_code == 1
    captured = capsys.readouterr()
    assert captured.out.splitlines()[-1] == "1 loaded, 3 failed"
    assert "invalid.json: $.shipping_scope:" in captured.err
    assert "broken.json:" in captured.err
    assert "missing.json:" in captured.err
