"""Pure duty-estimation math and static snapshot loader."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from typing_extensions import TypedDict

DISCLAIMER = (
    "Rough estimate. Actual duty depends on exact HS code, trade agreements, "
    "declared value and the courier."
)


class SourceRef(TypedDict):
    label: str
    url: str


class ChapterInfo(TypedDict):
    chapter: str
    description: str


class CountryMeta(TypedDict):
    code: str
    name: str
    currency: str


class DutyMeta(TypedDict):
    effective_date: str
    disclaimer: str
    countries: list[CountryMeta]
    currencies: list[str]
    chapters: list[ChapterInfo]
    category_chapters: dict[str, str]


class DutyStep(TypedDict):
    label: str
    detail: str
    amount: float | None
    source: SourceRef | None


class DutyTotals(TypedDict):
    item: float
    shipping: float
    duty: float
    tax: float
    fees: float
    total: float


DutyKind = Literal["estimate", "domestic", "not_shipped", "unsupported"]


class DutyEstimateResponse(TypedDict):
    kind: DutyKind
    message: str | None
    origin_country: str
    destination_country: str
    hs_chapter: str | None
    hs_description: str | None
    currency: str
    exchange_rate: float | None
    steps: list[DutyStep]
    totals: DutyTotals | None
    effective_date: str
    disclaimer: str
    warnings: list[str]


class DutyInputError(ValueError):
    """Raised when an estimate request names an unknown chapter, category, or currency."""

    def __init__(self, path: str, message: str) -> None:
        super().__init__(message)
        self.path = path
        self.message = message


@dataclass(frozen=True)
class DutyChapter:
    chapter: str
    description: str
    source: SourceRef
    note: str | None = None


@dataclass(frozen=True)
class CategoryMapping:
    chapter: str
    source: SourceRef
    note: str | None = None


@dataclass(frozen=True)
class LowValueFlatDuty:
    threshold: float
    amount: float
    currency: str
    effective_date: str
    source: SourceRef
    note: str | None = None


@dataclass(frozen=True)
class CountryRule:
    code: str
    name: str
    currency: str
    valuation_basis: Literal["CIF", "FOB"]
    de_minimis_duty: float
    de_minimis_tax: float
    tax_name: str
    tax_rate: float
    tax_applies_below_de_minimis: bool
    clearance_fee: float
    source: SourceRef
    note: str | None = None
    low_value_flat_duty: LowValueFlatDuty | None = None


@dataclass(frozen=True)
class MfnCountryRates:
    chapters: dict[str, float]
    source: SourceRef
    note: str | None = None


@dataclass(frozen=True)
class DutyData:
    effective_date: str
    chapters: dict[str, DutyChapter]
    category_mappings: dict[str, CategoryMapping]
    country_rules: dict[str, CountryRule]
    mfn_rates: dict[str, MfnCountryRates]
    fx_base: str
    fx_rates: dict[str, float]
    fx_source: SourceRef


def _source(raw: dict[str, str]) -> SourceRef:
    return {"label": raw["label"], "url": raw["url"]}


def load_duty_data(duty_dir: Path) -> DutyData:
    chapters_raw = json.loads(
        (duty_dir / "hs_chapters.json").read_text(encoding="utf-8")
    )
    categories_raw = json.loads(
        (duty_dir / "category_chapters.json").read_text(encoding="utf-8")
    )
    rules_raw = json.loads(
        (duty_dir / "country_rules.json").read_text(encoding="utf-8")
    )
    mfn_raw = json.loads((duty_dir / "mfn_rates.json").read_text(encoding="utf-8"))
    fx_raw = json.loads((duty_dir / "fx_rates.json").read_text(encoding="utf-8"))

    chapters: dict[str, DutyChapter] = {}
    for entry in chapters_raw["chapters"]:
        code = entry["chapter"]
        chapters[code] = DutyChapter(
            chapter=code,
            description=entry["description"],
            source=_source(entry["source"]),
            note=entry.get("note"),
        )

    category_mappings: dict[str, CategoryMapping] = {}
    for cat, entry in categories_raw["mappings"].items():
        category_mappings[cat.lower()] = CategoryMapping(
            chapter=entry["chapter"],
            source=_source(entry["source"]),
            note=entry.get("note"),
        )

    country_rules: dict[str, CountryRule] = {}
    for code, entry in rules_raw["countries"].items():
        basis = entry["valuation_basis"]
        if basis not in ("CIF", "FOB"):
            raise ValueError(f"unsupported valuation_basis {basis!r} for {code}")
        flat_raw = entry.get("low_value_flat_duty")
        flat_rule = (
            LowValueFlatDuty(
                threshold=float(flat_raw["threshold"]),
                amount=float(flat_raw["amount"]),
                currency=flat_raw["currency"],
                effective_date=flat_raw["effective_date"],
                source=_source(flat_raw["source"]),
                note=flat_raw.get("note"),
            )
            if flat_raw is not None
            else None
        )
        country_rules[code] = CountryRule(
            code=code,
            name=entry["name"],
            currency=entry["currency"],
            valuation_basis=basis,
            de_minimis_duty=float(entry["de_minimis_duty"]),
            de_minimis_tax=float(entry["de_minimis_tax"]),
            tax_name=entry["tax_name"],
            tax_rate=float(entry["tax_rate"]),
            tax_applies_below_de_minimis=bool(entry["tax_applies_below_de_minimis"]),
            clearance_fee=float(entry["clearance_fee"]),
            source=_source(entry["source"]),
            note=entry.get("note"),
            low_value_flat_duty=flat_rule,
        )

    mfn_rates: dict[str, MfnCountryRates] = {}
    for code, entry in mfn_raw["rates"].items():
        mfn_rates[code] = MfnCountryRates(
            chapters={k: float(v) for k, v in entry["chapters"].items()},
            source=_source(entry["source"]),
            note=entry.get("note"),
        )

    effective_date = max(
        chapters_raw["effective_date"],
        categories_raw["effective_date"],
        rules_raw["effective_date"],
        mfn_raw["effective_date"],
        fx_raw["effective_date"],
    )

    return DutyData(
        effective_date=effective_date,
        chapters=chapters,
        category_mappings=category_mappings,
        country_rules=country_rules,
        mfn_rates=mfn_rates,
        fx_base=fx_raw["base"],
        fx_rates={k: float(v) for k, v in fx_raw["rates"].items()},
        fx_source=_source(fx_raw["sources"][0]),
    )


def build_meta(data: DutyData) -> DutyMeta:
    return {
        "effective_date": data.effective_date,
        "disclaimer": DISCLAIMER,
        "countries": [
            {"code": r.code, "name": r.name, "currency": r.currency}
            for r in sorted(data.country_rules.values(), key=lambda c: c.code)
        ],
        "currencies": sorted(data.fx_rates),
        "chapters": [
            {"chapter": c.chapter, "description": c.description}
            for c in sorted(data.chapters.values(), key=lambda ch: ch.chapter)
        ],
        "category_chapters": {
            cat: mapping.chapter
            for cat, mapping in sorted(data.category_mappings.items())
        },
    }


def exchange_rate(data: DutyData, src_currency: str, dst_currency: str) -> float:
    if src_currency == dst_currency:
        return 1.0
    src_per_base = data.fx_rates[src_currency]
    dst_per_base = data.fx_rates[dst_currency]
    return round(dst_per_base / src_per_base, 6)


def resolve_chapter(
    data: DutyData, hs_chapter: str | None, category: str | None
) -> tuple[DutyChapter, str | None, str | None]:
    if hs_chapter is not None:
        chapter = data.chapters.get(hs_chapter)
        if chapter is None:
            raise DutyInputError("$.hs_chapter", f"unknown HS chapter {hs_chapter!r}")
        return chapter, None, None

    if category is not None and category.strip():
        key = category.strip().lower()
        mapping = data.category_mappings.get(key)
        if mapping is None:
            raise DutyInputError("$.category", f"unmapped category {category!r}")
        chapter = data.chapters.get(mapping.chapter)
        if chapter is None:
            raise DutyInputError(
                "$.category", f"category {category!r} maps to unknown chapter"
            )
        return chapter, key, mapping.note

    raise DutyInputError("$", "either hs_chapter or a mapped category is required")


def _unique_notes(*notes: str | None) -> list[str]:
    seen: list[str] = []
    for note in notes:
        if note and note not in seen:
            seen.append(note)
    return seen


def estimate_duty(
    data: DutyData,
    *,
    origin_country: str,
    destination_country: str,
    hs_chapter: str | None,
    category: str | None,
    shipping_scope: str | None,
    item_value: float,
    shipping_cost: float,
    currency: str,
) -> DutyEstimateResponse:
    if currency not in data.fx_rates:
        raise DutyInputError("$.currency", f"unknown currency {currency!r}")

    chapter, mapped_category, mapping_note = resolve_chapter(data, hs_chapter, category)
    dest_rule = data.country_rules.get(destination_country)
    dest_currency = dest_rule.currency if dest_rule else currency

    if (
        shipping_scope in ("domestic_only", "single_state")
        and origin_country != destination_country
    ):
        origin_rule = data.country_rules.get(origin_country)
        origin_label = origin_rule.name if origin_rule else origin_country
        return {
            "kind": "not_shipped",
            "message": (
                f"This seller ships only within one state or region of {origin_label}."
                if shipping_scope == "single_state"
                else f"This seller ships only within {origin_label}."
            ),
            "origin_country": origin_country,
            "destination_country": destination_country,
            "hs_chapter": chapter.chapter,
            "hs_description": chapter.description,
            "currency": dest_currency,
            "exchange_rate": None,
            "steps": [],
            "totals": None,
            "effective_date": data.effective_date,
            "disclaimer": DISCLAIMER,
            "warnings": [],
        }

    if origin_country == destination_country:
        rate = exchange_rate(data, currency, dest_currency)
        item_dest = round(item_value * rate, 2)
        shipping_dest = round(shipping_cost * rate, 2)
        total = round(item_dest + shipping_dest, 2)
        steps: list[DutyStep] = []
        if currency != dest_currency:
            steps.append(
                {
                    "label": "Currency conversion",
                    "detail": f"1 {currency} = {rate} {dest_currency}",
                    "amount": total,
                    "source": data.fx_source,
                }
            )
        steps.append(
            {
                "label": "Domestic order",
                "detail": (
                    f"{item_dest:.2f} {dest_currency} + {shipping_dest:.2f} {dest_currency} "
                    f"shipping = {total:.2f} {dest_currency}"
                ),
                "amount": total,
                "source": None,
            }
        )
        return {
            "kind": "domestic",
            "message": "No import duty applies for domestic orders.",
            "origin_country": origin_country,
            "destination_country": destination_country,
            "hs_chapter": chapter.chapter,
            "hs_description": chapter.description,
            "currency": dest_currency,
            "exchange_rate": rate,
            "steps": steps,
            "totals": {
                "item": item_dest,
                "shipping": shipping_dest,
                "duty": 0.0,
                "tax": 0.0,
                "fees": 0.0,
                "total": total,
            },
            "effective_date": data.effective_date,
            "disclaimer": DISCLAIMER,
            "warnings": [],
        }

    if dest_rule is None:
        return {
            "kind": "unsupported",
            "message": f"No customs rules available for destination country {destination_country}.",
            "origin_country": origin_country,
            "destination_country": destination_country,
            "hs_chapter": chapter.chapter,
            "hs_description": chapter.description,
            "currency": dest_currency,
            "exchange_rate": None,
            "steps": [],
            "totals": None,
            "effective_date": data.effective_date,
            "disclaimer": DISCLAIMER,
            "warnings": [],
        }

    mfn_entry = data.mfn_rates.get(destination_country)
    mfn_rate = mfn_entry.chapters.get(chapter.chapter) if mfn_entry else None
    if mfn_entry is None or mfn_rate is None:
        return {
            "kind": "unsupported",
            "message": (
                f"No MFN tariff rate available for HS chapter {chapter.chapter} "
                f"in {dest_rule.name}."
            ),
            "origin_country": origin_country,
            "destination_country": destination_country,
            "hs_chapter": chapter.chapter,
            "hs_description": chapter.description,
            "currency": dest_currency,
            "exchange_rate": None,
            "steps": [],
            "totals": None,
            "effective_date": data.effective_date,
            "disclaimer": DISCLAIMER,
            "warnings": [],
        }

    rate = exchange_rate(data, currency, dest_currency)
    item_dest = round(item_value * rate, 2)
    shipping_dest = round(shipping_cost * rate, 2)

    if dest_rule.valuation_basis == "CIF":
        customs_value = round(item_dest + shipping_dest, 2)
        if currency == dest_currency:
            val_detail = (
                f"{item_dest:.2f} {dest_currency} + {shipping_dest:.2f} {dest_currency} "
                f"shipping = {customs_value:.2f} {dest_currency}"
            )
        else:
            # Each part is converted and rounded on its own, so show both conversions;
            # one multiplication of the source total would not add up to the amount.
            val_detail = (
                f"{item_value:.2f} {currency} ({item_dest:.2f} {dest_currency}) + "
                f"{shipping_cost:.2f} {currency} shipping ({shipping_dest:.2f} "
                f"{dest_currency}) at {rate} = {customs_value:.2f} {dest_currency}"
            )
    else:
        customs_value = item_dest
        if currency == dest_currency:
            val_detail = (
                f"{item_dest:.2f} {dest_currency} (shipping excluded under FOB)"
            )
        else:
            val_detail = (
                f"{item_value:.2f} {currency} × {rate} = {customs_value:.2f} {dest_currency} "
                f"(shipping excluded under FOB)"
            )

    below_duty_dm = (
        dest_rule.de_minimis_duty > 0 and customs_value <= dest_rule.de_minimis_duty
    )
    flat_rule = dest_rule.low_value_flat_duty
    flat_duty_applied = False
    flat_threshold_dest = 0.0
    flat_rate = 1.0
    if not below_duty_dm and flat_rule is not None:
        flat_rate = exchange_rate(data, flat_rule.currency, dest_currency)
        flat_threshold_dest = round(flat_rule.threshold * flat_rate, 2)
        if customs_value <= flat_threshold_dest:
            flat_duty_applied = True
            duty = round(flat_rule.amount * flat_rate, 2)
        else:
            duty = round(customs_value * (mfn_rate / 100.0), 2)
    else:
        duty = 0.0 if below_duty_dm else round(customs_value * (mfn_rate / 100.0), 2)

    below_tax_dm = (
        dest_rule.de_minimis_tax > 0 and customs_value <= dest_rule.de_minimis_tax
    )
    if dest_rule.tax_rate <= 0:
        tax = 0.0
        tax_detail = f"No federal {dest_rule.tax_name}"
    elif below_tax_dm:
        tax = 0.0
        tax_detail = (
            f"0.00 {dest_currency} (below {dest_rule.de_minimis_tax:.2f} {dest_currency} "
            f"tax de minimis)"
        )
    elif below_duty_dm and not dest_rule.tax_applies_below_de_minimis:
        tax = 0.0
        tax_detail = (
            f"0.00 {dest_currency} (exempt below {dest_rule.de_minimis_duty:.2f} "
            f"{dest_currency} de minimis)"
        )
    else:
        # VAT/GST always applies to item + shipping + duty, even when duty uses FOB.
        tax_base = round(item_dest + shipping_dest + duty, 2)
        tax = round(tax_base * (dest_rule.tax_rate / 100.0), 2)
        tax_detail = (
            f"{dest_rule.tax_rate}% × ({item_dest:.2f} item + {shipping_dest:.2f} "
            f"shipping + {duty:.2f} duty) = {tax:.2f} {dest_currency}"
        )

    fees = (
        round(dest_rule.clearance_fee, 2)
        if (duty > 0 or tax > 0) and dest_rule.clearance_fee > 0
        else 0.0
    )
    total = round(item_dest + shipping_dest + duty + tax + fees, 2)

    chapter_detail = f"Chapter {chapter.chapter}: {chapter.description}"
    if mapped_category:
        chapter_detail += f" (from category {mapped_category!r})"

    dm_source = dest_rule.source
    if below_duty_dm:
        dm_detail = (
            f"Customs value {customs_value:.2f} {dest_currency} ≤ "
            f"{dest_rule.de_minimis_duty:.2f} {dest_currency} de minimis (duty waived)"
        )
    elif flat_duty_applied and flat_rule is not None:
        dm_detail = (
            f"Customs value {customs_value:.2f} {dest_currency} ≤ "
            f"{flat_threshold_dest:.2f} {dest_currency} ({flat_rule.threshold:.2f} "
            f"{flat_rule.currency}) low-value threshold (flat duty rule applies instead of MFN)"
        )
        dm_source = flat_rule.source
    elif flat_rule is not None:
        dm_detail = (
            f"Customs value {customs_value:.2f} {dest_currency} > "
            f"{flat_threshold_dest:.2f} {dest_currency} ({flat_rule.threshold:.2f} "
            f"{flat_rule.currency}) low-value threshold (standard {mfn_rate}% MFN rate applies)"
        )
        dm_source = flat_rule.source
    elif dest_rule.de_minimis_duty <= 0:
        dm_detail = f"No duty de minimis threshold in {dest_rule.name} (standard MFN rate applies)"
    else:
        dm_detail = (
            f"Customs value {customs_value:.2f} {dest_currency} > "
            f"{dest_rule.de_minimis_duty:.2f} {dest_currency} de minimis "
            f"(standard MFN rate applies)"
        )

    if below_duty_dm:
        duty_label = f"Customs duty ({mfn_rate}% MFN)"
        duty_detail = (
            f"0.00 {dest_currency} (below {dest_rule.de_minimis_duty:.2f} "
            f"{dest_currency} de minimis)"
        )
        duty_source = mfn_entry.source
    elif flat_duty_applied and flat_rule is not None:
        duty_label = (
            f"Customs duty (low-value flat {flat_rule.amount:.2f} {flat_rule.currency})"
        )
        if flat_rule.currency == dest_currency:
            duty_detail = (
                f"Low-value flat duty rule (<= {flat_rule.threshold:.2f} {flat_rule.currency}): "
                f"{duty:.2f} {dest_currency} instead of {mfn_rate}% MFN"
            )
        else:
            duty_detail = (
                f"Low-value flat duty rule (<= {flat_rule.threshold:.2f} {flat_rule.currency}): "
                f"{flat_rule.amount:.2f} {flat_rule.currency} × {flat_rate} = "
                f"{duty:.2f} {dest_currency} instead of {mfn_rate}% MFN"
            )
        duty_source = flat_rule.source
    else:
        duty_label = f"Customs duty ({mfn_rate}% MFN)"
        duty_detail = (
            f"Standard MFN rule ({mfn_rate}%): {mfn_rate}% × {customs_value:.2f} "
            f"{dest_currency} = {duty:.2f} {dest_currency}"
        )
        duty_source = mfn_entry.source

    fees_detail = (
        f"Typical postal/courier handling fee = {fees:.2f} {dest_currency}"
        if fees > 0
        else "None / varies by courier"
    )

    steps: list[DutyStep] = [
        {
            "label": "HS chapter",
            "detail": chapter_detail,
            "amount": None,
            "source": chapter.source,
        },
        {
            "label": "Currency conversion",
            "detail": (
                f"No conversion needed ({dest_currency})"
                if currency == dest_currency
                else f"1 {currency} = {rate} {dest_currency}"
            ),
            "amount": round(item_dest + shipping_dest, 2),
            "source": data.fx_source,
        },
        {
            "label": f"Customs value ({dest_rule.valuation_basis})",
            "detail": val_detail,
            "amount": customs_value,
            "source": dest_rule.source,
        },
        {
            "label": "De minimis check",
            "detail": dm_detail,
            "amount": None,
            "source": dm_source,
        },
        {
            "label": duty_label,
            "detail": duty_detail,
            "amount": duty,
            "source": duty_source,
        },
        {
            "label": f"{dest_rule.tax_name} ({dest_rule.tax_rate}%)",
            "detail": tax_detail,
            "amount": tax,
            "source": dest_rule.source,
        },
        {
            "label": "Estimated clearance fee",
            "detail": fees_detail,
            "amount": fees,
            "source": dest_rule.source,
        },
        {
            "label": "Estimated landed total",
            "detail": (
                f"{item_dest:.2f} + {shipping_dest:.2f} + {duty:.2f} + "
                f"{tax:.2f} + {fees:.2f} = {total:.2f} {dest_currency}"
            ),
            "amount": total,
            "source": None,
        },
    ]

    warnings = _unique_notes(
        chapter.note,
        mapping_note,
        flat_rule.note if flat_duty_applied and flat_rule is not None else None,
        dest_rule.note,
        mfn_entry.note,
    )

    return {
        "kind": "estimate",
        "message": None,
        "origin_country": origin_country,
        "destination_country": destination_country,
        "hs_chapter": chapter.chapter,
        "hs_description": chapter.description,
        "currency": dest_currency,
        "exchange_rate": rate,
        "steps": steps,
        "totals": {
            "item": item_dest,
            "shipping": shipping_dest,
            "duty": duty,
            "tax": tax,
            "fees": fees,
            "total": total,
        },
        "effective_date": data.effective_date,
        "disclaimer": DISCLAIMER,
        "warnings": warnings,
    }
