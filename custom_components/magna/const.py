"""Constants for the Magna Energia iPortal integration."""
from __future__ import annotations

from datetime import timedelta

DOMAIN = "magna"

PORTAL_BASE_URL = "https://iportal.magna-energia.sk"
EP_LOGIN = "/ajax/login.php"
EP_LOAD = "/ajax/load.php"

# Magna's iPortal (dodavatel/supplier) is a billing portal, not a telemetry feed - it only
# ever shows daily/monthly totals, never anything real-time, and the underlying interval data
# is settled roughly once a day (a given day first appears several days late - see the
# "Posledný zúčtovaný deň" logic in coordinator.py). There's nothing to gain from polling more
# than a couple of times a day: every refresh logs in fresh and re-reads whole months, so
# twice a day catches newly settled data well within a day while keeping the load on the
# portal's login endpoint minimal. The user can override this in the integration's options
# (config_flow.MagnaOptionsFlow) - CONF_SCAN_INTERVAL holds a whole number of hours.
DEFAULT_SCAN_INTERVAL_HOURS = 12
DEFAULT_SCAN_INTERVAL = timedelta(hours=DEFAULT_SCAN_INTERVAL_HOURS)

CONF_SCAN_INTERVAL = "scan_interval"
SCAN_INTERVAL_HOURS_OPTIONS = (4, 6, 8, 12, 24)

# ajax/load.php request parameters (reverse-engineered from js/scripts.min.js + live traffic).
INTERVAL_DAY = 1
INTERVAL_MONTH = 3

GRANULARITY_HOUR = 2
GRANULARITY_DAY = 3
# The only granularity that makes chartType=lines ("KAPACITY" / peak-power) return true
# instantaneous kW peaks - anything coarser silently degrades "Maximum - vykon" into an
# hourly/daily *energy* average (unit flips from kW to kWh) instead of an actual power peak.
GRANULARITY_15MIN = 1

CHART_TYPE_STACKED = "stacked"  # 4T time-band energy view (what we use for consumption/production)
CHART_TYPE_LINES = "lines"  # power-over-time view (what "KAPACITY" / rezervovana-kapacita uses)

# data.typ: "0" = 4T Univerzal (variable time-band tariff), "1" = standard 1T/2T.
# The account this integration was built against is on 4T Univerzal (see
# packages/ems_savings_statistics.yaml), so we always ask for typ=0.
TARIFF_TYPE_4T = "0"

# iPortal's "Celkove naklady v 4T" figure is the commodity (silova elektrina) only - it never
# includes distribution. Distribution is a flat per-kWh charge, identical across all 4 time
# bands and for NT/VT alike, so it can be reconstructed from the plain "za mesiac" kWh total.
#
# Breakdown (EUR/kWh, without VAT; MAGNA ENERGIA 4T Univerzal invoice for 07/2026, recomputed
# 2026-08-20 - same source as packages/ems_savings_statistics.yaml):
#   distribucia bez strat 0.003962 + straty 0.007468 + systemove sluzby 0.010980
#   + prevadzkovanie systemu 0.014071 + jadrovy fond 0.003270 = 0.039751
# VAT 19 % is the reduced rate for household electricity per the invoice's accounting summary.
# If the cennik changes, this is the one number to update.
DISTRIBUTION_PRICE_EUR_KWH_NO_VAT = 0.039751
ELECTRICITY_VAT_RATE = 1.19
DISTRIBUTION_PRICE_EUR_KWH = round(
    DISTRIBUTION_PRICE_EUR_KWH_NO_VAT * ELECTRICITY_VAT_RATE, 6
)

# Fixed monthly items from the MAGNA ENERGIA invoices for 09/2026 and 10/2026 (EUR/month,
# without VAT; identical on both). They do not depend on consumption and the portal never
# reports them, so they are added to the month totals here. Billed for the whole month, so the
# month-to-date figure already contains the full amount (the way the supplier invoices it).
#   Mesacna sadzba za OM 1.50 + Cena za istic 25 A 9.405
#   + Poplatok za prevzatie zodpovednosti za odchylku (10 kWp * 0.38 EUR/kWp) 3.80
# If the cennik changes (or the breaker / installed kWp changes), update these.
FIXED_FEE_SUPPLY_POINT_EUR_NO_VAT = 1.5
FIXED_FEE_BREAKER_EUR_NO_VAT = 9.405
FIXED_FEE_IMBALANCE_EUR_NO_VAT = 3.8
FIXED_FEES_EUR_MONTH = round(
    (
        FIXED_FEE_SUPPLY_POINT_EUR_NO_VAT
        + FIXED_FEE_BREAKER_EUR_NO_VAT
        + FIXED_FEE_IMBALANCE_EUR_NO_VAT
    )
    * ELECTRICITY_VAT_RATE,
    2,
)

# Time-band series id -> our internal key. Verified directly from the portal's own JSON
# (data.options.series_names) and from the legend markup (data-set attributes) on /spotreba:
#   1 = "Rano / Vecer", 2 = "Dopoludnie", 3 = "Popoludnie", 4 = "Noc"
# These match the 4 bands documented in packages/ems_savings_statistics.yaml for the
# MAGNA ENERGIA 4T Univerzal tariff (noc 22:00-06:00, rano/vecer 06:00-09:00 + 19:00-22:00,
# dopoludnie 09:00-13:00, popoludnie 13:00-19:00).
BAND_SERIES_ID_TO_KEY = {
    "1": "rano_vecer",
    "2": "dopoludnie",
    "3": "popoludnie",
    "4": "noc",
}
BAND_KEYS: tuple[str, ...] = ("rano_vecer", "dopoludnie", "popoludnie", "noc")
BAND_LABELS_SK = {
    "rano_vecer": "Ráno / Večer",
    "dopoludnie": "Dopoludnie",
    "popoludnie": "Popoludnie",
    "noc": "Noc",
}

# The 3 "miesta" (delivery points) available on this account's "spotreba" page, identified by
# their dropdown index (data-value of .custom_select.miesto .option) - this index, NOT the EIC
# string shown in the UI, is what the "eic" POST parameter to ajax/load.php actually wants, so
# the account's real EIC codes are never needed here and aren't stored (they're personal
# metering-point identifiers). The eic_index values below are specific to the account this was
# built against; another account may order its delivery points differently.
#
# The day/month "stacked" (4T time-band) view is fetched for ALL THREE points - that's where
# even the plain totals come from - but not every point gets the full set of sensors:
#   band_sensors: expose the 4 individual time-band sensors (not just the total). Skipped for
#         pozicovna: the "borrowed electricity" it tracks is only meaningfully a single
#         returned-energy total, and per-band numbers there stay 0 all month until invoicing
#         (see the portal's own warning text for this option) - so a per-band breakdown would
#         mostly just be 4 empty sensors.
#   cost: whether the portal's own "Celkove naklady v 4T" EUR figure is meaningful for this
#         point (it is only ever "0.00 EUR" for vyroba/pozicovna - Magna doesn't cost out
#         production/returned energy the same way as consumption - so we don't expose it there).
#   peak_power: whether the "KAPACITY" (chartType=lines) view makes sense for this point.
#         Pozicovna (borrowed/returned electricity) has no meaningful "power" curve, so we
#         keep it to plain kWh totals only.
DELIVERY_POINTS: dict[str, dict] = {
    "spotreba": {
        "eic_index": 0,
        "band_sensors": True,
        "cost": True,
        "peak_power": True,
    },
    "vyroba": {
        "eic_index": 2,
        "band_sensors": True,
        "cost": False,
        "peak_power": True,
    },
    "pozicovna": {
        "eic_index": 1,
        "band_sensors": False,
        "cost": False,
        "peak_power": False,
    },
}

# Názvy zariadení a štatistík podľa jazyka HA (kľúče: odberné miesta a kľúče štatistík).
# Nie sú v translations/*.json: externé štatistiky preklad nepodporujú a pri zariadení by HA
# bez načítaného prekladu použila názov záznamu, v ktorom je prihlasovacie číslo.
_NAMES: dict[str, dict[str, str]] = {
    "sk": {
        "spotreba": "Spotreba (odber zo siete)",
        "vyroba": "Prebytok výroby",
        "pozicovna": "Požičovňa (vrátená elektrina)",
        "total": "spolu",
        "rano_vecer": "Ráno/Večer",
        "dopoludnie": "Dopoludnie",
        "popoludnie": "Popoludnie",
        "noc": "Noc",
    },
    "en": {
        "spotreba": "Consumption (grid import)",
        "vyroba": "Surplus production",
        "pozicovna": "Energy lending (returned electricity)",
        "total": "total",
        "rano_vecer": "Morning/Evening",
        "dopoludnie": "Late morning",
        "popoludnie": "Afternoon",
        "noc": "Night",
    },
}


def localized_names(language: str) -> dict[str, str]:
    """Vráti názvy v jazyku HA; pre nepodporovaný jazyk anglické."""
    return _NAMES.get(language, _NAMES["en"])
