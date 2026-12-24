"""Data fetching for the Magna Energia iPortal integration.

Unlike ZSD's diportal (see custom_components/diportal/), the Magna Energia customer portal
(iportal.magna-energia.sk) has a plain username/password login with NO captcha and no CSRF
token - so this integration logs in for itself on every refresh instead of importing a
session captured externally. A fresh aiohttp session (with its own cookie jar) is opened,
used for one login + a handful of ajax/load.php calls, and closed again at the end of each
coordinator refresh; nothing is persisted across polls.

Reverse-engineered endpoints (see js/scripts.min.js served by the portal, and live traffic
captured while logged in):
  - POST /ajax/login.php   {login, heslo}                 -> {"err": false, "text": "Login ok"}
  - POST /ajax/load.php    {chartType, date, interval,
                            typ, eic, granularity,
                            poradie[], force}              -> JSON with data_sets + text_sumar

/ajax/load.php's response content-type header is (incorrectly) "text/html" even though the
body is JSON, so we always parse the raw text ourselves rather than relying on aiohttp's
content-type sniffing.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from html import unescape
import json
import logging
import re
from typing import Any

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .const import (
    BAND_KEYS,
    BAND_LABELS_SK,
    CHART_TYPE_LINES,
    CHART_TYPE_STACKED,
    DEFAULT_SCAN_INTERVAL,
    DELIVERY_POINTS,
    DISTRIBUTION_PRICE_EUR_KWH,
    ELECTRICITY_VAT_RATE,
    FIXED_FEES_EUR_MONTH,
    DOMAIN,
    EP_LOAD,
    EP_LOGIN,
    GRANULARITY_15MIN,
    GRANULARITY_DAY,
    INTERVAL_MONTH,
    PORTAL_BASE_URL,
    TARIFF_TYPE_4T,
)
from .statistics import (
    async_import_daily_statistics,
    combined_daily_bands,
    last_settled_iso,
)

_LOGGER = logging.getLogger(__name__)

# Koľko odmietnutí prihlásenia po sebe sa ešte berie ako možný výpadok portálu. Portál hlási
# výpadok aj zlé heslo rovnako ({"err": true}), takže až opakované odmietnutie znamená heslo.
MAX_LOGIN_REJECTS = 3
# Po odmietnutí sa nečaká celý interval (12 h), inak by výzva na nové heslo prišla až o deň.
LOGIN_RETRY_SECONDS = 15 * 60
# Počítadlo odmietnutí je v hass.data mimo koordinátora: pri štarte HA sa pri každom pokuse
# vytvára nový koordinátor a počítadlo v ňom by sa vždy vynulovalo.
DATA_LOGIN_REJECTS = f"{DOMAIN}_login_rejects"

REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=30)

STATIC_HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "sk-SK,sk;q=0.9,en;q=0.8",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Referer": f"{PORTAL_BASE_URL}/",
    "Origin": PORTAL_BASE_URL,
    "X-Requested-With": "XMLHttpRequest",
}

_SUMAR_ROW_RE = re.compile(r"<td>([^<]+)</td>\s*<td class='num'>([^<]+)</td>")
# Číslo smie obsahovať medzery: portál od 1000 vyššie oddeľuje tisíce ("1 234.56 kWh").
# \s pokrýva aj pevnú (U+00A0) a úzku pevnú medzeru (U+202F).
_SUMAR_VALUE_RE = re.compile(r"^(-?\d[\d.,\s]*?)\s*(MWh|kWh|MW|kW|EUR|€)$")
# Senzory majú pevné jednotky kWh/kW, preto sa väčšie jednotky prepočítajú.
_UNIT_FACTORS = {"MWh": 1000.0, "MW": 1000.0}


class MagnaAuthError(Exception):
    """Login was rejected (bad username/password)."""


class MagnaConnectionError(Exception):
    """Network error, or the portal returned something we didn't expect."""


async def _async_post(session: aiohttp.ClientSession, path: str, form: aiohttp.FormData) -> dict:
    """POST to one of Magna's ajax/*.php endpoints and parse the JSON body.

    The endpoints always answer 200 with a JSON body, even for auth/validation errors -
    the "text/html" content-type header they send is misleading and ignored here.
    """
    url = f"{PORTAL_BASE_URL}{path}"
    try:
        async with session.post(url, data=form, timeout=REQUEST_TIMEOUT) as resp:
            resp.raise_for_status()
            raw = await resp.text()
    except (aiohttp.ClientError, TimeoutError) as err:
        # Celkový timeout aiohttp je holý TimeoutError, nie ClientError. Bez neho by jedno
        # pomalé odberné miesto zhodilo celú aktualizáciu.
        raise MagnaConnectionError(f"Nepodarilo sa spojiť s portálom Magna Energia ({path}): {err}") from err

    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as err:
        raise MagnaConnectionError(
            f"Neočakávaná odpoveď portálu ({path}): {raw[:200]!r}"
        ) from err
    if not isinstance(payload, dict):
        raise MagnaConnectionError(f"Neočakávaná odpoveď portálu ({path}): {raw[:200]!r}")
    return payload


async def async_login(session: aiohttp.ClientSession, username: str, password: str) -> None:
    """Log in; raises MagnaAuthError for bad credentials, MagnaConnectionError otherwise."""
    form = aiohttp.FormData()
    form.add_field("login", username)
    form.add_field("heslo", password)

    payload = await _async_post(session, EP_LOGIN, form)
    if payload.get("err"):
        raise MagnaAuthError(payload.get("text") or "Prihlásenie zlyhalo")


async def async_load(
    session: aiohttp.ClientSession,
    eic_index: int,
    interval: int,
    granularity: int,
    chart_type: str,
    date_str: str,
) -> dict:
    """Call ajax/load.php for one delivery point / period / view combination."""
    form = aiohttp.FormData()
    form.add_field("chartType", chart_type)
    form.add_field("date", date_str)
    form.add_field("interval", str(interval))
    form.add_field("typ", TARIFF_TYPE_4T)
    form.add_field("eic", str(eic_index))
    # Band display order - doesn't change the data, but the portal expects the field.
    for series_id in ("4", "3", "2", "1"):
        form.add_field("poradie[]", series_id)
    form.add_field("force", "0")
    form.add_field("granularity", str(granularity))

    payload = await _async_post(session, EP_LOAD, form)
    if payload.get("err"):
        # We always log in immediately before calling this, so an auth-shaped error here would
        # be unusual - most likely a transient portal-side issue - but surface it either way.
        raise MagnaConnectionError(f"Portál vrátil chybu pre ajax/load.php: {payload.get('text')}")
    return payload


def _parse_number(raw: str) -> float:
    """Prevedie číslo s ľubovoľným oddeľovačom tisícov na float.

    Pri zmiešanom zápise je desatinný ten oddeľovač, ktorý je posledný ("1,234.56" aj
    "1.234,56"). Jediný oddeľovač sa berie ako desatinný, opakovaný ako oddeľovač tisícov.
    """
    number = re.sub(r"\s", "", raw)
    last = max(number.rfind("."), number.rfind(","))
    if last < 0:
        return float(number)
    decimal = number[last]
    other = "," if decimal == "." else "."
    number = number.replace(other, "")
    if number.count(decimal) > 1:
        return float(number.replace(decimal, ""))
    return float(number.replace(decimal, "."))


def _parse_sumar_value(raw: str) -> float | str:
    """Parse one 'text_sumar' cell, e.g. '1 234.56 kWh' -> 1234.56; dates stay unchanged."""
    raw = unescape(raw).strip()  # medzera môže prísť aj ako &nbsp;
    match = _SUMAR_VALUE_RE.match(raw)
    if not match:
        return raw
    try:
        value = _parse_number(match.group(1))
    except ValueError:
        return raw
    return round(value * _UNIT_FACTORS.get(match.group(2), 1.0), 6)


def _numeric(summary: dict[str, float | str], label: str) -> float | None:
    """Vráti číslo zo súhrnu, alebo None, ak chýba či má neznámy formát.

    Text sa do číselného senzora nesmie dostať: HA by zápis odmietla výnimkou a senzor by
    ticho zamrzol na starej hodnote. "unknown" s varovaním v logu je čitateľnejšia porucha.
    """
    value = summary.get(label)
    if value is None or isinstance(value, float):
        return value
    _LOGGER.warning("Neznámy formát hodnoty z portálu pre „%s“: %r", label, value)
    return None


def parse_text_sumar(html: str) -> dict[str, float | str]:
    """Parse the small 'text_sumar' HTML summary table the portal embeds in every load.php reply."""
    return {label.strip(): _parse_sumar_value(value) for label, value in _SUMAR_ROW_RE.findall(html)}


def compute_band_metrics(payload: dict, period_label_sk: str) -> dict[str, Any]:
    """Extract per-band + total kWh (and, if present, EUR cost) for one day/month reply.

    period_label_sk is "deň" or "mesiac" - it's how the portal's own summary table labels
    the row, e.g. "Celková spotreba za deň" / "Celková spotreba za mesiac".
    """
    summary = parse_text_sumar(payload.get("text_sumar") or "")
    params = payload.get("params") or {}

    metrics: dict[str, Any] = {
        "date_from": params.get("dateFrom"),
        "date_to": params.get("dateTo"),
        "total_kwh": _numeric(summary, f"Celková spotreba za {period_label_sk}"),
        "total_eur": _numeric(summary, f"Celkové náklady v 4T za {period_label_sk}"),
    }

    # The portal's total_eur is commodity only AND WITHOUT VAT (checked against the
    # invoices). Distribution is
    # computed WITH VAT, so the commodity has to be brought to the same basis before summing -
    # otherwise the grand total mixes VAT bases and comes out ~5 EUR/month too low.
    # Only ever surfaced as sensors for the "spotreba" point (DELIVERY_POINTS[...]['cost']);
    # computed here for every point but harmless where total_eur is absent.
    total_kwh = metrics["total_kwh"]
    if isinstance(total_kwh, (int, float)):
        distribution_eur = round(total_kwh * DISTRIBUTION_PRICE_EUR_KWH, 2)
        metrics["distribution_eur"] = distribution_eur
        total_eur = metrics["total_eur"]
        if isinstance(total_eur, (int, float)):
            commodity_with_vat = round(total_eur * ELECTRICITY_VAT_RATE, 2)
            metrics["commodity_with_vat_eur"] = commodity_with_vat
            total_with_distribution = round(commodity_with_vat + distribution_eur, 2)
            metrics["total_with_distribution_eur"] = total_with_distribution
            # Fixed monthly items exist only for a whole month, not for a single day.
            if period_label_sk == "mesiac":
                metrics["fixed_fees_eur"] = FIXED_FEES_EUR_MONTH
                metrics["total_with_fixed_eur"] = round(
                    total_with_distribution + FIXED_FEES_EUR_MONTH, 2
                )

    for band_key, band_label in BAND_LABELS_SK.items():
        metrics[f"{band_key}_kwh"] = _numeric(summary, band_label)
    return metrics


def compute_peak_power_metrics(payload: dict) -> dict[str, Any]:
    """Extract the 'KAPACITY' view's peak-power figure + when it happened."""
    summary = parse_text_sumar(payload.get("text_sumar") or "")
    max_at_raw = summary.get("Maximum - dátum")
    max_at: datetime | None = None
    if isinstance(max_at_raw, str):
        try:
            naive = datetime.strptime(max_at_raw, "%d.%m.%Y %H:%M")
        except ValueError:
            naive = None
        if naive is not None:
            # The portal returns this as a plain local timestamp with no timezone info.
            # SensorDeviceClass.TIMESTAMP requires a tz-aware datetime, so attach HA's
            # configured local timezone (the best available assumption for a Slovak portal).
            max_at = naive.replace(tzinfo=dt_util.DEFAULT_TIME_ZONE)
    return {
        "max_power_kw": _numeric(summary, "Maximum - výkon"),
        "max_power_at": max_at,
    }


class MagnaCoordinator(DataUpdateCoordinator[dict[str, dict]]):
    """Logs in and fetches day/month (and, where applicable, peak-power) metrics per point."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        update_interval: timedelta = DEFAULT_SCAN_INTERVAL,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=update_interval,
        )
        self._username = entry.data[CONF_USERNAME]
        self._password = entry.data[CONF_PASSWORD]

    async def _async_login(self, session: aiohttp.ClientSession) -> None:
        """Prihlási sa; o nové heslo požiada až po MAX_LOGIN_REJECTS odmietnutiach po sebe."""
        rejects: dict[str, int] = self.hass.data.setdefault(DATA_LOGIN_REJECTS, {})
        entry_id = self.config_entry.entry_id
        try:
            await async_login(session, self._username, self._password)
        except MagnaAuthError as err:
            rejects[entry_id] = rejects.get(entry_id, 0) + 1
            message = f"Prihlásenie do Magna Energia iPortal zlyhalo: {err}"
            if rejects[entry_id] >= MAX_LOGIN_REJECTS:
                rejects.pop(entry_id)
                raise ConfigEntryAuthFailed(message) from err
            raise UpdateFailed(message, retry_after=LOGIN_RETRY_SECONDS) from err
        except MagnaConnectionError as err:
            raise UpdateFailed(str(err)) from err
        rejects.pop(entry_id, None)

    async def _async_update_data(self) -> dict[str, dict]:
        # We no longer read "today minus a fixed lag" - the portal settles a day days-to-weeks
        # late, so instead we fetch the whole month and pick the most recent day that actually
        # has data (see the "Posledný zúčtovaný deň" block below). date_str just anchors which
        # calendar month the month view returns.
        # Dátum podľa časového pásma HA, nie procesu - inak by okolo polnoci na prelome
        # mesiaca mohol prísť zlý mesiac.
        today = dt_util.now().date()
        date_str = today.isoformat()
        prev_month_date = (today.replace(day=1) - timedelta(days=1)).isoformat()

        async with aiohttp.ClientSession(
            headers=STATIC_HEADERS, cookie_jar=aiohttp.CookieJar()
        ) as session:
            await self._async_login(session)

            results: dict[str, dict] = {}
            month_payloads: dict[str, list[dict]] = {}
            for point_key, point in DELIVERY_POINTS.items():
                try:
                    metrics: dict[str, Any] = {}

                    # The stacked (4T time-band) month view is the source of everything: the
                    # plain "za mesiac" totals (from its text_sumar) and the per-day, per-band
                    # kWh breakdown (from its data_sets - used both for "Posledný zúčtovaný
                    # deň" below and for the long-term statistics import).
                    month_payload = await async_load(
                        session,
                        point["eic_index"],
                        INTERVAL_MONTH,
                        GRANULARITY_DAY,
                        CHART_TYPE_STACKED,
                        date_str,
                    )
                    metrics["month"] = compute_band_metrics(month_payload, "mesiac")
                    month_payloads[point_key] = [month_payload]
                    results[point_key] = metrics
                except MagnaConnectionError as err:
                    _LOGGER.warning("Nepodarilo sa načítať dáta pre %s: %s", point_key, err)
                    continue

                # Špička má vlastný try: jej výpadok nesmie zahodiť už načítané kWh a náklady.
                if point["peak_power"]:
                    try:
                        peak_payload = await async_load(
                            session,
                            point["eic_index"],
                            INTERVAL_MONTH,
                            GRANULARITY_15MIN,
                            CHART_TYPE_LINES,
                            date_str,
                        )
                        metrics["peak"] = compute_peak_power_metrics(peak_payload)
                    except MagnaConnectionError as err:
                        _LOGGER.warning(
                            "Nepodarilo sa načítať špičkový výkon pre %s: %s", point_key, err
                        )

            # Also pull the previous calendar month: late settlement across the month boundary
            # still lands in statistics, and in the first days of a month it's where the most
            # recent settled day actually is.
            for point_key in list(month_payloads):
                try:
                    prev_payload = await async_load(
                        session,
                        DELIVERY_POINTS[point_key]["eic_index"],
                        INTERVAL_MONTH,
                        GRANULARITY_DAY,
                        CHART_TYPE_STACKED,
                        prev_month_date,
                    )
                except MagnaConnectionError as err:
                    _LOGGER.debug("Predošlý mesiac pre %s sa nenačítal: %s", point_key, err)
                    continue
                month_payloads[point_key].append(prev_payload)
                # The previous calendar month is already closed, so unlike "month" (still
                # month-to-date and still being settled) this is a stable figure worth a
                # sensor of its own - including the portal's own last-month EUR cost.
                if point_key in results:
                    results[point_key]["prev_month"] = compute_band_metrics(
                        prev_payload, "mesiac"
                    )

            # "Posledný zúčtovaný deň": newest day with real data across spotreba+vyroba (the
            # points that see traffic every real day). Each point then reports that day's
            # figures - pozicovna legitimately stays 0 until invoicing.
            daily = {
                pk: combined_daily_bands(payloads)
                for pk, payloads in month_payloads.items()
            }
            settled_iso = last_settled_iso(
                daily.get("spotreba", {}), daily.get("vyroba", {})
            )
            for point_key, metrics in results.items():
                slot = daily.get(point_key, {}).get(settled_iso or "", {})
                metrics["day"] = {
                    # kept as an ISO string so coordinator.data stays JSON-clean for
                    # diagnostics; the DATE sensor parses it back to a date.
                    "date_from": settled_iso,
                    "date_to": settled_iso,
                    "settled_date": settled_iso,
                    "total_kwh": slot.get("total"),
                    **{f"{band}_kwh": slot.get(band) for band in BAND_KEYS},
                }

        if not results:
            raise UpdateFailed("Nepodarilo sa načítať žiadne dáta z portálu Magna Energia")

        # Best-effort: a statistics failure must never fail the coordinator refresh, the
        # live sensors are the primary product.
        try:
            await async_import_daily_statistics(self.hass, daily, settled_iso)
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Import dlhodobých štatistík Magna zlyhal")

        return results
