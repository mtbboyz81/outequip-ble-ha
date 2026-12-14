"""Experimental OutEquip integration; installation never changes AC settings."""
from __future__ import annotations

from datetime import timedelta
import logging
import asyncio
import time

from bleak import BleakClient
from homeassistant.components import bluetooth
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .const import CONF_ADDRESS, CONF_IGNITION_ENTITY, CONF_POLL_SECONDS, DOMAIN, STALE_SECONDS
from .protocol import ProtocolError, Session

_LOGGER = logging.getLogger(__name__)
PLATFORMS = [Platform.CLIMATE, Platform.SENSOR, Platform.BUTTON]


class OutEquipCoordinator(DataUpdateCoordinator):
    def __init__(self, hass, entry):
        super().__init__(hass, _LOGGER, name="OutEquip BLE")
        self.entry = entry
        self.address = entry.data[CONF_ADDRESS]
        self.gate = entry.options.get(CONF_IGNITION_ENTITY, entry.data.get(CONF_IGNITION_ENTITY, ""))
        self.lock = asyncio.Lock()
        self.data = None
        self.last_error = None
        self.closed = False

    def check_allowed(self, automatic=False):
        if self.closed:
            raise ProtocolError("Integration is unloading; connection blocked")
        if automatic and not self.gate:
            raise ProtocolError("Automatic polling requires a configured ignition interlock")
        if self.gate and self.hass.states.get(self.gate) is None:
            raise ProtocolError("Ignition interlock is missing; connection blocked")
        if self.gate and self.hass.states.get(self.gate).state != "off":
            raise ProtocolError("Ignition is on or unavailable; connection blocked")

    @property
    def fresh(self):
        return self.data is not None and time.monotonic() - self.data.observed_at <= STALE_SECONDS

    @property
    def advertised(self):
        return bluetooth.async_address_present(self.hass, self.address, connectable=True)

    async def exchange(self, operation=None, *, automatic=False):
        """A bounded session, no retry or intent retention after disconnect."""
        if self.lock.locked():
            raise HomeAssistantError("OutEquip is busy; request was not queued")
        async with self.lock:
            # A disconnect, interruption, or partial write makes the old state unreliable.
            self.async_set_updated_data(None)
            try:
                self.check_allowed(automatic)
                device = bluetooth.async_ble_device_from_address(self.hass, self.address, connectable=True)
                if device is None:
                    raise ProtocolError("AC address is not available from a connectable scanner")
                async with asyncio.timeout(25):
                    async with BleakClient(device, timeout=15.0) as client:
                        session = Session(client, lambda: self.check_allowed(automatic))
                        await session.start()
                        if operation is not None:
                            await operation(session)
                        snapshot = await session.snapshot()
                self.last_error = None
                self.async_set_updated_data(snapshot)
            except Exception as err:
                # Do not publish cached data as fresh after a failed session.
                self.last_error = str(err) or type(err).__name__
                self.async_set_updated_data(None)
                uncertainty = " The requested change may have been applied; check AC state." if operation else ""
                raise HomeAssistantError(f"OutEquip: {self.last_error}.{uncertainty}") from err

    async def poll(self, _now):
        try:
            await self.exchange(automatic=True)
        except HomeAssistantError as err:
            _LOGGER.debug("OutEquip automatic poll skipped or failed: %s", err)

    async def tick(self, _now):
        # Ensure the UI can mark a previously successful observation stale.
        self.async_update_listeners()


async def async_setup_entry(hass: HomeAssistant, entry):
    coordinator = OutEquipCoordinator(hass, entry)
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(async_track_time_interval(hass, coordinator.tick, timedelta(seconds=15)))
    period = entry.options.get(CONF_POLL_SECONDS, entry.data.get(CONF_POLL_SECONDS, 0))
    if period:
        entry.async_on_unload(async_track_time_interval(hass, coordinator.poll, timedelta(seconds=period)))
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


async def _async_options_updated(hass, entry):
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry):
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        entry.runtime_data.closed = True
        async with entry.runtime_data.lock:
            pass
    return unloaded
