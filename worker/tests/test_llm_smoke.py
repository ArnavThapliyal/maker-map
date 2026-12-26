import importlib.util
import json
from pathlib import Path
from types import ModuleType

import httpx
import pytest
import respx
from test_llm import chat_reply, llm_fields

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "llm_smoke.py"


def _load_smoke_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("llm_smoke", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_llm_smoke_prints_parsed_fields_on_success(
    web: respx.MockRouter, capsys: pytest.CaptureFixture[str]
) -> None:
    smoke = _load_smoke_module()
    expected = llm_fields(
        name="Example Clay Studio",
        entity_type="maker",
        origin_country="IN",
        shipping_scope="international",
        categories=["ceramics", "stoneware"],
    )
    chat = web.post("http://localhost:1234/v1/chat/completions").respond(
        200, json=chat_reply(json.dumps(expected))
    )

    exit_code = smoke.main(
        ["--base-url", "http://localhost:1234/v1", "--model", "local-model"]
    )

    assert exit_code == 0
    assert chat.call_count == 1
    out = capsys.readouterr().out
    assert json.loads(out) == expected


def test_llm_smoke_exits_nonzero_on_failure(
    web: respx.MockRouter, capsys: pytest.CaptureFixture[str]
) -> None:
    smoke = _load_smoke_module()
    web.post("http://localhost:1234/v1/chat/completions").mock(
        side_effect=httpx.ConnectError("refused")
    )

    exit_code = smoke.main(
        ["--base-url", "http://localhost:1234/v1", "--model", "local-model"]
    )

    assert exit_code == 1
    assert "LLM request failed: ConnectError" in capsys.readouterr().err
