import json
from dataclasses import replace

import httpx
import pytest
import respx
from conftest import (
    API,
    LLM,
    SCHEMA,
    SEARX,
    make_rig,
    no_existing_entities,
    search_results,
    serve_clay_studio,
)

from maker_map_worker.__main__ import build_worker, main
from maker_map_worker.config import ConfigError, Settings, from_env
from maker_map_worker.llm import EXTRACTED_FIELDS, LlmExtractor, response_schema

WEBSITE = {
    "input_kind": "website",
    "raw": "example.com",
    "domain": "example.com",
    "url": "https://example.com/",
}


def llm_fields(**overrides: object) -> dict[str, object]:
    fields: dict[str, object] = {name: None for name in EXTRACTED_FIELDS}
    fields.update(ships_to=[], categories=[], formats=[], size_options=[], city=None)
    fields.update(overrides)
    return fields


def chat_reply(content: str) -> dict[str, object]:
    return {"choices": [{"message": {"role": "assistant", "content": content}}]}


async def test_llm_fields_fill_the_draft(
    settings: Settings, http: httpx.AsyncClient, web: respx.MockRouter
) -> None:
    rig = make_rig(settings, http, llm_model="local-model")
    serve_clay_studio(web)
    search_results(web, [])
    no_existing_entities(web)
    reply = llm_fields(
        formats=["ready_made"],
        price_tier="mid",
        bio="Two potters in Jaipur.",
        categories=["ceramics"],
    )
    chat = web.post(f"{LLM}/chat/completions").respond(
        200, json=chat_reply(json.dumps(reply))
    )

    result = await rig.collector.quick_add(WEBSITE)

    draft = result["draft"]
    request = json.loads(chat.calls[0].request.content)
    assert request["model"] == "local-model"
    assert request["response_format"]["type"] == "json_schema"
    assert draft["formats"] == ["ready_made"]
    assert draft["price_tier"] == "mid"
    assert draft["bio"] == "Two potters in Jaipur."
    assert draft["categories"] == ["ceramics"]
    assert draft["origin_country"] == "IN"
    assert SCHEMA.errors(draft) == []


async def test_non_json_llm_output_falls_back_to_structured_data(
    settings: Settings, http: httpx.AsyncClient, web: respx.MockRouter
) -> None:
    rig = make_rig(settings, http, llm_model="local-model")
    serve_clay_studio(web)
    search_results(web, [])
    no_existing_entities(web)
    web.post(f"{LLM}/chat/completions").respond(
        200, json=chat_reply("Sure! Here is the data you asked for.")
    )

    result = await rig.collector.quick_add(WEBSITE)

    assert result["draft"]["categories"] == ["ceramics", "stoneware"]
    assert "price_tier" not in result["draft"]
    assert any(
        note.startswith(
            "LLM extraction failed, used structured data only: LLM output is not JSON"
        )
        for note in result["notes"]
    )
    assert SCHEMA.errors(result["draft"]) == []


async def test_llm_output_breaking_the_schema_falls_back(
    settings: Settings, http: httpx.AsyncClient, web: respx.MockRouter
) -> None:
    rig = make_rig(settings, http, llm_model="local-model")
    serve_clay_studio(web)
    search_results(web, [])
    no_existing_entities(web)
    reply = llm_fields(origin_country="India", shipping_scope="everywhere")
    web.post(f"{LLM}/chat/completions").respond(200, json=chat_reply(json.dumps(reply)))

    result = await rig.collector.quick_add(WEBSITE)

    assert result["draft"]["origin_country"] == "IN"
    assert result["draft"]["shipping_scope"] == "international"
    assert any(
        "LLM output does not match the schema" in note for note in result["notes"]
    )


async def test_unreachable_llm_falls_back(
    settings: Settings, http: httpx.AsyncClient, web: respx.MockRouter
) -> None:
    rig = make_rig(settings, http, llm_model="local-model")
    serve_clay_studio(web)
    search_results(web, [])
    no_existing_entities(web)
    web.post(f"{LLM}/chat/completions").mock(side_effect=httpx.ConnectError("refused"))

    result = await rig.collector.quick_add(WEBSITE)

    assert SCHEMA.errors(result["draft"]) == []
    assert any("LLM request failed: ConnectError" in note for note in result["notes"])


async def test_fenced_json_reply_is_accepted(http: httpx.AsyncClient) -> None:
    extractor = LlmExtractor(LLM, "local-model", "", SCHEMA, http)
    content = "```json\n" + json.dumps(llm_fields(name="Example Clay Studio")) + "\n```"

    fields = extractor.parse(content)

    assert fields["name"] == "Example Clay Studio"


async def test_repeated_items_and_lowercase_countries_are_tidied(
    http: httpx.AsyncClient,
) -> None:
    extractor = LlmExtractor(LLM, "local-model", "", SCHEMA, http)
    content = (
        "Here is the JSON:\n```JSON\n"
        + json.dumps(
            llm_fields(
                categories=["ceramics", "pottery", "ceramics", " "],
                origin_country="in",
                ships_to=["in", "IN", "us"],
            )
        )
        + "\n```"
    )

    fields = extractor.parse(content)

    assert fields["categories"] == ["ceramics", "pottery"]
    assert fields["origin_country"] == "IN"
    assert fields["ships_to"] == ["IN", "US"]


def test_response_schema_is_nullable_entity_subset() -> None:
    schema = response_schema(SCHEMA)

    assert schema["required"] == [*EXTRACTED_FIELDS, "city"]
    assert schema["additionalProperties"] is False
    assert schema["properties"]["origin_country"] == {
        "anyOf": [{"type": "string", "pattern": "^[A-Z]{2}$"}, {"type": "null"}]
    }
    assert schema["properties"]["shipping_scope"]["anyOf"][0] == {
        "enum": ["international", "domestic_only", "single_state"]
    }
    assert schema["properties"]["categories"] == {
        "type": "array",
        "items": {"type": "string", "minLength": 1},
    }


def _claim_quick_add(web: respx.MockRouter) -> respx.Route:
    web.post(f"{API}/jobs/claim").respond(
        200,
        json={
            "id": 42,
            "kind": "quick_add",
            "payload": WEBSITE,
            "status": "running",
            "attempts": 1,
        },
    )
    web.post(f"{API}/jobs/42/heartbeat").respond(200, json={})
    return web.post(f"{API}/jobs/42/complete").respond(
        200, json={"job": {}, "draft": {"id": 1}}
    )


def _configure_llm_env(monkeypatch: pytest.MonkeyPatch) -> Settings:
    monkeypatch.setenv("MAKER_MAP_API", API)
    monkeypatch.setenv("SEARXNG_URL", SEARX)
    monkeypatch.setenv("LLM_BASE_URL", LLM)
    monkeypatch.setenv("LLM_MODEL", "qwen2.5-7b-instruct")
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setenv("LLM_TIMEOUT", "15")
    monkeypatch.setenv("NOMINATIM_URL", "")
    monkeypatch.setenv("BROWSER_FALLBACK", "0")
    return replace(from_env(), per_host_interval=0, fetch_retries=0, retry_backoff=0)


async def test_quick_add_job_end_to_end_with_llm_model_set(
    monkeypatch: pytest.MonkeyPatch, web: respx.MockRouter
) -> None:
    cfg = _configure_llm_env(monkeypatch)
    assert cfg.llm_enabled is True
    assert cfg.llm_timeout == 15.0

    complete = _claim_quick_add(web)
    serve_clay_studio(web)
    search_results(web, [])
    no_existing_entities(web)
    reply = llm_fields(
        formats=["ready_made", "made_to_order"],
        price_tier="mid",
        bio="Small-batch stoneware studio in Jaipur.",
        categories=["ceramics"],
    )
    chat = web.post(f"{LLM}/chat/completions").respond(
        200, json=chat_reply(json.dumps(reply))
    )

    async with build_worker(cfg) as worker:
        handled = await worker.run_once()

    assert handled is True
    assert chat.call_count == 1
    sent_llm = json.loads(chat.calls[0].request.content)
    assert chat.calls[0].request.headers["Authorization"] == "Bearer test-key"
    assert sent_llm["model"] == "qwen2.5-7b-instruct"
    assert sent_llm["response_format"] == {
        "type": "json_schema",
        "json_schema": {
            "name": "entity_fields",
            "strict": True,
            "schema": response_schema(SCHEMA),
        },
    }

    completed = json.loads(complete.calls[0].request.content)
    draft = completed["result"]["draft"]
    assert draft["formats"] == ["ready_made", "made_to_order"]
    assert draft["price_tier"] == "mid"
    assert draft["bio"] == "Small-batch stoneware studio in Jaipur."
    assert draft["categories"] == ["ceramics"]
    assert draft["origin_country"] == "IN"
    assert SCHEMA.errors(draft) == []


@pytest.mark.parametrize(
    ("outcome", "expected_note"),
    [
        (httpx.Response(200, json=chat_reply("{not json")), "LLM output is not JSON"),
        (httpx.Response(500, json={"error": "boom"}), "HTTPStatusError"),
        (httpx.ReadTimeout("timed out"), "ReadTimeout"),
    ],
)
async def test_quick_add_job_falls_back_to_structured_data_on_llm_failure(
    monkeypatch: pytest.MonkeyPatch,
    web: respx.MockRouter,
    outcome: httpx.Response | Exception,
    expected_note: str,
) -> None:
    cfg = _configure_llm_env(monkeypatch)
    complete = _claim_quick_add(web)
    serve_clay_studio(web)
    search_results(web, [])
    no_existing_entities(web)
    if isinstance(outcome, Exception):
        web.post(f"{LLM}/chat/completions").mock(side_effect=outcome)
    else:
        web.post(f"{LLM}/chat/completions").respond(
            outcome.status_code, content=outcome.content
        )

    async with build_worker(cfg) as worker:
        handled = await worker.run_once()

    assert handled is True
    completed = json.loads(complete.calls[0].request.content)
    draft = completed["result"]["draft"]
    notes = completed["result"]["notes"]
    assert draft["name"] == "Example Clay Studio"
    assert draft["origin_country"] == "IN"
    assert draft["categories"] == ["ceramics", "stoneware"]
    assert "price_tier" not in draft
    assert SCHEMA.errors(draft) == []
    assert any(
        note.startswith("LLM extraction failed, used structured data only:")
        and expected_note in note
        for note in notes
    )


@pytest.mark.parametrize("raw_timeout", ["abc", "0", "-5", "nan"])
async def test_invalid_llm_timeout_gives_clear_startup_error(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    raw_timeout: str,
) -> None:
    monkeypatch.setenv("LLM_TIMEOUT", raw_timeout)

    with pytest.raises(ConfigError, match="LLM_TIMEOUT"):
        from_env()

    with caplog.at_level("ERROR"):
        code = await main(once=True)

    assert code == 2
    assert any("LLM_TIMEOUT" in rec.message for rec in caplog.records)
