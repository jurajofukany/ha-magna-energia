"""Config flow for the Magna Energia iPortal integration.

Unlike diportal (reCAPTCHA -> external session-capture tool), Magna Energia's login page
has no captcha, so username/password can be entered directly in the normal HA config-flow
UI. Home Assistant keeps them in its config-entry storage (.storage/core.config_entries), which
is NOT encrypted: anyone who can read /config or an unencrypted backup can read the password.
"""
from __future__ import annotations

import logging
from typing import Any

import aiohttp
import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers import selector
from homeassistant.util import dt as dt_util

from .const import (
    CHART_TYPE_STACKED,
    CONF_SCAN_INTERVAL,
    DEFAULT_SCAN_INTERVAL_HOURS,
    DELIVERY_POINTS,
    DOMAIN,
    GRANULARITY_HOUR,
    INTERVAL_DAY,
    SCAN_INTERVAL_HOURS_OPTIONS,
)
from .coordinator import (
    STATIC_HEADERS,
    MagnaAuthError,
    MagnaConnectionError,
    async_load,
    async_login,
)

_LOGGER = logging.getLogger(__name__)


def _schema(defaults: dict[str, Any] | None = None) -> vol.Schema:
    defaults = defaults or {}
    return vol.Schema(
        {
            vol.Required(CONF_USERNAME, default=defaults.get(CONF_USERNAME, "")): str,
            vol.Required(CONF_PASSWORD, default=""): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
            ),
        }
    )


async def _validate_credentials(username: str, password: str) -> None:
    """Raise ValueError with a user-facing reason if login (or a basic data call) fails."""
    # Vlastná session ako v koordinátore: session z HA helpera sa nesmie ručne zatvárať.
    async with aiohttp.ClientSession(
        headers=STATIC_HEADERS, cookie_jar=aiohttp.CookieJar()
    ) as session:
        try:
            await async_login(session, username, password)
        except MagnaAuthError as err:
            raise ValueError("invalid_auth") from err
        except MagnaConnectionError as err:
            raise ValueError("cannot_connect") from err

        # Also confirm the rest of the pipeline (ajax/load.php) actually works for this
        # account, using the cheapest possible call (today's hourly view for the main point).
        try:
            today = dt_util.now().date().isoformat()
            await async_load(
                session,
                DELIVERY_POINTS["spotreba"]["eic_index"],
                INTERVAL_DAY,
                GRANULARITY_HOUR,
                CHART_TYPE_STACKED,
                today,
            )
        except MagnaConnectionError as err:
            raise ValueError("cannot_connect") from err


class MagnaConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Magna Energia iPortal."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> config_entries.OptionsFlow:
        return MagnaOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            try:
                await _validate_credentials(
                    user_input[CONF_USERNAME], user_input[CONF_PASSWORD]
                )
            except ValueError as err:
                errors["base"] = str(err)
            else:
                await self.async_set_unique_id(user_input[CONF_USERNAME])
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=f"Magna Energia ({user_input[CONF_USERNAME]})",
                    data={
                        CONF_USERNAME: user_input[CONF_USERNAME],
                        CONF_PASSWORD: user_input[CONF_PASSWORD],
                    },
                )

        return self.async_show_form(
            step_id="user", data_schema=_schema(), errors=errors
        )

    async def async_step_reauth(self, entry_data: dict[str, Any]) -> FlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        errors: dict[str, str] = {}
        reauth_entry = self._get_reauth_entry()

        if user_input is not None:
            try:
                await _validate_credentials(
                    reauth_entry.data[CONF_USERNAME], user_input[CONF_PASSWORD]
                )
            except ValueError as err:
                errors["base"] = str(err)
            else:
                return self.async_update_reload_and_abort(
                    reauth_entry,
                    data={
                        **reauth_entry.data,
                        CONF_PASSWORD: user_input[CONF_PASSWORD],
                    },
                )

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_PASSWORD): selector.TextSelector(
                        selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
                    ),
                }
            ),
            errors=errors,
            description_placeholders={"username": reauth_entry.data[CONF_USERNAME]},
        )


class MagnaOptionsFlow(config_entries.OptionsFlow):
    """Let the user pick how often the portal is polled (whole hours).

    Changing this writes to entry.options; __init__.py registers an update listener that
    reloads the entry, so the coordinator picks up the new interval immediately.
    """

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        if user_input is not None:
            return self.async_create_entry(
                title="", data={CONF_SCAN_INTERVAL: int(user_input[CONF_SCAN_INTERVAL])}
            )

        current = self.config_entry.options.get(
            CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_HOURS
        )
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    # Selector pracuje s textom; pri číslach formulár neoznačil aktuálnu voľbu.
                    vol.Required(
                        CONF_SCAN_INTERVAL, default=str(current)
                    ): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=[str(hours) for hours in SCAN_INTERVAL_HOURS_OPTIONS],
                            mode=selector.SelectSelectorMode.LIST,
                        )
                    )
                }
            ),
        )
