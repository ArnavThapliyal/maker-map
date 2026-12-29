# 06 Import-duty estimator

Stage: 4. Optional.

## Goal

Give a rough idea of the duty and tax you'd pay ordering from a seller in another country. The result is always labelled as an estimate, not customs advice.

## User stories

- I found a Swedish woodworker and want to know roughly what I'd pay on top of the price to import a chair into India.
- I want to know whether a small order falls under my country's duty-free threshold.

## Behaviour

The estimator is a collapsed "Import duty estimator" section inside the entity drawer (`web/src/components/DutyEstimator.tsx`), so it stays out of the main discovery view.

Inputs: destination country (remembered in the browser's local storage), HS chapter (pre-filled from the entity's first category that maps to one, editable; left pre-filled, the category itself is sent so the result carries the mapping's note; with no chapter the form asks for one), item value, shipping cost and currency. The origin country and the seller's shipping scope come from the entity.

The API (`api/src/maker_map_api/duty.py`) answers with one of four kinds:

| Kind | When | Result |
|---|---|---|
| `estimate` | The countries differ and rules exist for the destination and chapter | Every step with its amount and source, plus totals |
| `domestic` | Origin and destination are the same country | Item plus shipping, and a note that no import duty applies |
| `not_shipped` | The seller is `domestic_only` or `single_state` and the countries differ | "This seller ships only within <country>." and no totals |
| `unsupported` | No rules for the destination, or no MFN rate for the chapter | A message naming what is missing, and no totals |

The steps of an `estimate`, each shown with its source link:
1. HS chapter, from the request or the category map.
2. Currency conversion into the destination currency from the ECB snapshot.
3. Customs value: CIF (item + shipping) or FOB (item only), following the destination's rule.
4. De minimis check: duty is 0 at or below the destination's duty threshold. Tax has its own threshold and a flag for whether it still applies below the duty threshold (the UK, the EU and Australia charge VAT/GST from the first unit).
5. Customs duty = MFN rate for the chapter × customs value. For the EU countries in the snapshot, a parcel at or below EUR 150 pays the flat EUR 3 low-value duty instead (in force from 2026-07-01), converted into the destination currency.
6. VAT/GST = rate × (item + shipping + duty). Shipping is in the tax base even where duty is charged on the FOB value (GB, AU, US, CA).
7. Clearance fee, when the snapshot has a typical courier fee.
8. Landed total = item + shipping + duty + tax + fees.

Amounts are rounded to 2 decimals. Every response carries the snapshot's `effective_date` and the disclaimer "Rough estimate. Actual duty depends on exact HS code, trade agreements, declared value and the courier.", which the panel shows next to the result.

## Data used

Static JSON snapshots, each with `effective_date` and `sources`:
- `data/duty/hs_chapters.json`: the HS chapters maker categories fall into (honey, perfume, soap and candles, leather, wood, apparel, textiles, ceramics, jewellery, furniture, toys, miscellaneous).
- `data/duty/category_chapters.json`: category name to HS chapter.
- `data/duty/country_rules.json`: for AU, CA, DE, ES, FR, GB, IN, IT, JP, NL, SE, SG and US: currency, valuation basis, duty and tax de minimis, tax name and rate, whether tax applies below the duty threshold, and the clearance fee. The US entry reflects the suspension of the $800 de minimis on 2025-08-29, and US estimates carry a warning that additional tariffs on top of MFN may apply depending on the origin country. The EU entries carry the `low_value_flat_duty` rule.
- `data/duty/mfn_rates.json`: MFN simple-average rate per country per chapter (World Bank WITS, WTO tariff profiles, national tariff schedules).
- `data/duty/fx_rates.json`: ECB euro reference rates (as served by Frankfurter) with their date.

Several MFN averages, tax rates and fees are approximations of chapter-level schedules; each such value says so in its `note` field. The API reads the folder from `MAKER_MAP_DUTY_DIR` (default `data/duty/`).

## API

- `GET /duty/meta`: `effective_date`, `disclaimer`, `countries` (`code`, `name`, `currency`), `currencies`, `chapters`, `category_chapters`.
- `POST /duty/estimate`: `{origin_country, destination_country, hs_chapter?, category?, shipping_scope?, item_value, shipping_cost, currency}`. Returns 200 with `kind`, `message`, `steps[]` (`label`, `detail`, `amount`, `source`), `totals` (`item`, `shipping`, `duty`, `tax`, `fees`, `total`, or null), `currency`, `exchange_rate`, `effective_date`, `disclaimer` and `warnings`. 422 for an unknown chapter or currency, or when neither `hs_chapter` nor a mapped `category` is given.

## References

datasets/harmonized-system, World Bank WITS, WTO Tariff & Trade Data, Frankfurter. See [../references.md](../references.md).

## Out of scope

Preferential rates under trade agreements, exact 6–10 digit HS classification, excise duties, restricted or prohibited items, live exchange rates.

## Open questions

- How often should the tariff and FX snapshot be refreshed, and should a script do it?
