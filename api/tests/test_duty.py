import json

import pytest
from fastapi.testclient import TestClient

from maker_map_api import config, duty

REQUIRED_CHAPTERS = {
    "04",
    "33",
    "34",
    "42",
    "44",
    "61",
    "62",
    "63",
    "69",
    "71",
    "94",
    "95",
    "96",
}
REQUIRED_COUNTRIES = {
    "IN",
    "US",
    "GB",
    "DE",
    "FR",
    "NL",
    "SE",
    "IT",
    "ES",
    "CA",
    "AU",
    "JP",
    "SG",
}


def test_duty_snapshot_files_have_required_coverage_and_sources() -> None:
    duty_path = config.duty_dir()
    data = duty.load_duty_data(duty_path)

    assert REQUIRED_CHAPTERS <= set(data.chapters)
    assert REQUIRED_COUNTRIES <= set(data.country_rules)
    assert REQUIRED_COUNTRIES <= set(data.mfn_rates)
    for code in REQUIRED_COUNTRIES:
        assert REQUIRED_CHAPTERS <= set(data.mfn_rates[code].chapters)

    assert data.country_rules["US"].de_minimis_duty == 0.0
    assert "2025" in (data.country_rules["US"].note or "")

    for filename in (
        "hs_chapters.json",
        "category_chapters.json",
        "country_rules.json",
        "mfn_rates.json",
        "fx_rates.json",
    ):
        raw = json.loads((duty_path / filename).read_text(encoding="utf-8"))
        assert raw["effective_date"]
        assert raw["sources"]
        for src in raw["sources"]:
            assert src["label"] and src["url"].startswith("https://")


def test_duty_meta_endpoint(client: TestClient) -> None:
    response = client.get("/duty/meta")

    assert response.status_code == 200
    body = response.json()
    assert body["disclaimer"] == duty.DISCLAIMER
    assert {c["code"] for c in body["countries"]} >= REQUIRED_COUNTRIES
    assert {ch["chapter"] for ch in body["chapters"]} >= REQUIRED_CHAPTERS
    assert body["category_chapters"]["perfume"] == "33"
    assert body["category_chapters"]["furniture"] == "94"
    assert body["category_chapters"]["honey"] == "04"
    assert {"EUR", "INR", "USD", "GBP", "SEK"} <= set(body["currencies"])


def test_estimate_cif_se_to_in() -> None:
    data = duty.load_duty_data(config.duty_dir())
    result = duty.estimate_duty(
        data,
        origin_country="SE",
        destination_country="IN",
        hs_chapter=None,
        category="furniture",
        shipping_scope="international",
        item_value=250.0,
        shipping_cost=40.0,
        currency="EUR",
    )

    assert result["kind"] == "estimate"
    assert result["hs_chapter"] == "94"
    assert result["currency"] == "INR"
    rate = result["exchange_rate"]
    assert rate == data.fx_rates["INR"]
    item_inr = round(250.0 * rate, 2)
    ship_inr = round(40.0 * rate, 2)
    cif_inr = round(item_inr + ship_inr, 2)
    mfn = data.mfn_rates["IN"].chapters["94"]
    expected_duty = round(cif_inr * mfn / 100.0, 2)
    expected_tax = round((cif_inr + expected_duty) * 0.18, 2)
    assert result["totals"] == {
        "item": item_inr,
        "shipping": ship_inr,
        "duty": expected_duty,
        "tax": expected_tax,
        "fees": 0.0,
        "total": round(item_inr + ship_inr + expected_duty + expected_tax, 2),
    }
    assert len(result["steps"]) == 8
    assert result["warnings"]


def test_estimate_domestic_has_zero_duty_and_tax() -> None:
    data = duty.load_duty_data(config.duty_dir())
    result = duty.estimate_duty(
        data,
        origin_country="IN",
        destination_country="IN",
        hs_chapter="33",
        category=None,
        shipping_scope="domestic_only",
        item_value=1000.0,
        shipping_cost=100.0,
        currency="INR",
    )

    assert result["kind"] == "domestic"
    assert result["message"]
    assert result["totals"] == {
        "item": 1000.0,
        "shipping": 100.0,
        "duty": 0.0,
        "tax": 0.0,
        "fees": 0.0,
        "total": 1100.0,
    }


@pytest.mark.parametrize("scope", ["domestic_only", "single_state"])
def test_estimate_not_shipped_when_scope_is_domestic(scope: str) -> None:
    data = duty.load_duty_data(config.duty_dir())
    result = duty.estimate_duty(
        data,
        origin_country="IN",
        destination_country="US",
        hs_chapter="33",
        category=None,
        shipping_scope=scope,
        item_value=50.0,
        shipping_cost=10.0,
        currency="USD",
    )

    assert result["kind"] == "not_shipped"
    assert result["totals"] is None
    assert "India" in (result["message"] or "")


def test_single_state_seller_is_not_described_as_shipping_country_wide() -> None:
    data = duty.load_duty_data(config.duty_dir())

    result = duty.estimate_duty(
        data,
        origin_country="IN",
        destination_country="US",
        hs_chapter="33",
        category=None,
        shipping_scope="single_state",
        item_value=50.0,
        shipping_cost=10.0,
        currency="USD",
    )

    assert result["message"] == (
        "This seller ships only within one state or region of India."
    )


def test_converted_customs_value_line_adds_up_to_its_amount() -> None:
    data = duty.load_duty_data(config.duty_dir())

    result = duty.estimate_duty(
        data,
        origin_country="SE",
        destination_country="IN",
        hs_chapter=None,
        category="furniture",
        shipping_scope="international",
        item_value=3.0,
        shipping_cost=3.0,
        currency="EUR",
    )

    rate = result["exchange_rate"]
    part = round(3.0 * rate, 2)
    step = next(s for s in result["steps"] if s["label"].startswith("Customs value"))
    assert step["amount"] == round(part + part, 2)
    assert f"({part:.2f} INR)" in step["detail"]
    assert step["detail"].endswith(f"= {step['amount']:.2f} INR")


def test_estimate_unsupported_country_or_chapter() -> None:
    data = duty.load_duty_data(config.duty_dir())
    missing_country = duty.estimate_duty(
        data,
        origin_country="SE",
        destination_country="BR",
        hs_chapter="94",
        category=None,
        shipping_scope="international",
        item_value=100.0,
        shipping_cost=20.0,
        currency="EUR",
    )
    assert missing_country["kind"] == "unsupported"
    assert missing_country["totals"] is None
    assert "BR" in (missing_country["message"] or "")


def test_de_minimis_below_and_above_for_gb_and_ca() -> None:
    data = duty.load_duty_data(config.duty_dir())

    # GB: FOB duty de minimis £135, while 20% VAT applies on item + shipping + duty.
    gb_below = duty.estimate_duty(
        data,
        origin_country="US",
        destination_country="GB",
        hs_chapter="42",
        category=None,
        shipping_scope="international",
        item_value=100.0,
        shipping_cost=25.0,
        currency="GBP",
    )
    assert gb_below["totals"] is not None
    assert gb_below["totals"]["duty"] == 0.0
    assert gb_below["totals"]["tax"] == 25.0
    assert gb_below["totals"]["fees"] == 8.0
    gb_below_tax_step = next(s for s in gb_below["steps"] if "VAT" in s["label"])
    assert "100.00 item + 25.00 shipping + 0.00 duty" in gb_below_tax_step["detail"]

    gb_above = duty.estimate_duty(
        data,
        origin_country="US",
        destination_country="GB",
        hs_chapter="42",
        category=None,
        shipping_scope="international",
        item_value=200.0,
        shipping_cost=25.0,
        currency="GBP",
    )
    assert gb_above["totals"] is not None
    assert gb_above["totals"]["duty"] == 8.0
    assert gb_above["totals"]["tax"] == 46.6
    gb_above_tax_step = next(s for s in gb_above["steps"] if "VAT" in s["label"])
    assert "200.00 item + 25.00 shipping + 8.00 duty" in gb_above_tax_step["detail"]

    # CA: below CAD 20 FOB -> neither duty nor GST nor clearance fee.
    ca_below = duty.estimate_duty(
        data,
        origin_country="US",
        destination_country="CA",
        hs_chapter="42",
        category=None,
        shipping_scope="international",
        item_value=15.0,
        shipping_cost=12.0,
        currency="CAD",
    )
    assert ca_below["totals"] == {
        "item": 15.0,
        "shipping": 12.0,
        "duty": 0.0,
        "tax": 0.0,
        "fees": 0.0,
        "total": 27.0,
    }


def test_cif_vs_fob_valuation_basis() -> None:
    data = duty.load_duty_data(config.duty_dir())

    # DE uses CIF: customs value includes shipping (100 + 50 = 150 EUR).
    de_res = duty.estimate_duty(
        data,
        origin_country="US",
        destination_country="DE",
        hs_chapter="62",
        category=None,
        shipping_scope="international",
        item_value=100.0,
        shipping_cost=50.0,
        currency="EUR",
    )
    # US uses FOB: customs value excludes shipping (100 USD).
    us_res = duty.estimate_duty(
        data,
        origin_country="DE",
        destination_country="US",
        hs_chapter="62",
        category=None,
        shipping_scope="international",
        item_value=100.0,
        shipping_cost=50.0,
        currency="USD",
    )

    de_val_step = next(s for s in de_res["steps"] if "Customs value" in s["label"])
    us_val_step = next(s for s in us_res["steps"] if "Customs value" in s["label"])
    assert "CIF" in de_val_step["label"]
    assert de_val_step["amount"] == 150.0
    assert "FOB" in us_val_step["label"]
    assert us_val_step["amount"] == 100.0


def test_fob_destinations_tax_base_includes_shipping() -> None:
    data = duty.load_duty_data(config.duty_dir())

    # AU: duty exempt <= AUD 1000 FOB, 10% GST applies on item + shipping + duty.
    au_res = duty.estimate_duty(
        data,
        origin_country="US",
        destination_country="AU",
        hs_chapter="62",
        category=None,
        shipping_scope="international",
        item_value=500.0,
        shipping_cost=100.0,
        currency="AUD",
    )
    assert au_res["totals"] is not None
    assert au_res["totals"]["duty"] == 0.0
    assert au_res["totals"]["tax"] == 60.0
    au_tax_step = next(s for s in au_res["steps"] if "GST" in s["label"])
    assert "500.00 item + 100.00 shipping + 0.00 duty" in au_tax_step["detail"]

    # CA: duty on FOB item (7% * 100 = 7.00), GST on item + shipping + duty (5% * 127 = 6.35).
    ca_res = duty.estimate_duty(
        data,
        origin_country="US",
        destination_country="CA",
        hs_chapter="42",
        category=None,
        shipping_scope="international",
        item_value=100.0,
        shipping_cost=20.0,
        currency="CAD",
    )
    assert ca_res["totals"] is not None
    assert ca_res["totals"]["duty"] == 7.0
    assert ca_res["totals"]["tax"] == 6.35
    ca_tax_step = next(s for s in ca_res["steps"] if "GST" in s["label"])
    assert "100.00 item + 20.00 shipping + 7.00 duty" in ca_tax_step["detail"]


def test_eu_low_value_flat_duty_below_and_above_threshold() -> None:
    data = duty.load_duty_data(config.duty_dir())

    for eu_code in ("DE", "FR", "NL", "SE", "IT", "ES"):
        assert data.country_rules[eu_code].low_value_flat_duty is not None

    # DE <= EUR 150 uses flat EUR 3 instead of 11.5% MFN.
    de_low = duty.estimate_duty(
        data,
        origin_country="US",
        destination_country="DE",
        hs_chapter="62",
        category=None,
        shipping_scope="international",
        item_value=100.0,
        shipping_cost=20.0,
        currency="EUR",
    )
    assert de_low["totals"] is not None
    assert de_low["totals"]["duty"] == 3.0
    de_low_step = next(
        s for s in de_low["steps"] if s["label"].startswith("Customs duty")
    )
    assert "Low-value flat duty rule" in de_low_step["detail"]
    assert de_low_step["source"] is not None

    # DE > EUR 150 uses standard 11.5% MFN (11.5% * 170 = 19.55).
    de_high = duty.estimate_duty(
        data,
        origin_country="US",
        destination_country="DE",
        hs_chapter="62",
        category=None,
        shipping_scope="international",
        item_value=150.0,
        shipping_cost=20.0,
        currency="EUR",
    )
    assert de_high["totals"] is not None
    assert de_high["totals"]["duty"] == 19.55
    de_high_step = next(
        s for s in de_high["steps"] if s["label"].startswith("Customs duty")
    )
    assert "Standard MFN rule" in de_high_step["detail"]

    # SE (SEK) converts EUR 3 flat duty into SEK when CIF <= EUR 150 in SEK.
    se_low = duty.estimate_duty(
        data,
        origin_country="US",
        destination_country="SE",
        hs_chapter="62",
        category=None,
        shipping_scope="international",
        item_value=100.0,
        shipping_cost=20.0,
        currency="EUR",
    )
    expected_sek_duty = round(3.0 * data.fx_rates["SEK"], 2)
    assert se_low["currency"] == "SEK"
    assert se_low["totals"] is not None
    assert se_low["totals"]["duty"] == expected_sek_duty
    se_step = next(s for s in se_low["steps"] if s["label"].startswith("Customs duty"))
    assert "Low-value flat duty rule" in se_step["detail"]
    assert "SEK" in se_step["detail"]


def test_us_destination_includes_additional_tariff_warning_with_source() -> None:
    data = duty.load_duty_data(config.duty_dir())
    us_res = duty.estimate_duty(
        data,
        origin_country="DE",
        destination_country="US",
        hs_chapter="62",
        category=None,
        shipping_scope="international",
        item_value=100.0,
        shipping_cost=20.0,
        currency="USD",
    )

    assert any(
        "additional us tariffs" in w.lower()
        and "on top of mfn" in w.lower()
        and "https://" in w
        for w in us_res["warnings"]
    )


def test_post_duty_estimate_happy_path(client: TestClient) -> None:
    response = client.post(
        "/duty/estimate",
        json={
            "origin_country": "SE",
            "destination_country": "IN",
            "category": "furniture",
            "shipping_scope": "international",
            "item_value": 250.0,
            "shipping_cost": 40.0,
            "currency": "EUR",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["kind"] == "estimate"
    assert body["hs_chapter"] == "94"
    assert body["currency"] == "INR"
    assert body["totals"]["total"] > body["totals"]["item"]


@pytest.mark.parametrize(
    "payload",
    [
        {
            "origin_country": "SE",
            "destination_country": "IN",
            "hs_chapter": "99",
            "item_value": 100,
            "shipping_cost": 10,
            "currency": "EUR",
        },
        {
            "origin_country": "SE",
            "destination_country": "IN",
            "category": "nonexistent_category",
            "item_value": 100,
            "shipping_cost": 10,
            "currency": "EUR",
        },
        {
            "origin_country": "SE",
            "destination_country": "IN",
            "item_value": 100,
            "shipping_cost": 10,
            "currency": "EUR",
        },
        {
            "origin_country": "SE",
            "destination_country": "IN",
            "hs_chapter": "94",
            "item_value": 100,
            "shipping_cost": 10,
            "currency": "XYZ",
        },
        {
            "origin_country": "se",
            "destination_country": "IN",
            "hs_chapter": "94",
            "item_value": 100,
            "shipping_cost": 10,
            "currency": "EUR",
        },
        {
            "origin_country": "SE",
            "destination_country": "IN",
            "hs_chapter": "94",
            "item_value": -1,
            "shipping_cost": 10,
            "currency": "EUR",
        },
    ],
)
def test_post_duty_estimate_422_cases(client: TestClient, payload: dict) -> None:
    response = client.post("/duty/estimate", json=payload)

    assert response.status_code == 422
