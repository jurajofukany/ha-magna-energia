"""Pridanie integrácie, obnovenie hesla a voľba intervalu."""
from homeassistant.data_entry_flow import FlowResultType

from custom_components.magna.const import DOMAIN


async def test_user_flow(magna_hass, portal, caplog):
    """Zlé heslo dá chybu, správne vytvorí entry; HA sa nesťažuje na zatvorenú session."""
    flow = magna_hass.config_entries.flow
    result = await flow.async_init(DOMAIN, context={"source": "user"})
    result = await flow.async_configure(
        result["flow_id"], {"username": "123", "password": "zle"}
    )
    assert result["errors"] == {"base": "invalid_auth"}
    result = await flow.async_configure(
        result["flow_id"], {"username": "123", "password": "tajne"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await magna_hass.async_block_till_done()
    assert "closes the Home Assistant aiohttp session" not in caplog.text


async def test_portal_down(magna_hass, portal):
    """HTML namiesto dát sa hlási ako problém so spojením."""
    portal.html_eics = {"0"}
    flow = magna_hass.config_entries.flow
    result = await flow.async_init(DOMAIN, context={"source": "user"})
    result = await flow.async_configure(
        result["flow_id"], {"username": "123", "password": "tajne"}
    )
    assert result["errors"] == {"base": "cannot_connect"}


async def test_reauth(magna_hass, portal, entry):
    """Nové heslo sa uloží do existujúceho entry."""
    magna_hass.config_entries.async_update_entry(
        entry, data={"username": "123", "password": "stare"}
    )
    result = await entry.start_reauth_flow(magna_hass)
    result = await magna_hass.config_entries.flow.async_configure(
        result["flow_id"], {"password": "tajne"}
    )
    await magna_hass.async_block_till_done()
    assert result["reason"] == "reauth_successful"
    assert entry.data["password"] == "tajne"


async def test_options(magna_hass, portal, entry):
    """Zmena intervalu sa hneď prejaví v koordinátore."""
    await magna_hass.config_entries.async_setup(entry.entry_id)
    result = await magna_hass.config_entries.options.async_init(entry.entry_id)
    await magna_hass.config_entries.options.async_configure(
        result["flow_id"], {"scan_interval": "6"}
    )
    await magna_hass.async_block_till_done()
    assert entry.options == {"scan_interval": 6}  # ukladá sa číslo, nie text
    coordinator = magna_hass.data[DOMAIN][entry.entry_id]
    assert coordinator.update_interval.total_seconds() == 6 * 3600
