# 06 Import-duty estimator

Stage: 4. Optional.

## Goal

Give a rough idea of the duty and tax you'd pay ordering from a seller in another country. The result is always labelled as an estimate, not customs advice.

## User stories

- I found a Swedish woodworker and want to know roughly what I'd pay on top of the price to import a chair into India.
- I want to know whether a small order falls under my country's duty-free threshold.

## Behaviour

Inputs: origin country (pre-filled from the entity), destination country (remembered), category (pre-filled, mapped to an HS chapter, editable), item value, shipping cost, currency.

Steps, each shown with its source and data date:
1. Map the category to an HS chapter using a local lookup table (e.g. wooden furniture → chapter 94, essential oils and perfumes → 33, jewellery → 71, honey → 04).
2. Convert value and shipping into the destination currency with Frankfurter (ECB rates).
3. Work out the customs value: CIF or FOB, depending on the destination country's rule.
4. If the value is below the destination's de minimis threshold, duty is 0 (some countries still charge VAT/GST).
5. Duty = MFN rate for the HS chapter × customs value.
6. VAT/GST = rate × (customs value + duty), following the destination's rule.
7. Add a typical courier clearance/handling fee, if known.
8. Total = item + shipping + duty + tax + fees.

Every result carries a visible note: "Rough estimate. Actual duty depends on exact HS code, trade agreements, declared value and the courier."

## Data used

Static JSON snapshots, added to the data folder in Stage 4, with source and date fields:
- HS chapters (datasets/harmonized-system)
- MFN average rate per country per HS chapter (World Bank WITS, cross-checked against WTO)
- De minimis thresholds and VAT/GST rates per country (compiled from official customs sources, each with a link)

## API (planned)

- `POST /duty/estimate` returns a step-by-step breakdown

## References

datasets/harmonized-system, World Bank WITS, WTO Tariff & Trade Data, Frankfurter. See [../references.md](../references.md).

## Out of scope

Preferential rates under trade agreements, exact 6–10 digit HS classification, excise duties, restricted or prohibited items.

## Open questions

- How often should the tariff snapshot be refreshed, and should a script do it?
