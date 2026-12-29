"""BYO OpenAI-compatible field extractor (LM Studio, hosted APIs) with a JSON-schema response format."""

import copy
import json
import logging
import re

import httpx
from jsonschema import Draft202012Validator

from .api_client import JsonObject
from .schema import EntitySchema

log = logging.getLogger(__name__)

# Fields the model may fill. Ids, handles, website, sources, coordinates and
# link_confidence come from the pipeline's own evidence, never from the model.
EXTRACTED_FIELDS = (
    "name",
    "entity_type",
    "origin_country",
    "origin_region",
    "shipping_scope",
    "ships_to",
    "categories",
    "offering_summary",
    "formats",
    "size_options",
    "price_tier",
    "bio",
)
SYSTEM_PROMPT = (
    "You extract facts about a small handmade maker or an online store from its own web pages. "
    "Use only what the text supports. Leave a field null, or an empty list, when the text does "
    "not state it; never guess. origin_country and ships_to are ISO 3166-1 alpha-2 codes. "
    "shipping_scope is international when the seller ships abroad, domestic_only when it ships "
    "only inside its own country, single_state when it ships only inside one state or region "
    "(then origin_region names it). entity_type is website_platform for a store selling many "
    "makers' or brands' goods, otherwise maker. categories are short lowercase product "
    "categories such as perfume or woodcraft. city is the seller's city, if stated."
)
MAX_PROMPT_CHARS = 12000


class LlmError(Exception):
    pass


_FENCED_JSON = re.compile(r"```[a-zA-Z]*\s*(.*?)```", re.DOTALL)
_COUNTRY_FIELDS = ("origin_country",)
_COUNTRY_LIST_FIELDS = ("ships_to",)


def _tidy(fields: JsonObject) -> JsonObject:
    """Fix what models commonly get almost right, before schema validation.

    The response schema drops uniqueItems for strict mode, so models repeat list items;
    they also write country codes in lower case. The entity schema rejects both.
    """
    tidy: JsonObject = {}
    for key, value in fields.items():
        if isinstance(value, list):
            items = [
                item.strip().upper() if key in _COUNTRY_LIST_FIELDS else item.strip()
                for item in value
                if isinstance(item, str) and item.strip()
            ]
            tidy[key] = list(dict.fromkeys(items))
        elif key in _COUNTRY_FIELDS and isinstance(value, str):
            tidy[key] = value.strip().upper()
        else:
            tidy[key] = value
    return tidy


def response_schema(entity: EntitySchema) -> JsonObject:
    """Entity-schema fields made nullable, all required, so strict structured output accepts it."""
    properties: JsonObject = {}
    for name in EXTRACTED_FIELDS:
        prop = _drop_size_limits(
            _inline_refs(copy.deepcopy(entity.property(name)), entity)
        )
        if prop.get("type") == "array":
            prop.pop("minItems", None)
            prop.pop("uniqueItems", None)
            properties[name] = prop
        else:
            properties[name] = {"anyOf": [prop, {"type": "null"}]}
    location = entity.property("location")
    location_props = location["properties"]
    assert isinstance(location_props, dict)
    city = location_props["city"]
    assert isinstance(city, dict)
    properties["city"] = {
        "anyOf": [_drop_size_limits(copy.deepcopy(city)), {"type": "null"}]
    }
    return {
        "type": "object",
        "additionalProperties": False,
        "required": list(properties),
        "properties": properties,
    }


def _drop_size_limits(prop: JsonObject) -> JsonObject:
    # Strict structured output rejects some length keywords; the entity schema still checks
    # them when the draft is validated, so an over-long answer is refused there.
    prop.pop("maxLength", None)
    prop.pop("maxItems", None)
    items = prop.get("items")
    if isinstance(items, dict):
        prop["items"] = _drop_size_limits(items)
    return prop


def _inline_refs(prop: JsonObject, entity: EntitySchema) -> JsonObject:
    ref = prop.get("$ref")
    if isinstance(ref, str):
        resolved = copy.deepcopy(entity.definition(ref.rsplit("/", 1)[-1]))
        resolved.pop("description", None)
        return resolved
    items = prop.get("items")
    if isinstance(items, dict):
        prop["items"] = _inline_refs(items, entity)
    prop.pop("description", None)
    return prop


class LlmExtractor:
    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str,
        entity: EntitySchema,
        client: httpx.AsyncClient,
        timeout: float = 120.0,
    ) -> None:
        self._url = f"{base_url.rstrip('/')}/chat/completions"
        self._model = model
        self._api_key = api_key
        self._schema = response_schema(entity)
        self._validator = Draft202012Validator(self._schema)
        self._http = client
        self._timeout = timeout

    async def extract(
        self, pages_text: str, hints: str, note: str | None = None
    ) -> JsonObject:
        """Return the extracted fields; raises LlmError on transport, format or schema problems."""
        user = f"Known facts from structured data:\n{hints}\n\nPage text:\n{pages_text}"
        if note:
            user = f"A reviewer flagged this record with the note: {note}\n\n{user}"
        body = {
            "model": self._model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user[:MAX_PROMPT_CHARS]},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "entity_fields",
                    "strict": True,
                    "schema": self._schema,
                },
            },
        }
        headers = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}
        try:
            response = await self._http.post(
                self._url, json=body, headers=headers, timeout=self._timeout
            )
            response.raise_for_status()
            content = response.json()["choices"][0]["message"]["content"]
        except httpx.HTTPError as exc:
            raise LlmError(f"LLM request failed: {type(exc).__name__}: {exc}") from exc
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LlmError(f"unexpected LLM response shape: {exc}") from exc
        return self.parse(content)

    def parse(self, content: object) -> JsonObject:
        if not isinstance(content, str):
            raise LlmError("LLM message content is not text")
        text = content.strip()
        # Some local models wrap JSON in a Markdown fence, or add a line before it, even
        # with a response format.
        fenced = _FENCED_JSON.search(text)
        if fenced:
            text = fenced.group(1).strip()
        try:
            fields = json.loads(text)
        except json.JSONDecodeError as exc:
            raise LlmError(f"LLM output is not JSON: {exc}") from exc
        if isinstance(fields, dict):
            fields = _tidy(fields)
        errors = [e.message for e in self._validator.iter_errors(fields)]
        if errors or not isinstance(fields, dict):
            raise LlmError(
                f"LLM output does not match the schema: {'; '.join(errors[:3])}"
            )
        return fields
