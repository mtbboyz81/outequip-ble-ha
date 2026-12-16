"""OutEquip BLE integration. Installation never changes equipment settings."""
from __future__ import annotations
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import replace
from datetime import timedelta
import asyncio
import logging
import time

from bleak_retry_connector import BleakClientWithServiceCache, establish_connection
from homeassistant.components import bluetooth
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .const import CONF_ADDRESS, CONF_IGNITION_ENTITY, CONF_POLL_SECONDS, DEFAULT_POLL_SECONDS, STALE_SECONDS
from .protocol import ProtocolError, Session

_LOGGER = logging.getLogger(__name__)
PLATFORMS = [Platform.CLIMATE, Platform.SENSOR, Platform.BUTTON]
FIELD_NAMES = ('power', 'mode', 'setpoint', 'fan', 'intake', 'outlet', 'voltage')


class PollYield(ProtocolError):
    """Read-only poll yielded to a waiting command."""


class OutEquipCoordinator(DataUpdateCoordinator):
    def __init__(self, hass, entry):
        super().__init__(hass, _LOGGER, name='OutEquip BLE')
        self.entry = entry
        self.address = entry.data[CONF_ADDRESS]
        self.gate = entry.options.get(CONF_IGNITION_ENTITY, entry.data.get(CONF_IGNITION_ENTITY, ''))
        self.period = entry.options.get(CONF_POLL_SECONDS, entry.data.get(CONF_POLL_SECONDS, DEFAULT_POLL_SECONDS if self.gate else 0))
        self.lock = asyncio.Lock()
        self.automatic_active = False
        self.command_waiting = False
        self.data = None
        self.last_error = None
        self.command_pending = False
        self.closed = False
        self.last_success = None
        self.last_capture = None
        self.candidates = {}
        self.stats = dict(sessions_ok=0, sessions_failed=0, connect_attempts=0, connect_failures=0,
                          frames_tx=0, frames_rx=0, invalid_frames=0, unrelated_frames=0,
                          timeouts=0, dropped_frames=0, polls_skipped=0)
        self.stats.update(last_wait_ms=None, last_connect_ms=None, last_setup_ms=None,
                          last_operation_ms=None, last_snapshot_ms=None, last_disconnect_ms=None,
                          last_transaction_ms=None, last_transaction_kind=None, polls_yielded=0)
        self.poll_failures = 0
        self.next_poll = 0.0

    def check_allowed(self, automatic=False):
        if self.closed: raise ProtocolError('Integration is unloading; connection blocked')
        if automatic and self.command_waiting: raise PollYield('Poll yielded to command')
        if automatic and not self.gate:
            raise ProtocolError('Automatic polling requires a configured ignition interlock')
        if self.gate:
            state = self.hass.states.get(self.gate)
            if state is None or state.state != 'off':
                raise ProtocolError('Ignition is on, missing or unavailable; connection blocked')

    @property
    def freshness_limit(self):
        return STALE_SECONDS

    def field_age(self, name):
        if self.data is None: return None
        times = getattr(self.data, 'field_times', {})
        stamp = times.get(name)
        if stamp is None: return None
        return max(0, time.monotonic() - stamp)

    def value(self, name):
        age = self.field_age(name)
        return getattr(self.data, name, None) if age is not None and age <= self.freshness_limit else None

    @property
    def fresh(self):
        return self.value('power') is not None

    @property
    def advertised(self):
        return bluetooth.async_address_present(self.hass, self.address, connectable=True)

    def merge_snapshot(self, snapshot, previous):
        # Only environmental fields may retain their original observation timestamps.
        if previous is None or not hasattr(snapshot, 'field_times'): return snapshot
        times = dict(snapshot.field_times)
        updates = {}
        for name in ('intake', 'outlet', 'voltage'):
            if name not in times and name in previous.field_times:
                updates[name] = getattr(previous, name)
                times[name] = previous.field_times[name]
        return replace(snapshot, field_times=times, **updates)

    async def _disconnect(self, client):
        started = time.monotonic()
        try:
            async with asyncio.timeout(5):
                await client.disconnect()
        finally:
            self.stats['last_disconnect_ms'] = round((time.monotonic()-started)*1000)

    async def connect(self, stack, automatic):
        # Use HA's retry connector for transport establishment only. Never
        # retry a protocol operation or a setting write.
        self.check_allowed(automatic)
        device = bluetooth.async_ble_device_from_address(self.hass, self.address, connectable=True)
        if device is None:
            raise ProtocolError('AC address is not available from a connectable scanner')
        # These counters count connector invocations, not its internal attempts.
        self.stats['connect_attempts'] += 1
        try:
            async with asyncio.timeout(30):
                client = await establish_connection(
                    BleakClientWithServiceCache, device, self.address,
                    max_attempts=2, timeout=12.0,
                )
        except (Exception, asyncio.CancelledError):
            self.stats['connect_failures'] += 1
            raise
        # Register cleanup before checking the gate again: ignition may have
        # changed while the retry connector was awaiting a connection.
        stack.push_async_callback(self._disconnect, client)
        self.check_allowed(automatic)
        return client

    @asynccontextmanager
    async def transaction_slot(self, operation, automatic):
        started = time.monotonic()
        if self.lock.locked():
            if operation is None or not self.automatic_active or self.command_waiting:
                raise HomeAssistantError('OutEquip is busy; request was not queued')
            self.command_waiting = True
            try:
                async with asyncio.timeout(35):
                    await self.lock.acquire()
            except TimeoutError as err:
                raise HomeAssistantError('OutEquip read-only poll did not release connection') from err
            finally:
                self.command_waiting = False
        else:
            await self.lock.acquire()
        self.automatic_active = automatic
        self.stats['last_wait_ms'] = round((time.monotonic()-started)*1000)
        try:
            yield
        finally:
            self.automatic_active = False
            self.lock.release()

    async def exchange(self, operation=None, *, automatic=False, capture=False):
        async with self.transaction_slot(operation, automatic):
            started = time.monotonic()
            self.stats['last_transaction_kind'] = 'command' if operation is not None else 'capture' if capture else 'poll' if automatic else 'refresh'
            for field in ('last_connect_ms','last_setup_ms','last_operation_ms','last_snapshot_ms','last_disconnect_ms'):
                self.stats[field] = None
            previous = self.data
            session = None
            operation_started = False
            try:
                self.check_allowed(automatic)
                if operation is not None:
                    self.command_pending = True
                    self.async_update_listeners()
                async with asyncio.timeout(85 if capture else 70):
                    async with AsyncExitStack() as stack:
                        phase = time.monotonic()
                        client = await self.connect(stack, automatic)
                        self.stats['last_connect_ms'] = round((time.monotonic()-phase)*1000)
                        phase = time.monotonic()
                        session = Session(client, lambda: self.check_allowed(automatic))
                        await session.start()
                        self.stats['last_setup_ms'] = round((time.monotonic()-phase)*1000)
                        if capture:
                            await session.read(1)  # require a valid power reply first
                            result = await session.capture_candidates()
                        else:
                            if operation is not None:
                                operation_started = True
                                # Any command can leave uncertain equipment state on failure.
                                phase = time.monotonic()
                                await operation(session)
                                self.stats['last_operation_ms'] = round((time.monotonic()-phase)*1000)
                            phase = time.monotonic()
                            result = await session.command_snapshot(previous) if operation is not None else await session.snapshot()
                            self.stats['last_snapshot_ms'] = round((time.monotonic()-phase)*1000)
                self.command_pending = False
                self.last_error = None
                self.stats['sessions_ok'] += 1
                if capture:
                    self.candidates = result
                    self.last_capture = time.time()
                    self.async_update_listeners()
                else:
                    self.last_success = time.time()
                    self.async_set_updated_data(self.merge_snapshot(result, previous))
            except PollYield:
                self.stats['polls_yielded'] += 1
                self.stats['polls_skipped'] += 1
            except (Exception, asyncio.CancelledError) as err:
                self.command_pending = False
                self.last_error = str(err) or type(err).__name__
                self.stats['sessions_failed'] += 1
                if operation_started: self.async_set_updated_data(None)
                else: self.async_update_listeners()
                if isinstance(err, asyncio.CancelledError): raise
                uncertainty = ' Requested change may have been applied; refresh equipment state.' if operation_started else ''
                raise HomeAssistantError(f'OutEquip: {self.last_error}.{uncertainty}') from err
            finally:
                self.stats['last_transaction_ms'] = round((time.monotonic()-started)*1000)
                self.command_pending = False
                if session is not None:
                    for name, count in getattr(session, 'stats', {}).items():
                        self.stats[name] += count
                self.async_update_listeners()

    async def poll(self, _now):
        if self.lock.locked() or self.command_waiting or time.monotonic() < self.next_poll:
            self.stats['polls_skipped'] += 1
            return
        try:
            self.check_allowed(True)
        except ProtocolError:
            self.stats['polls_skipped'] += 1
            return
        try:
            await self.exchange(automatic=True)
        except HomeAssistantError as err:
            self.poll_failures += 1
            self.next_poll = time.monotonic() + min(900, max(60, self.period) * 2 ** min(self.poll_failures, 4))
            _LOGGER.debug('OutEquip automatic poll failed: %s', err)
        else:
            self.poll_failures = 0
            self.next_poll = 0.0

    async def tick(self, _now):
        self.async_update_listeners()


async def async_setup_entry(hass: HomeAssistant, entry):
    coordinator = OutEquipCoordinator(hass, entry)
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(async_track_time_interval(hass, coordinator.tick, timedelta(seconds=15)))
    if coordinator.period:
        entry.async_on_unload(async_track_time_interval(hass, coordinator.poll, timedelta(seconds=coordinator.period)))
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


async def _async_options_updated(hass, entry):
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass, entry):
    coordinator = entry.runtime_data
    coordinator.closed = True
    async with coordinator.lock:
        pass
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if not unloaded: coordinator.closed = False
    return unloaded
