"""Push Magna Energia's per-day totals into Home Assistant long-term statistics.

iPortal only exposes settled totals, and a given day's real values land several days late,
so a live "today" sensor is always ~0. The month view, however,
already returns a per-day, per-band breakdown in its ``data_sets``. We turn that into one
external statistic per delivery point and 4T band (plus a total) and import it with each
day's real timestamp.

The whole month - plus the previous one - is compared with the stored history on every
coordinator refresh. The running sum is always recomputed here from the per-day values (HA does
not do that for us) and only the days that changed are written.

External statistic ids are ``magna:<point>_<key>`` (e.g. ``magna:spotreba_total``,
``magna:vyroba_noc``); they show up under Developer Tools -> Statistics, in the Statistics
Graph card, and can be added to the Energy dashboard.
"""
from __future__ import annotations

from datetime import timedelta
import logging

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.models import (
    StatisticData,
    StatisticMeanType,
    StatisticMetaData,
)
from homeassistant.components.recorder.statistics import (
    async_add_external_statistics,
    statistics_during_period,
)
from homeassistant.const import UnitOfEnergy
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .const import BAND_KEYS, BAND_SERIES_ID_TO_KEY, DELIVERY_POINTS, DOMAIN, localized_names

_LOGGER = logging.getLogger(__name__)


def parse_daily_bands(month_payload: dict) -> dict[str, dict[str, float]]:
    """Month ``data_sets`` -> ``{"YYYY-MM-DD": {"rano_vecer": kWh, ..., "total": kWh}}``.

    Each of the 4 series carries ``nazov`` = band id ("1".."4", see BAND_SERIES_ID_TO_KEY)
    and ``data`` = ``[[day_of_month, kWh], ...]``. The calendar month comes from
    ``params.dateFrom``.
    """
    data = month_payload.get("data") or {}
    params = month_payload.get("params") or {}
    first = dt_util.parse_date(params.get("dateFrom") or "")
    if first is None:
        return {}
    month_start = first.replace(day=1)

    per_day: dict[str, dict[str, float]] = {}
    for series in data.get("data_sets") or []:
        band_key = BAND_SERIES_ID_TO_KEY.get(str(series.get("nazov")))
        if band_key is None:
            continue
        for pair in series.get("data") or []:
            try:
                day_num = int(pair[0])
                value = float(pair[1])
            except (TypeError, ValueError, IndexError):
                continue
            day = month_start + timedelta(days=day_num - 1)
            if day.month != month_start.month:
                continue  # day index ran past the end of the month
            slot = per_day.setdefault(day.isoformat(), {key: 0.0 for key in BAND_KEYS})
            slot[band_key] = value

    for slot in per_day.values():
        slot["total"] = round(sum(slot[key] for key in BAND_KEYS), 3)
    return per_day


def combined_daily_bands(payloads: list[dict]) -> dict[str, dict[str, float]]:
    """Merge several month payloads (e.g. this month + last month) into one per-day map."""
    per_day: dict[str, dict[str, float]] = {}
    for payload in payloads:
        per_day.update(parse_daily_bands(payload))
    return per_day


def last_settled_iso(*per_days: dict[str, dict[str, float]]) -> str | None:
    """Latest ISO date carrying any non-zero total across the given per-day maps.

    The portal fills a day in days-to-weeks late, so this - not a fixed offset - is what
    "the last day we actually have data for" means in practice.
    """
    candidates = [
        iso
        for per_day in per_days
        for iso, slot in per_day.items()
        if slot.get("total", 0.0) > 0
    ]
    return max(candidates) if candidates else None


async def _stored_days(
    hass: HomeAssistant, statistic_id: str
) -> dict[str, tuple[float, float | None]]:
    """Načíta všetky uložené dni štatistiky ako ``{"YYYY-MM-DD": (kWh za deň, súčet)}``.

    Perióda musí byť "hour": vracia riadky tak, ako sú uložené (my píšeme jeden na deň).
    Pri "month" HA zaokrúhli koniec obdobia na koniec mesiaca - presne tým do v0.6.1 vznikalo
    opakované pripočítavanie predošlého mesiaca.
    """
    result = await get_instance(hass).async_add_executor_job(
        statistics_during_period,
        hass,
        dt_util.utc_from_timestamp(0),
        None,
        {statistic_id},
        "hour",
        # Jednotka natvrdo, aby prepnutie zobrazenia napr. na MWh nezmenilo načítané čísla.
        {"energy": UnitOfEnergy.KILO_WATT_HOUR},
        {"state", "sum"},
    )
    return {
        dt_util.as_local(dt_util.utc_from_timestamp(row["start"])).date().isoformat(): (
            row.get("state") or 0.0,
            row.get("sum"),
        )
        for row in result.get(statistic_id) or []
    }


def build_statistics(
    stored: dict[str, tuple[float, float | None]],
    fresh: dict[str, float],
    settled_iso: str | None,
) -> list[StatisticData]:
    """Zlúči uložené a čerstvé dni a vráti riadky, ktoré treba zapísať.

    Súčet sa počíta vždy od prvého dňa z denných hodnôt, nie z uloženého súčtu. Tým sa sama
    opraví aj história pokazená verziami do v0.6.1, lebo denné hodnoty v nej ostali správne.

    Nezúčtované (budúce) dni sa nezakladajú. Ak už v databáze sú zo staršej verzie, ostanú,
    ale s prepočítaným súčtom - inak by na nich vznikol skok.
    """
    days = {iso: state for iso, (state, _) in stored.items()}
    for iso, value in fresh.items():
        if iso in stored or (settled_iso is not None and iso <= settled_iso):
            days[iso] = value

    running = 0.0
    rows: list[StatisticData] = []
    for iso in sorted(days):
        running = round(running + days[iso], 3)
        # Nezmenené riadky sa preskočia, aby sa pri každom cykle neprepisovala celá história.
        if stored.get(iso) == (days[iso], running):
            continue
        rows.append(
            StatisticData(
                start=dt_util.start_of_local_day(dt_util.parse_date(iso)),
                state=days[iso],
                sum=running,
            )
        )
    return rows


async def async_import_daily_statistics(
    hass: HomeAssistant,
    daily: dict[str, dict[str, dict[str, float]]],
    settled_iso: str | None,
) -> None:
    """Import per-day statistics for every delivery point.

    ``daily`` je ``{odberné miesto: výstup combined_daily_bands()}``.
    """
    names = localized_names(hass.config.language)
    for point_key, per_day in daily.items():
        point = DELIVERY_POINTS.get(point_key)
        if point is None or not per_day:
            continue

        stat_keys = ("total", *BAND_KEYS) if point["band_sensors"] else ("total",)
        for stat_key in stat_keys:
            statistic_id = f"{DOMAIN}:{point_key}_{stat_key}"
            # mean_type a unit_class sú od HA 2026.12 povinné, bez nich import padne.
            metadata = StatisticMetaData(
                mean_type=StatisticMeanType.NONE,
                has_sum=True,
                name=f"Magna {names[point_key]} – {names[stat_key]}",
                source=DOMAIN,
                statistic_id=statistic_id,
                unit_class="energy",
                unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
            )
            stats = build_statistics(
                await _stored_days(hass, statistic_id),
                {iso: slot.get(stat_key, 0.0) for iso, slot in per_day.items()},
                settled_iso,
            )
            if not stats:
                continue
            async_add_external_statistics(hass, metadata, stats)
            _LOGGER.debug(
                "Magna štatistiky: %d dní zapísaných pre %s", len(stats), statistic_id
            )
