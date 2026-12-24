"""Sensor platform for the Magna Energia iPortal integration."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
import logging

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfEnergy, UnitOfPower
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import BAND_KEYS, DELIVERY_POINTS, DOMAIN, PORTAL_BASE_URL, localized_names
from .coordinator import MagnaCoordinator

_LOGGER = logging.getLogger(__name__)

_PERIODS = ("day", "month")


@dataclass(frozen=True, kw_only=True)
class MagnaSensorDescription(SensorEntityDescription):
    """Sensor description mapping to a (period, metric) path in one point's metrics dict."""

    metrics_path: tuple[str, str] = ("", "")


def _band_and_total_descriptions(point_config: dict) -> list[MagnaSensorDescription]:
    descriptions: list[MagnaSensorDescription] = []

    for period in _PERIODS:
        # "mesiac" is a month-to-date running total -> TOTAL (feeds HA statistics). "posledný
        # deň" is just a snapshot of one settled day that changes meaning daily, so it carries
        # no state class - its real history lives in the magna:* external statistics instead.
        state_class = SensorStateClass.TOTAL if period == "month" else None

        if point_config["band_sensors"]:
            for band_key in BAND_KEYS:
                descriptions.append(
                    MagnaSensorDescription(
                        key=f"{period}_{band_key}",
                        translation_key=f"{period}_{band_key}",
                        metrics_path=(period, f"{band_key}_kwh"),
                        device_class=SensorDeviceClass.ENERGY,
                        state_class=state_class,
                        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
                    )
                )

        descriptions.append(
            MagnaSensorDescription(
                key=f"{period}_total",
                translation_key=f"{period}_total",
                metrics_path=(period, "total_kwh"),
                device_class=SensorDeviceClass.ENERGY,
                state_class=state_class,
                native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
            )
        )

        # The month view has no per-day EUR, so "náklady" only makes sense for the month.
        if point_config["cost"] and period == "month":
            descriptions.append(
                MagnaSensorDescription(
                    key=f"{period}_cost",
                    translation_key=f"{period}_cost",
                    metrics_path=(period, "total_eur"),
                    device_class=SensorDeviceClass.MONETARY,
                    state_class=SensorStateClass.TOTAL,
                    native_unit_of_measurement="EUR",
                )
            )
            # iPortal účtuje len silovú elektrinu; distribúcia je dopočet (plochá sadzba za
            # kWh, viď DISTRIBUTION_PRICE_EUR_KWH). "Náklady spolu" = portál + distribúcia.
            descriptions.append(
                MagnaSensorDescription(
                    key=f"{period}_distribution_cost",
                    translation_key=f"{period}_distribution_cost",
                    metrics_path=(period, "distribution_eur"),
                    device_class=SensorDeviceClass.MONETARY,
                    state_class=SensorStateClass.TOTAL,
                    native_unit_of_measurement="EUR",
                )
            )
            descriptions.append(
                MagnaSensorDescription(
                    key=f"{period}_total_cost",
                    translation_key=f"{period}_total_cost",
                    metrics_path=(period, "total_with_distribution_eur"),
                    device_class=SensorDeviceClass.MONETARY,
                    state_class=SensorStateClass.TOTAL,
                    native_unit_of_measurement="EUR",
                )
            )
            # Fixné mesačné položky z faktúry (odberné miesto, istič, odchýlka) s DPH a celkový
            # odber = silová + distribúcia + fixné, t. j. to, čo sa očakáva na faktúre (pred
            # kreditom za vrátenú energiu z požičovne). Viď FIXED_FEES_EUR_MONTH.
            descriptions.append(
                MagnaSensorDescription(
                    key=f"{period}_fixed_fees",
                    translation_key=f"{period}_fixed_fees",
                    metrics_path=(period, "fixed_fees_eur"),
                    device_class=SensorDeviceClass.MONETARY,
                    state_class=SensorStateClass.TOTAL,
                    native_unit_of_measurement="EUR",
                )
            )
            descriptions.append(
                MagnaSensorDescription(
                    key=f"{period}_total_with_fixed",
                    translation_key=f"{period}_total_with_fixed",
                    metrics_path=(period, "total_with_fixed_eur"),
                    device_class=SensorDeviceClass.MONETARY,
                    state_class=SensorStateClass.TOTAL,
                    native_unit_of_measurement="EUR",
                )
            )

    # Predošlý (uzavretý) kalendárny mesiac. Bez state class - je to snímka, ktorá pri prelome
    # mesiaca zmení význam (rovnaký dôvod ako pri "posledný deň"); dlhodobú históriu drží
    # magna:* externá štatistika. Portál pre minulý mesiac vracia aj svoje EUR náklady.
    descriptions.append(
        MagnaSensorDescription(
            key="prev_month_total",
            translation_key="prev_month_total",
            metrics_path=("prev_month", "total_kwh"),
            device_class=SensorDeviceClass.ENERGY,
            native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        )
    )
    if point_config["cost"]:
        descriptions.append(
            MagnaSensorDescription(
                key="prev_month_cost",
                translation_key="prev_month_cost",
                metrics_path=("prev_month", "total_eur"),
                device_class=SensorDeviceClass.MONETARY,
                native_unit_of_measurement="EUR",
            )
        )
        descriptions.append(
            MagnaSensorDescription(
                key="prev_month_distribution_cost",
                translation_key="prev_month_distribution_cost",
                metrics_path=("prev_month", "distribution_eur"),
                device_class=SensorDeviceClass.MONETARY,
                native_unit_of_measurement="EUR",
            )
        )
        descriptions.append(
            MagnaSensorDescription(
                key="prev_month_total_cost",
                translation_key="prev_month_total_cost",
                metrics_path=("prev_month", "total_with_distribution_eur"),
                device_class=SensorDeviceClass.MONETARY,
                native_unit_of_measurement="EUR",
            )
        )
        descriptions.append(
            MagnaSensorDescription(
                key="prev_month_fixed_fees",
                translation_key="prev_month_fixed_fees",
                metrics_path=("prev_month", "fixed_fees_eur"),
                device_class=SensorDeviceClass.MONETARY,
                native_unit_of_measurement="EUR",
            )
        )
        descriptions.append(
            MagnaSensorDescription(
                key="prev_month_total_with_fixed",
                translation_key="prev_month_total_with_fixed",
                metrics_path=("prev_month", "total_with_fixed_eur"),
                device_class=SensorDeviceClass.MONETARY,
                native_unit_of_measurement="EUR",
            )
        )

    descriptions.append(
        MagnaSensorDescription(
            key="day_settled_date",
            translation_key="day_settled_date",
            metrics_path=("day", "settled_date"),
            device_class=SensorDeviceClass.DATE,
        )
    )

    if point_config["peak_power"]:
        descriptions.append(
            MagnaSensorDescription(
                key="peak_max_power",
                translation_key="peak_max_power",
                metrics_path=("peak", "max_power_kw"),
                device_class=SensorDeviceClass.POWER,
                state_class=SensorStateClass.MEASUREMENT,
                native_unit_of_measurement=UnitOfPower.KILO_WATT,
            )
        )
        descriptions.append(
            MagnaSensorDescription(
                key="peak_max_power_at",
                translation_key="peak_max_power_at",
                metrics_path=("peak", "max_power_at"),
                device_class=SensorDeviceClass.TIMESTAMP,
            )
        )

    return descriptions


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: MagnaCoordinator = hass.data[DOMAIN][entry.entry_id]

    # Senzor denných nákladov zanikol vo v0.4.0 (portál ich po dňoch nedáva), ale v registri
    # ostal visieť ako natrvalo nedostupný. Maže sa len táto jedna konkrétna entita.
    registry = er.async_get(hass)
    if orphan := registry.async_get_entity_id(
        "sensor", DOMAIN, f"{entry.entry_id}_spotreba_day_cost"
    ):
        registry.async_remove(orphan)

    entities: list[MagnaSensor] = []
    for point_key, point_config in DELIVERY_POINTS.items():
        for description in _band_and_total_descriptions(point_config):
            entities.append(
                MagnaSensor(coordinator, entry, point_key, hass.config.language, description)
            )
    async_add_entities(entities)


class MagnaSensor(CoordinatorEntity[MagnaCoordinator], SensorEntity):
    """One metric (a band/total kWh, a EUR cost, or a peak-power figure) for one point."""

    entity_description: MagnaSensorDescription
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: MagnaCoordinator,
        entry: ConfigEntry,
        point_key: str,
        language: str,
        description: MagnaSensorDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._point_key = point_key

        self._attr_unique_id = f"{entry.entry_id}_{point_key}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{entry.entry_id}_{point_key}")},
            name=f"Magna Energia - {localized_names(language)[point_key]}",
            manufacturer="Magna Energia",
            model="iPortal",
            configuration_url=PORTAL_BASE_URL,
        )

    @property
    def available(self) -> bool:
        return super().available and self._point_key in self.coordinator.data

    @property
    def native_value(self):
        period, metric_key = self.entity_description.metrics_path
        point_metrics = self.coordinator.data.get(self._point_key, {})
        value = point_metrics.get(period, {}).get(metric_key)
        if self.entity_description.device_class is SensorDeviceClass.DATE and isinstance(
            value, str
        ):
            return date.fromisoformat(value)
        return value

    @property
    def last_reset(self) -> datetime | None:
        """Začiatok mesiaca pre mesačné súčty (state class TOTAL).

        Bez neho HA berie pád na nulu 1. dňa v mesiaci ako zápornú spotrebu. Pre ostatné
        senzory musí byť None, HA last_reset mimo TOTAL odmieta.
        """
        if self.entity_description.state_class is not SensorStateClass.TOTAL:
            return None
        period, _ = self.entity_description.metrics_path
        point_metrics = self.coordinator.data.get(self._point_key, {})
        first = dt_util.parse_date(point_metrics.get(period, {}).get("date_from") or "")
        return dt_util.start_of_local_day(first) if first else None

    @property
    def extra_state_attributes(self) -> dict:
        period, _ = self.entity_description.metrics_path
        point_metrics = self.coordinator.data.get(self._point_key, {})
        period_metrics = point_metrics.get(period, {})
        if period == "day":
            return {"zúčtovaný_deň": period_metrics.get("date_to")}
        if period in ("month", "prev_month"):
            return {
                "obdobie_od": period_metrics.get("date_from"),
                "obdobie_do": period_metrics.get("date_to"),
            }
        return {}
