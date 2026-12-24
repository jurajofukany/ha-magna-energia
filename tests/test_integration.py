"""Celá integrácia v skutočnej HA s recorderom proti falošnému portálu."""
from datetime import date, datetime, timedelta

import aiohttp
from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.components.recorder.statistics import (
    async_add_external_statistics,
    statistics_during_period,
)
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.components.diagnostics import (
    get_diagnostics_for_config_entry,
)
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
    do_adhoc_statistics,
)

from custom_components.magna import coordinator as coordinator_module
from custom_components.magna.const import DOMAIN

S = "sensor.magna_energia_spotreba_odber_zo_siete_"
NOW = "2026-12-23 12:00:00+00:00"
DAILY = {10: 15.0, 11: 43.0, 12: 50.0}  # kWh/deň: november a december presiahnu 1000


def fill(portal, last: date) -> None:
    """Naplní portál spotrebou od 1. 10. po posledný zúčtovaný deň."""
    day = date(2026, 10, 1)
    while day <= last:
        portal.days["0"][day] = DAILY.get(day.month, 40.0)
        day += timedelta(days=1)


async def start(hass, entry) -> None:
    """Spustí integráciu a počká na zápis do databázy."""
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    await async_wait_recording_done(hass)


async def read(hass, period, statistic_id="magna:spotreba_total"):
    """Prečíta štatistiku tak, ako ju čítajú grafy v HA."""
    result = await get_instance(hass).async_add_executor_job(
        statistics_during_period,
        hass,
        dt_util.utc_from_timestamp(0),
        None,
        {statistic_id},
        period,
        None,
        {"state", "sum", "change"},
    )
    return {
        dt_util.as_local(dt_util.utc_from_timestamp(r["start"])).date(): r
        for r in result.get(statistic_id, [])
    }


@pytest.fixture(autouse=True)
def frozen(request):
    """Testy začínajú v deň, keď sa chyby našli; "realtime" beží na skutočných hodinách."""
    if "realtime" in request.keywords:
        return None
    freezer = request.getfixturevalue("freezer")
    freezer.move_to(NOW)
    return freezer


async def test_sensors_over_thousand(magna_hass, portal, entry, caplog):
    """Bežiaci aj minulý mesiac nad 1000 kWh majú číselné senzory."""
    fill(portal, date(2026, 12, 22))
    await start(magna_hass, entry)
    states = magna_hass.states
    assert entry.state is ConfigEntryState.LOADED
    assert float(states.get(S + "spolu_mesiac").state) == 1100.0
    assert float(states.get(S + "spolu_minuly_mesiac").state) == 1290.0
    assert float(states.get(S + "distribucia_mesiac").state) == 52.03
    assert float(states.get(S + "naklady_spolu_s_distribuciou_mesiac").state) == 130.57
    assert states.get(S + "posledny_zuctovany_den").state == "2026-12-22"
    assert states.get(S + "spolu_mesiac").attributes["last_reset"] == "2026-12-01T00:00:00+01:00"
    # HA dovolí last_reset len pri TOTAL
    assert "last_reset" not in states.get(S + "spolu_posledny_den").attributes
    assert "last_reset" not in states.get(S + "maximalny_vykon_tento_mesiac").attributes
    bad = [s.entity_id for s in states.async_all("sensor") if s.state in ("unknown", "unavailable")]
    assert bad == []
    # len chyby Magny; zázemie HA hlási aj vlastné vzorové integrácie bez verzie
    errors = [r for r in caplog.records if r.levelname == "ERROR"]
    assert not [r for r in errors if "magna" in f"{r.name} {r.getMessage()}".lower()]


async def test_fresh_statistics_stay_stable(magna_hass, portal, entry):
    """Opakované sťahovanie nič nepripočítava a budúce dni nevznikajú."""
    fill(portal, date(2026, 12, 22))
    await start(magna_hass, entry)
    first = await read(magna_hass, "hour")
    for _ in range(4):
        await magna_hass.data[DOMAIN][entry.entry_id].async_refresh()
        await async_wait_recording_done(magna_hass)
    assert await read(magna_hass, "hour") == first
    assert max(first) == date(2026, 12, 22)
    months = await read(magna_hass, "month")
    assert months[date(2026, 11, 1)]["change"] == pytest.approx(1290)
    assert months[date(2026, 12, 1)]["change"] == pytest.approx(1100)
    night = await read(magna_hass, "month", "magna:spotreba_noc")
    assert night[date(2026, 12, 1)]["change"] == pytest.approx(440)


def corrupt(hass, today_last: date) -> None:
    """Zapíše históriu pokazenú verziou do v0.6.1: skoky 1. 10. a 1. 11., nuly od 11. 12."""
    rows, day, running = [], date(2026, 10, 1), 0.0
    while day <= date(2026, 12, 31):
        value = DAILY[day.month] if day <= today_last else 0.0
        running += value + {date(2026, 10, 1): 5000.0, date(2026, 11, 1): 30000.0}.get(day, 0)
        rows.append({"start": dt_util.start_of_local_day(day), "state": value, "sum": running})
        day += timedelta(days=1)
    async_add_external_statistics(
        hass,
        {
            "mean_type": StatisticMeanType.NONE,
            "has_sum": True,
            "name": "x",
            "source": DOMAIN,
            "statistic_id": "magna:spotreba_total",
            "unit_class": "energy",
            "unit_of_measurement": "kWh",
        },
        rows,
    )


@pytest.mark.parametrize("now", [NOW, "2027-01-15 12:00:00+00:00"])
async def test_repairs_corrupted_history(magna_hass, portal, entry, frozen, now):
    """História sa opraví celá, aj október mimo sťahovaného okna a aj po Novom roku."""
    frozen.move_to(now)
    last = dt_util.now().date() - timedelta(days=1)
    fill(portal, last)
    corrupt(magna_hass, date(2026, 12, 10))
    await async_wait_recording_done(magna_hass)
    before = await read(magna_hass, "month")
    assert before[date(2026, 11, 1)]["change"] > 30000  # východiskový stav je naozaj zlý

    await start(magna_hass, entry)
    months = await read(magna_hass, "month")
    assert months[date(2026, 10, 1)]["change"] == pytest.approx(31 * 15)
    assert months[date(2026, 11, 1)]["change"] == pytest.approx(1290)
    december = 22 if last.year == 2026 else 31
    assert months[date(2026, 12, 1)]["change"] == pytest.approx(december * 50)
    days = await read(magna_hass, "day")
    assert max(r["change"] for r in days.values()) == pytest.approx(50)
    assert min(r["change"] for r in days.values()) >= 0


async def test_late_settlement_shifts_following_days(magna_hass, portal, entry):
    """Spätná oprava dňa sa premietne do súčtu všetkých ďalších dní."""
    fill(portal, date(2026, 12, 22))
    await start(magna_hass, entry)
    before = await read(magna_hass, "hour")
    portal.days["0"][date(2026, 11, 20)] += 10
    await magna_hass.data[DOMAIN][entry.entry_id].async_refresh()
    await async_wait_recording_done(magna_hass)
    after = await read(magna_hass, "hour")
    assert after[date(2026, 11, 19)]["sum"] == before[date(2026, 11, 19)]["sum"]
    assert after[date(2026, 12, 22)]["sum"] == pytest.approx(before[date(2026, 12, 22)]["sum"] + 10)


async def test_month_rollover_is_not_negative(magna_hass, portal, entry, frozen):
    """Prelom mesiaca nevytvorí zápornú spotrebu v štatistike mesačného senzora."""
    frozen.move_to("2026-12-31 20:01:00+00:00")
    fill(portal, date(2026, 12, 30))
    await start(magna_hass, entry)
    coordinator = magna_hass.data[DOMAIN][entry.entry_id]
    entity = S + "spolu_mesiac"

    async def compile_at(when: str) -> None:
        """Vyráta 5-minútovú štatistiku od daného času."""
        await async_wait_recording_done(magna_hass)
        do_adhoc_statistics(magna_hass, start=datetime.fromisoformat(when))
        await async_wait_recording_done(magna_hass)

    await compile_at("2026-12-31T20:00:00+00:00")
    frozen.move_to("2027-01-02 08:01:00+00:00")
    portal.days["0"][date(2026, 12, 31)] = 50.0
    portal.days["0"][date(2027, 1, 1)] = 40.0
    await coordinator.async_refresh()
    assert float(magna_hass.states.get(entity).state) == 40.0
    await compile_at("2027-01-02T08:00:00+00:00")
    result = await get_instance(magna_hass).async_add_executor_job(
        statistics_during_period, magna_hass, dt_util.utc_from_timestamp(0), None,
        {entity}, "5minute", None, {"sum"},
    )
    sums = [r["sum"] for r in result[entity]]
    assert sums[-1] - sums[0] == pytest.approx(40)


@pytest.mark.realtime  # zmrazené hodiny by zastavili aj meranie timeoutu
async def test_slow_point_does_not_kill_others(magna_hass, portal, entry, monkeypatch):
    """Timeout jedného odberného miesta a špičky nechá ostatné dáta žiť."""
    portal.days["0"][dt_util.now().date()] = 1100.0
    portal.slow = {("2", "stacked"), ("0", "lines")}
    monkeypatch.setattr(coordinator_module, "REQUEST_TIMEOUT", aiohttp.ClientTimeout(total=0.3))
    await start(magna_hass, entry)
    assert float(magna_hass.states.get(S + "spolu_mesiac").state) == 1100.0
    assert magna_hass.states.get(S + "maximalny_vykon_tento_mesiac").state == "unknown"
    assert magna_hass.states.get("sensor.magna_energia_prebytok_vyroby_spolu_mesiac").state == "unavailable"


async def test_html_maintenance_page(magna_hass, portal, entry):
    """Portál v údržbe (HTML) znamená opakovanie, nie žiadosť o heslo."""
    portal.html_eics = {"0", "1", "2"}
    await start(magna_hass, entry)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert not magna_hass.config_entries.flow.async_progress()


async def test_login_rejection_threshold(magna_hass, portal, entry):
    """Heslo sa pýta až po treťom odmietnutí po sebe, aj keď ide o štart HA."""
    fill(portal, date(2026, 12, 22))
    portal.reject_logins = 99
    for attempt in (1, 2, 3):
        if attempt == 1:
            await magna_hass.config_entries.async_setup(entry.entry_id)
        else:
            await magna_hass.config_entries.async_reload(entry.entry_id)
        await magna_hass.async_block_till_done()
        flows = magna_hass.config_entries.flow.async_progress()
        assert len(flows) == (1 if attempt == 3 else 0)
    assert flows[0]["context"]["source"] == "reauth"
    assert entry.state is ConfigEntryState.SETUP_ERROR


async def test_login_counter_resets_after_success(magna_hass, portal, entry):
    """Ojedinelé odmietnutia sa nesčítavajú cez úspešné prihlásenie."""
    fill(portal, date(2026, 12, 22))
    await start(magna_hass, entry)
    coordinator = magna_hass.data[DOMAIN][entry.entry_id]
    for _ in range(3):
        portal.reject_logins = 2
        for expected in (False, False, True):
            await coordinator.async_refresh()
            assert coordinator.last_update_success is expected
    await magna_hass.async_block_till_done()
    assert not magna_hass.config_entries.flow.async_progress()


async def test_orphan_removed_others_kept(magna_hass, portal, entry):
    """Zmaže sa len zaniknutý senzor denných nákladov."""
    fill(portal, date(2026, 12, 22))
    registry = er.async_get(magna_hass)
    orphan = registry.async_get_or_create(
        "sensor", DOMAIN, f"{entry.entry_id}_spotreba_day_cost", config_entry=entry
    )
    other = registry.async_get_or_create("sensor", "iny", "spotreba_day_cost")
    await start(magna_hass, entry)
    assert registry.async_get(orphan.entity_id) is None
    assert registry.async_get(other.entity_id) is not None


async def test_unload_and_diagnostics(magna_hass, portal, entry, hass_client):
    """Diagnostika neobsahuje prihlasovacie údaje a entry sa dá odobrať."""
    fill(portal, date(2026, 12, 22))
    await start(magna_hass, entry)
    diagnostics = await get_diagnostics_for_config_entry(magna_hass, hass_client, entry)
    assert "tajne" not in str(diagnostics)
    assert diagnostics["coordinator_data"]["spotreba"]["month"]["total_kwh"] == 1100.0
    assert await magna_hass.config_entries.async_unload(entry.entry_id)
