"""Run one job: resolve, extract, dedupe, score, geocode, then assemble a schema-valid draft."""

import logging

from .api_client import ApiClient, Evidence, Job, JobResult, JsonObject
from .dedupe import entity_handles, find_existing
from .draft import (
    heuristic_fields,
    hints,
    merge_llm,
    missing_required,
    pages_text,
    slug,
)
from .extract import PageData
from .fetch import host_of
from .geocode import Geocoder
from .llm import LlmError, LlmExtractor
from .resolve import BadInput, Handle, Resolution, Resolver, profile_url, same_handle
from .schema import EntitySchema
from .score import link_confidence

log = logging.getLogger(__name__)

# Fields copied from extraction into the record; everything else is set by the pipeline.
RECORD_FIELDS = (
    "entity_type",
    "name",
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
SCOPE_FIELDS = ("shipping_scope", "ships_to")


class Collector:
    def __init__(
        self,
        api: ApiClient,
        resolver: Resolver,
        schema: EntitySchema,
        geocoder: Geocoder,
        llm: LlmExtractor | None = None,
    ) -> None:
        self._api = api
        self._resolver = resolver
        self._schema = schema
        self._geocoder = geocoder
        self._llm = llm

    async def run(self, job: Job) -> JobResult:
        if job.kind == "quick_add":
            return await self.quick_add(job.payload)
        if job.kind == "reverify":
            return await self.reverify(job.payload)
        raise BadInput(f"unsupported job kind {job.kind!r}")

    async def quick_add(self, payload: JsonObject) -> JobResult:
        resolution = await self._resolver.quick_add(payload)
        result = _result(resolution)
        notes = result["notes"]
        if not resolution.pages:
            notes.append("no website found for this input; no draft submitted")
            return result
        handles = _handles_for_draft(resolution, [])
        candidates = await self._field_candidates(resolution.pages, notes)
        name = next((c.get("name") for c in candidates if c.get("name")), None)
        existing_id = await find_existing(
            self._api,
            handles,
            resolution.website,
            name if isinstance(name, str) else None,
        )
        if existing_id:
            notes.append(
                f"matches existing entity {existing_id!r}; the draft reuses its id"
            )
        records: list[JsonObject] = []
        for fields in candidates:
            missing = missing_required(fields)
            if missing:
                notes.append(f"could not determine {', '.join(missing)} from the pages")
                continue
            records.append(await self._record(fields, resolution, handles, existing_id))
        draft = self._first_valid(records, notes)
        if draft is not None:
            result["draft"] = draft
        else:
            notes.append("no draft submitted")
        return result

    async def reverify(self, payload: JsonObject) -> JobResult:
        entity_id = payload.get("entity_id")
        flag_type = payload.get("flag_type")
        if not isinstance(entity_id, str) or not entity_id:
            raise BadInput("reverify payload is missing entity_id")
        current = await self._api.get_entity(entity_id)
        if current is None:
            raise BadInput(f"entity {entity_id!r} no longer exists")
        base = {key: value for key, value in current.items() if key != "flags"}
        note = _flag_note(current, payload.get("flag_id"))
        website_value = base.get("website")
        website = website_value if isinstance(website_value, str) else None
        handles = entity_handles(base)
        primary = handles[0] if handles else None

        if flag_type == "dead_url":
            return await self._reverify_dead_url(base, website, primary)
        if flag_type in ("wrong_link", "wrong_scope", "other"):
            resolution = await self._resolve_existing(website, primary)
            if flag_type == "wrong_link":
                return await self._reverify_links(base, handles, resolution)
            if flag_type == "wrong_scope":
                return await self._reverify_fields(base, resolution, SCOPE_FIELDS, None)
            return await self._reverify_fields(base, resolution, RECORD_FIELDS, note)
        raise BadInput(f"unknown flag_type {flag_type!r}")

    async def _resolve_existing(
        self, website: str | None, primary: Handle | None
    ) -> Resolution:
        if website:
            return await self._resolver.from_website(website, "website", handle=primary)
        if primary:
            return await self._resolver.from_handle(primary, "handle")
        return Resolution(
            resolved_kind="unresolved", notes=["record has no website or handle"]
        )

    async def _reverify_dead_url(
        self, base: JsonObject, website: str | None, primary: Handle | None
    ) -> JobResult:
        result: JobResult = {"evidence": [], "notes": []}
        notes = result["notes"]
        if website:
            alive, status = await self._resolver.site_alive(website)
            if alive:
                notes.append(f"{website} loads ({status}); nothing to change")
                return result
            notes.append(f"{website} is still dead ({status})")
        if primary is None:
            notes.append("no handle to search for a new website with")
            return result
        resolution = await self._resolver.from_handle(primary, "handle")
        result["evidence"] = resolution.evidence
        notes.extend(resolution.notes)
        new_site = resolution.website
        if new_site is None or (website and host_of(new_site) == host_of(website)):
            notes.append("no new website found")
            return result
        record = dict(base)
        record["website"] = new_site
        record["link_confidence"] = _confidence(resolution, primary)
        record["sources"] = _merge_sources(base, resolution.evidence)
        self._attach_if_changed(result, base, [record])
        return result

    async def _reverify_links(
        self, base: JsonObject, handles: list[Handle], resolution: Resolution
    ) -> JobResult:
        result = _result(resolution, include_kind=False)
        notes = result["notes"]
        if not resolution.pages and not resolution.bio_confirmed:
            notes.append("could not re-resolve links; record left unchanged")
            return result
        kept = [
            h
            for h in handles
            if resolution.links_handle(h) or resolution.bio_links_site(h)
        ]
        dropped = [h for h in handles if h not in kept]
        if dropped:
            notes.append(
                "dropped unconfirmed handles: "
                + ", ".join(f"{p}:{u}" for p, u in dropped)
            )
        record = dict(base)
        new_handles = _handles_for_draft(resolution, kept, keep_input=False)
        record["handles"] = [_handle_entry(h) for h in new_handles]
        primary = new_handles[0] if new_handles else None
        if primary is not None:
            record["link_confidence"] = _confidence(resolution, primary)
        else:
            record.pop("link_confidence", None)
        record["sources"] = _merge_sources(base, resolution.evidence)
        self._attach_if_changed(result, base, [record])
        return result

    async def _reverify_fields(
        self,
        base: JsonObject,
        resolution: Resolution,
        keys: tuple[str, ...],
        note: str | None,
    ) -> JobResult:
        result = _result(resolution, include_kind=False)
        notes = result["notes"]
        if not resolution.pages:
            notes.append("the website could not be fetched; record left unchanged")
            return result
        records: list[JsonObject] = []
        for fields in await self._field_candidates(resolution.pages, notes, note):
            record = dict(base)
            for key in keys:
                if fields.get(key):
                    record[key] = fields[key]
            # A re-checked scope makes the old ships_to list stale when no new list was found.
            if (
                "ships_to" in keys
                and fields.get("shipping_scope")
                and not fields.get("ships_to")
            ):
                record.pop("ships_to", None)
            # The schema requires a region for single_state, even when only scope was re-checked.
            region = fields.get("origin_region")
            if (
                record.get("shipping_scope") == "single_state"
                and region
                and not record.get("origin_region")
            ):
                record["origin_region"] = region
            if keys == RECORD_FIELDS:
                handles = entity_handles(base)
                new_handles = _handles_for_draft(resolution, handles, keep_input=False)
                record["handles"] = [_handle_entry(h) for h in new_handles]
                primary = new_handles[0] if new_handles else None
                if primary is not None:
                    record["link_confidence"] = _confidence(resolution, primary)
                await self._set_location(record, fields)
            record["sources"] = _merge_sources(base, resolution.evidence)
            records.append(record)
        self._attach_if_changed(result, base, records)
        return result

    async def _field_candidates(
        self, pages: list[PageData], notes: list[str], note: str | None = None
    ) -> list[JsonObject]:
        """LLM-merged fields first (when configured), then structured-data-only fields."""
        heuristic = heuristic_fields(pages)
        if self._llm is None:
            return [heuristic]
        try:
            extracted = await self._llm.extract(
                pages_text(pages), hints(heuristic), note
            )
        except LlmError as exc:
            notes.append(f"LLM extraction failed, used structured data only: {exc}")
            return [heuristic]
        return [merge_llm(heuristic, extracted), heuristic]

    async def _record(
        self,
        fields: JsonObject,
        resolution: Resolution,
        handles: list[Handle],
        existing_id: str | None,
    ) -> JsonObject:
        name = str(fields["name"])
        website = resolution.website
        record: JsonObject = {
            "id": existing_id
            or slug(name)
            or slug(host_of(website or ""))
            or "unnamed",
        }
        for key in RECORD_FIELDS:
            value = fields.get(key)
            if value not in (None, "", []):
                record[key] = value
        if handles:
            record["handles"] = [_handle_entry(h) for h in handles]
        if website:
            record["website"] = website
        primary = handles[0] if handles else None
        if primary is not None:
            record["link_confidence"] = _confidence(resolution, primary)
        await self._set_location(record, fields)
        record["sources"] = [_source(item) for item in resolution.evidence]
        return record

    async def _set_location(self, record: JsonObject, fields: JsonObject) -> None:
        city = fields.get("city")
        country = record.get("origin_country")
        if not isinstance(city, str) or not city.strip():
            return
        location: JsonObject = {"city": city.strip()}
        if isinstance(country, str):
            coords = await self._geocoder.city(city, country)
            if coords is not None:
                location["lat"], location["lng"] = coords
        record["location"] = location

    def _first_valid(
        self, records: list[JsonObject], notes: list[str]
    ) -> JsonObject | None:
        for index, record in enumerate(records):
            errors = self._schema.errors(record)
            if not errors:
                return record
            label = "LLM draft" if index == 0 and len(records) > 1 else "draft"
            notes.append(f"{label} failed schema validation: {'; '.join(errors[:3])}")
        return None

    def _attach_if_changed(
        self, result: JobResult, base: JsonObject, records: list[JsonObject]
    ) -> None:
        draft = self._first_valid(records, result["notes"])
        if draft is None:
            result["notes"].append("record left unchanged")
            return
        if _comparable(draft) == _comparable(base):
            result["notes"].append("re-check found nothing new; record left unchanged")
            return
        result["draft"] = draft


def _result(resolution: Resolution, include_kind: bool = True) -> JobResult:
    result: JobResult = {
        "evidence": resolution.evidence,
        "notes": list(resolution.notes),
    }
    if include_kind:
        result["resolved_kind"] = resolution.resolved_kind
    return result


def _source(item: Evidence) -> JsonObject:
    return {
        "url": item["url"],
        "retrieved_at": item["retrieved_at"],
        "method": item["method"],
    }


def _merge_sources(base: JsonObject, evidence: list[Evidence]) -> list[object]:
    existing = base.get("sources")
    sources: list[object] = list(existing) if isinstance(existing, list) else []
    known = {s.get("url") for s in sources if isinstance(s, dict)}
    sources.extend(_source(item) for item in evidence if item["url"] not in known)
    return sources


def _handle_entry(handle: Handle) -> JsonObject:
    entry: JsonObject = {"platform": handle[0], "username": handle[1]}
    url = profile_url(handle)
    if url:
        entry["url"] = url
    return entry


def _handles_for_draft(
    resolution: Resolution, kept: list[Handle], keep_input: bool = True
) -> list[Handle]:
    """The pasted handle (even if unconfirmed, at low confidence), kept handles, then site links."""
    ordered: list[Handle] = []
    if keep_input and resolution.handle is not None:
        ordered.append(resolution.handle)
    ordered.extend(kept)
    ordered.extend(
        sorted(resolution.site_profiles, key=lambda h: (h[0] != "instagram", h))
    )
    unique: list[Handle] = []
    for handle in ordered:
        if not any(same_handle(handle, seen) for seen in unique):
            unique.append(handle)
    return unique


def _confidence(resolution: Resolution, handle: Handle) -> float:
    return link_confidence(
        resolution.links_handle(handle), resolution.bio_links_site(handle)
    )


def _flag_note(entity: JsonObject, flag_id: object) -> str | None:
    flags = entity.get("flags")
    for flag in flags if isinstance(flags, list) else []:
        if isinstance(flag, dict) and flag.get("id") == flag_id:
            note = flag.get("note")
            return note if isinstance(note, str) and note else None
    return None


def _comparable(record: JsonObject) -> JsonObject:
    return {
        k: v
        for k, v in record.items()
        if k not in ("sources", "flags") and v not in ([], None)
    }
