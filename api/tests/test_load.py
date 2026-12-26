import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from conftest import EXAMPLE_FILES, load_example
from maker_map_api.load import main
from maker_map_api.main import create_app


def test_loads_all_examples_and_reloading_is_idempotent(
    db_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    args = [*map(str, EXAMPLE_FILES), "--db", str(db_path)]

    first_exit = main(args)
    first_summary = capsys.readouterr().out.splitlines()[-1]
    second_exit = main(args)
    second_summary = capsys.readouterr().out.splitlines()[-1]

    assert (first_exit, first_summary) == (0, "3 loaded, 0 failed")
    assert (second_exit, second_summary) == (0, "3 loaded, 0 failed")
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


def test_handle_claimed_by_an_earlier_file_fails_the_later_one(
    db_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    copycat = tmp_path / "copycat.json"
    copycat.write_text(json.dumps(load_example("maker") | {"id": "copycat"}))
    maker_file = next(f for f in EXAMPLE_FILES if f.name == "maker.json")

    exit_code = main([str(maker_file), str(copycat), "--db", str(db_path)])

    assert exit_code == 1
    captured = capsys.readouterr()
    assert captured.out.splitlines()[-1] == "1 loaded, 1 failed"
    assert "copycat.json:" in captured.err
    with TestClient(create_app(db_path)) as client:
        assert [e["id"] for e in client.get("/entities").json()] == [
            "example-oak-workshop"
        ]
