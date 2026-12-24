"""Čisté funkcie: čísla z portálu a skladanie štatistík (bez spustenej HA)."""
import pytest

from custom_components.magna.coordinator import _parse_sumar_value, compute_band_metrics
from custom_components.magna.statistics import build_statistics


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("987.65 kWh", 987.65),
        ("1 234.56 kWh", 1234.56),  # formát, aký posiela portál
        ("1\u00a0234.56 kWh", 1234.56),
        ("1\u202f234.56 kWh", 1234.56),
        ("1&nbsp;234.56 kWh", 1234.56),
        ("12 345 678.90 EUR", 12345678.90),
        ("1,234.56 kWh", 1234.56),
        ("1.234,56 kWh", 1234.56),
        ("1.234.567 kWh", 1234567.0),
        ("22,64 kWh", 22.64),
        ("1.02 MWh", 1020.0),
        ("8.40 kW", 8.4),
        ("-5.10 EUR", -5.1),
        ("0 kWh", 0.0),
        # nečíselné bunky musia ostať textom
        ("22.08.2026 12:00", "22.08.2026 12:00"),
        ("- kWh", "- kWh"),
        ("", ""),
    ],
)
def test_parse_value(raw, expected):
    """Každý rozumný zápis čísla sa prečíta, dátum ostane textom."""
    assert _parse_sumar_value(raw) == expected


def test_unknown_format_is_none_with_warning(caplog):
    """Nečitateľná hodnota dá None a varovanie, nikdy nie text do senzora."""
    html = "<td>Celková spotreba za mesiac</td><td class='num'>veľa kWh</td>"
    metrics = compute_band_metrics({"text_sumar": html}, "mesiac")
    assert metrics["total_kwh"] is None
    assert "Neznámy formát" in caplog.text


def test_costs_over_thousand():
    """Nad 1000 kWh sa dopočíta distribúcia aj náklady, silová zložka s DPH."""
    html = (
        "<td>Celková spotreba za mesiac</td><td class='num'>1 200.00 kWh</td>"
        "<td>Celkové náklady v 4T za mesiac</td><td class='num'>100.00 EUR</td>"
    )
    metrics = compute_band_metrics({"text_sumar": html}, "mesiac")
    assert metrics["distribution_eur"] == 56.76
    assert metrics["total_with_distribution_eur"] == 175.76  # 100 * 1.19 + 56.76
    assert metrics["total_with_fixed_eur"] == 193.26


def test_build_statistics_rules():
    """Budúce dni sa nezakladajú, staré nulové sa prepočítajú, nezmenené sa nepíšu."""
    stored = {"2026-12-01": (5.0, 5.0), "2026-12-02": (0.0, 999.0), "2026-12-31": (0.0, 999.0)}
    fresh = {"2026-12-01": 5.0, "2026-12-02": 7.0, "2026-12-03": 0.0, "2026-12-04": 0.0}
    rows = build_statistics(stored, fresh, "2026-12-03")
    assert [(r["start"].day, r["state"], r["sum"]) for r in rows] == [
        (2, 7.0, 12.0),
        (3, 0.0, 12.0),
        (31, 0.0, 12.0),
    ]
    assert build_statistics({}, fresh, None) == []
