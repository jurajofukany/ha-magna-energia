"""Spoločné fixtures: falošný portál na localhoste a integrácia v skutočnej HA."""
from __future__ import annotations

import asyncio
import calendar
from collections import defaultdict
from datetime import date
import json

from aiohttp import web
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.magna import coordinator as coordinator_module
from custom_components.magna.const import DOMAIN

BANDS = {"1": "Ráno / Večer", "2": "Dopoludnie", "3": "Popoludnie", "4": "Noc"}
# Podiel pásiem na dennej spotrebe; na presných číslach nezáleží, len musia dať spolu 1.
SHARES = {"1": 0.1, "2": 0.2, "3": 0.3, "4": 0.4}


def fmt(value: float) -> str:
    """Naformátuje číslo ako portál: medzera medzi tisícmi, bodka pred desatinami."""
    return f"{value:,.2f}".replace(",", " ")


class FakePortal:
    """Napodobňuje login.php a load.php; poruchy sa zapínajú atribútmi."""

    def __init__(self) -> None:
        # {eic_index: {dátum: kWh}}; dni bez záznamu portál vracia ako 0, aj budúce
        self.days: dict[str, dict[date, float]] = defaultdict(dict)
        self.reject_logins = 0
        self.slow: set[tuple[str, str]] = set()  # (eic, chartType), ktoré neodpovedia včas
        self.html_eics: set[str] = set()  # odberné miesta, ktoré vrátia HTML namiesto JSON
        self.logins = 0

    async def login(self, request: web.Request) -> web.Response:
        """Odmietne prvých reject_logins pokusov, potom nastaví session cookie."""
        self.logins += 1
        form = await request.post()
        if self.reject_logins > 0 or form["heslo"] != "tajne":
            self.reject_logins = max(0, self.reject_logins - 1)
            return web.Response(text=json.dumps({"err": True, "text": "Odmietnuté"}))
        response = web.Response(text=json.dumps({"err": False, "text": "Login ok"}))
        response.set_cookie("sid", "x")
        return response

    async def load(self, request: web.Request) -> web.Response:
        """Vráti mesačný pohľad alebo špičkový výkon."""
        form = await request.post()
        eic, chart = form["eic"], form["chartType"]
        if request.cookies.get("sid") != "x":
            return web.Response(text=json.dumps({"err": True, "text": "neprihlásený"}))
        if (eic, chart) in self.slow:
            await asyncio.sleep(1)
        if eic in self.html_eics:
            return web.Response(text="<html>Údržba</html>")
        day = date.fromisoformat(form["date"])
        count = calendar.monthrange(day.year, day.month)[1]
        month = [day.replace(day=n) for n in range(1, count + 1)]
        if chart == "lines":
            rows = {"Maximum - výkon": "8.40 kW", "Maximum - dátum": "12.12.2026 18:15"}
            sets = []
        else:
            values = [self.days[eic].get(d, 0.0) for d in month]
            total = sum(values)
            rows = {
                "Celková spotreba za mesiac": f"{fmt(total)} kWh",
                "Celkové náklady v 4T za mesiac": f"{fmt(total * 0.06)} EUR",
                **{BANDS[b]: f"{fmt(total * SHARES[b])} kWh" for b in BANDS},
            }
            sets = [
                {"nazov": b, "data": [[d.day, round(v * SHARES[b], 3)] for d, v in zip(month, values)]}
                for b in BANDS
            ]
        html = "".join(f"<tr><td>{k}</td> <td class='num'>{v}</td></tr>" for k, v in rows.items())
        return web.Response(
            text=json.dumps(
                {
                    "err": False,
                    "params": {"dateFrom": month[0].isoformat(), "dateTo": month[-1].isoformat()},
                    "data": {"data_sets": sets},
                    "text_sumar": f"<table>{html}</table>",
                }
            )
        )


@pytest.fixture
async def portal(socket_enabled, monkeypatch):
    """Spustí falošný portál a presmeruje naň integráciu."""
    fake = FakePortal()
    app = web.Application()
    app.router.add_post("/ajax/login.php", fake.login)
    app.router.add_post("/ajax/load.php", fake.load)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    monkeypatch.setattr(coordinator_module, "PORTAL_BASE_URL", f"http://localhost:{port}")
    yield fake
    await runner.cleanup()


@pytest.fixture
async def magna_hass(recorder_mock, enable_custom_integrations, hass):
    """HA s recorderom a slovenským časovým pásmom (recorder sa musí spustiť pred hass)."""
    await hass.config.async_set_time_zone("Europe/Bratislava")
    hass.config.language = "sk"  # testy hľadajú slovenské entity_id
    return hass


@pytest.fixture
def entry(magna_hass) -> MockConfigEntry:
    """Nastavený, ale ešte nespustený config entry."""
    result = MockConfigEntry(
        domain=DOMAIN, data={"username": "123", "password": "tajne"}, unique_id="123"
    )
    result.add_to_hass(magna_hass)
    return result
