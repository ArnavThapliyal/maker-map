"""Run one job: resolve, extract, dedupe, score, geocode, then assemble a schema-valid draft."""

import asyncio
import logging

from .api_client import ApiClient, Evidence, Job, JobResult, JsonObject
from .dedupe import entity_handles, find_existing
from .draft import (
    heuristic_fields,
    hints,
    is_blank,
    merge_llm,
    missing_required,
    pages_text,
    slug,
)
from .extract import PageData
from .fetch import entry_url, host_of
from .geocode import Geocoder
from .ig_import import parse_ig_export, queue_handles
from .llm import EXTRACTED_FIELDS, LlmError, LlmExtractor
from .resolve import BadInput, Handle, Resolution, Resolver, profile_url, same_handle
from .schema import EntitySchema
from .score import link_confidence

log = logging.getLogger(__name__)

SCOPE_FIELDS = ("shipping_scope", "ships_to")
# What a field re-check refreshes per flag type: the extracted fields to copy, and
# whether handles, link confidence and location are re-derived too.
FIELD_RECHECKS: dict[str, tuple[tuple[str, ...], bool]] = {
    "wrong_scope": (SCOPE_FIELDS, False),
    "other": (EXTRACTED_FIELDS, True),
}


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
        if job.kind == "ig_export_import":
            return await self.ig_export_import(job.payload)
        raise BadInput(f"unsupported job kind {job.kind!r}")

    async def ig_export_import(self, payload: JsonObject) -> JobResult:
        content = payload.get("content")
        filename = payload.get("filename")
        if not isinstance(content, str):
            raise BadInput("ig_export_import payload is missing 'content'")
        filename_str = filename if isinstance(filename, str) else ""
        parsed = await asyncio.to_thread(parse_ig_export, content, filename_str)
        return await queue_handles(self._api, parsed)

    async def quick_add(self, payload: JsonObject) -> JobResult:
        resolution = await self._resolver.quick_add(payload)
        result = _result(resolution)
        result["resolved_kind"] = resolution.resolved_kind
        notes = result["notes"]
        if not resolution.pages:
            notes.append("no website found for this input; no draft submitted")
            return result
        pasted = [resolution.handle] if resolution.handle is not None else []
        handles = _handles_for_draft(resolution, pasted)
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
        # Candidates are built one at a time so a fallback is only geocoded when used.
        for index, fields in enumerate(candidates):
            missing = missing_required(fields)
            if missing:
                notes.append(f"could not determine {', '.join(missing)} from the pages")
                continue
            record = await self._record(fields, resolution, handles, existing_id)
            if self._passes_schema(record, notes, _label(index, candidates)):
                result["draft"] = record
                return result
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
        if flag_type == "wrong_link":
            resolution = await self._resolve_existing(website, primary, True)
            # Any of the handles may be the wrong one, so each gets its own bio check.
            for handle in handles[1:]:
                await self._resolver.confirm_bio_links(resolution, handle)
            return await self._reverify_links(base, handles, resolution)
        if isinstance(flag_type, str) and flag_type in FIELD_RECHECKS:
            keys, refresh_links = FIELD_RECHECKS[flag_type]
            resolution = await self._resolve_existing(website, primary, refresh_links)
            return await self._reverify_fields(
                base, resolution, keys, refresh_links, note
            )
        raise BadInput(f"unknown flag_type {flag_type!r}")

    async def _resolve_existing(
        self, website: str | None, primary: Handle | None, confirm_links: bool
    ) -> Resolution:
        if website:
            return await self._resolver.from_website(
                website, "website", handle=primary, confirm_links=confirm_links
            )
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
        # The same URL again is no fix, but a working page on the same host is.
        if new_site is None or (
            website and entry_url(new_site).rstrip("/") == entry_url(website).rstrip("/")
        ):
            notes.append("no new website found")
            return result
        record = dict(base)
        record["website"] = new_site
        record["link_confidence"] = _confidence(resolution, primary)
        record["sources"] = _merge_sources(base, resolution.evidence)
        self._attach_if_changed(result, base, record)
        return result

    async def _reverify_links(
        self, base: JsonObject, handles: list[Handle], resolution: Resolution
    ) -> JobResult:
        result = _result(resolution)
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
        _apply_handles(record, resolution, _handles_for_draft(resolution, kept))
        record["sources"] = _merge_sources(base, resolution.evidence)
        self._attach_if_changed(result, base, record)
        return result

    async def _reverify_fields(
        self,
        base: JsonObject,
        resolution: Resolution,
        keys: tuple[str, ...],
        refresh_links: bool,
        note: str | None,
    ) -> JobResult:
        result = _result(resolution)
        notes = result["notes"]
        if not resolution.pages:
            notes.append("the website could not be fetched; record left unchanged")
            return result
        draft: JsonObject | None = None
        candidates = await self._field_candidates(resolution.pages, notes, note)
        for index, fields in enumerate(candidates):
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
            if refresh_links:
                handles = _handles_for_draft(resolution, entity_handles(base))
                _apply_handles(record, resolution, handles)
                await self._set_location(record, fields)
            record["sources"] = _merge_sources(base, resolution.evidence)
            if self._passes_schema(record, notes, _label(index, candidates)):
                draft = record
                break
        self._attach_if_changed(result, base, draft)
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
        for key in EXTRACTED_FIELDS:
            value = fields.get(key)
            if not is_blank(value):
                record[key] = value
        _apply_handles(record, resolution, handles)
        if website:
            record["website"] = website
        await self._set_location(record, fields)
        record["sources"] = [{**item} for item in resolution.evidence]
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

    def _passes_schema(
        self, record: JsonObject, notes: list[str], label: str = "draft"
    ) -> bool:
        errors = self._schema.errors(record)
        if errors:
            notes.append(f"{label} failed schema validation: {'; '.join(errors[:3])}")
        return not errors

    def _attach_if_changed(
        self, result: JobResult, base: JsonObject, draft: JsonObject | None
    ) -> None:
        if draft is not None and not self._passes_schema(draft, result["notes"]):
            draft = None
        if draft is None:
            result["notes"].append("record left unchanged")
            return
        if _comparable(draft) == _comparable(base):
            result["notes"].append("re-check found nothing new; record left unchanged")
            return
        result["draft"] = draft


def _result(resolution: Resolution) -> JobResult:
    return {"evidence": resolution.evidence, "notes": list(resolution.notes)}


def _label(index: int, candidates: list[JsonObject]) -> str:
    return "LLM draft" if index == 0 and len(candidates) > 1 else "draft"


def _merge_sources(base: JsonObject, evidence: list[Evidence]) -> list[object]:
    existing = base.get("sources")
    sources: list[object] = list(existing) if isinstance(existing, list) else []
    known = {s.get("url") for s in sources if isinstance(s, dict)}
    sources.extend({**item} for item in evidence if item["url"] not in known)
    return sources


def _handle_entry(handle: Handle) -> JsonObject:
    entry: JsonObject = {"platform": handle[0], "username": handle[1]}
    url = profile_url(handle)
    if url:
        entry["url"] = url
    return entry


def _apply_handles(
    record: JsonObject, resolution: Resolution, handles: list[Handle]
) -> None:
    if handles:
        record["handles"] = [_handle_entry(h) for h in handles]
        record["link_confidence"] = _confidence(resolution, handles[0])
    else:
        record.pop("handles", None)
        record.pop("link_confidence", None)


def _handles_for_draft(resolution: Resolution, kept: list[Handle]) -> list[Handle]:
    """Kept handles first (Quick-Add passes the pasted one, even unconfirmed), then site links."""
    ordered = list(kept)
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
        if k not in ("sources", "flags") and not is_blank(v)
    }
