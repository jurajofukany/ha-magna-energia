"""Preklady: úplnosť oboch jazykov a anglické názvy v skutočnej HA."""
from datetime import date
import json
from pathlib import Path
import re

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import list_statistic_ids
import pytest
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.magna.const import DELIVERY_POINTS, localized_names
from custom_components.magna.sensor import _band_and_total_descriptions

ROOT = Path(__file__).parents[1]
TRANSLATIONS = ROOT / "custom_components/magna/translations"


def paths(node, prefix=""):
    """Vráti množinu ciest ku všetkým textom v preklade."""
    if not isinstance(node, dict):
        return {prefix}
    return set().union(*(paths(v, f"{prefix}/{k}") for k, v in node.items()))


@pytest.mark.parametrize("language", ["sk", "en"])
def test_every_sensor_and_device_is_translated(language):
    """Každý senzor a zariadenie má názov a žiadny preklad neprebýva."""
    data = json.loads((TRANSLATIONS / f"{language}.json").read_text())
    keys = {
        d.translation_key
        for point in DELIVERY_POINTS.values()
        for d in _band_and_total_descriptions(point)
    }
    assert set(data["entity"]["sensor"]) == keys
    assert set(DELIVERY_POINTS) < set(localized_names(language))


def test_languages_have_same_keys():
    """Slovenčina a angličtina majú rovnaké kľúče; strings.json je anglická predloha."""
    slovak = json.loads((TRANSLATIONS / "sk.json").read_text())
    english = json.loads((TRANSLATIONS / "en.json").read_text())
    assert paths(slovak) == paths(english)
    assert json.loads((TRANSLATIONS.parent / "strings.json").read_text()) == english


@pytest.mark.parametrize(
    ("language", "dashboard", "name", "statistic"),
    [
        ("sk", "lovelace_magna_energia.yaml", "Spolu (mesiac)", "Magna Spotreba (odber zo siete) – spolu"),
        ("en", "lovelace_magna_energia_en.yaml", "Total (month)", "Magna Consumption (grid import) – total"),
    ],
)
async def test_dashboard_matches_fresh_install(
    magna_hass, portal, entry, freezer, language, dashboard, name, statistic
):
    """Všetky entity a štatistiky z dashboardu po čistej inštalácii naozaj existujú."""
    freezer.move_to("2026-12-23 12:00:00+00:00")
    magna_hass.config.language = language
    for eic in "012":
        portal.days[eic][date(2026, 12, 22)] = 5.0
    await magna_hass.config_entries.async_setup(entry.entry_id)
    await magna_hass.async_block_till_done()
    await async_wait_recording_done(magna_hass)

    text = (ROOT / dashboard).read_text()
    wanted = set(re.findall(r"entity: (sensor\.\S+)", text))
    assert len(wanted) > 30
    assert {e for e in wanted if magna_hass.states.get(e) is None} == set()
    assert any(s.name.endswith(name) for s in magna_hass.states.async_all("sensor"))

    stats = await get_instance(magna_hass).async_add_executor_job(
        list_statistic_ids, magna_hass
    )
    names = {s["statistic_id"]: s["name"] for s in stats}
    assert set(re.findall(r"entity: (magna:\S+)", text)) <= set(names)
    assert names["magna:spotreba_total"] == statistic
