"""Home Assistant interface stubs test lifecycle/locking without production HA."""
import asyncio
import importlib
import importlib.util
from pathlib import Path
import sys
import types
import unittest
import voluptuous
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).parents[1] / "custom_components/outequip_ble"


class Coordinator:
    def __init__(self, hass, logger, *, name):
        self.hass, self.name, self.data = hass, name, None
    def async_set_updated_data(self, data): self.data = data
    def async_update_listeners(self): pass


class Flow:
    def __init_subclass__(cls, **kwargs): pass


def fake_modules():
    names = ["homeassistant", "homeassistant.components", "homeassistant.components.bluetooth",
             "homeassistant.const", "homeassistant.core", "homeassistant.exceptions",
             "homeassistant.helpers", "homeassistant.helpers.event",
             "homeassistant.helpers.update_coordinator", "homeassistant.config_entries"]
    result = {name: types.ModuleType(name) for name in names}
    # The HA 2026.12 runtime supplies probatio; local stubs use its compatible
    # voluptuous API for schema shape checks, not as a deployment dependency.
    result["probatio"] = voluptuous
    for name in ("homeassistant", "homeassistant.components", "homeassistant.helpers"):
        result[name].__path__ = []
    result["homeassistant"].config_entries = result["homeassistant.config_entries"]
    result["homeassistant.config_entries"].ConfigFlow = Flow
    result["homeassistant.config_entries"].OptionsFlow = Flow
    result["homeassistant.components"].bluetooth = result["homeassistant.components.bluetooth"]
    result["homeassistant.components.bluetooth"].async_ble_device_from_address = lambda *a, **kw: object()
    result["homeassistant.components.bluetooth"].async_address_present = lambda *a, **kw: True
    result["homeassistant.const"].Platform = types.SimpleNamespace(CLIMATE="climate", SENSOR="sensor", BUTTON="button")
    result["homeassistant.core"].HomeAssistant = object
    result["homeassistant.exceptions"].HomeAssistantError = type("HomeAssistantError", (Exception,), {})
    result["homeassistant.helpers.event"].async_track_time_interval = lambda *args: lambda: None
    result["homeassistant.helpers.update_coordinator"].DataUpdateCoordinator = Coordinator
    return result


class TestCoordinator(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.modules = patch.dict(sys.modules, fake_modules())
        self.modules.start(); self.addCleanup(self.modules.stop)
        spec = importlib.util.spec_from_file_location("outequip_test", ROOT / "__init__.py",
                                                      submodule_search_locations=[str(ROOT)])
        self.integration = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = self.integration
        self.addCleanup(lambda: [sys.modules.pop(k, None) for k in list(sys.modules) if k.startswith("outequip_test")])
        spec.loader.exec_module(self.integration)
        self.state = types.SimpleNamespace(state="off")
        self.hass = types.SimpleNamespace(
            states=types.SimpleNamespace(get=lambda entity: self.state),
            config_entries=types.SimpleNamespace(async_forward_entry_setups=AsyncMock(),
                                                  async_unload_platforms=AsyncMock(return_value=True)),
        )
        self.entry = types.SimpleNamespace(
            data={"address": "AA:BB:CC:DD:EE:FF", "ignition_entity": "binary_sensor.ignition", "poll_seconds": 0},
            options={}, async_on_unload=lambda fn: None, add_update_listener=lambda fn: lambda: None,
        )

    async def test_setup_creates_no_bluetooth_client(self):
        with patch.object(self.integration, "establish_connection") as client:
            await self.integration.async_setup_entry(self.hass, self.entry)
            client.assert_not_called()

    async def test_ignition_unknown_and_on_block_connections(self):
        coordinator = self.integration.OutEquipCoordinator(self.hass, self.entry)
        for state in ("on", "unknown", "unavailable"):
            self.state.state = state
            with patch.object(self.integration, "establish_connection") as client:
                with self.assertRaises(self.integration.HomeAssistantError):
                    await coordinator.exchange()
                client.assert_not_called()

    async def test_busy_does_not_queue_an_operation(self):
        coordinator = self.integration.OutEquipCoordinator(self.hass, self.entry)
        async with coordinator.lock:
            with patch.object(self.integration, "establish_connection") as client:
                with self.assertRaises(self.integration.HomeAssistantError):
                    await coordinator.exchange()
                client.assert_not_called()

    async def test_connection_is_closed_after_success(self):
        coordinator = self.integration.OutEquipCoordinator(self.hass, self.entry)
        client = types.SimpleNamespace(disconnect=AsyncMock())
        class FakeSession:
            def __init__(self, client, gate): self.gate = gate
            async def start(self): self.gate()
            async def snapshot(self): return types.SimpleNamespace(observed_at=0)
        with patch.object(self.integration, "establish_connection", AsyncMock(return_value=client)) as connect, patch.object(self.integration, "Session", FakeSession):
            await coordinator.exchange()
        connect.assert_awaited_once()
        self.assertEqual(connect.await_args.kwargs["max_attempts"], 2)
        client.disconnect.assert_awaited_once()

    async def test_ignition_change_during_connect_disconnects_before_protocol(self):
        coordinator = self.integration.OutEquipCoordinator(self.hass, self.entry)
        client = types.SimpleNamespace(disconnect=AsyncMock())
        async def connect(*args, **kwargs):
            self.state.state = "on"
            return client
        with patch.object(self.integration, "establish_connection", connect), patch.object(self.integration, "Session") as session:
            with self.assertRaises(self.integration.HomeAssistantError):
                await coordinator.exchange()
            session.assert_not_called()
        client.disconnect.assert_awaited_once()

    async def test_connection_failure_does_not_start_protocol(self):
        coordinator = self.integration.OutEquipCoordinator(self.hass, self.entry)
        with patch.object(self.integration, "establish_connection", AsyncMock(side_effect=TimeoutError)) as connect, patch.object(self.integration, "Session") as session:
            with self.assertRaises(self.integration.HomeAssistantError):
                await coordinator.exchange()
            connect.assert_awaited_once()
            session.assert_not_called()
        self.assertEqual(coordinator.stats["connect_failures"], 1)

    async def test_no_automatic_poll_without_gate(self):
        self.entry.data["ignition_entity"] = ""
        coordinator = self.integration.OutEquipCoordinator(self.hass, self.entry)
        with patch.object(self.integration, "establish_connection") as client:
            await coordinator.poll(None)
            client.assert_not_called()

    def test_config_never_enables_unguarded_polling(self):
        flow = importlib.import_module("outequip_test.config_flow")
        valid = {"address": "AA:BB:CC:DD:EE:FF", "ignition_entity": "", "poll_seconds": 60}
        self.assertEqual(flow.check(valid)[1], "poll_requires_ignition")
        valid["ignition_entity"] = "binary_sensor.ignition"
        self.assertIsNone(flow.check(valid)[1])
        valid["poll_seconds"] = 1
        self.assertEqual(flow.check(valid)[1], "poll_requires_ignition")

    def test_manual_config_schema_defaults_to_no_polling(self):
        flow = importlib.import_module("outequip_test.config_flow")
        result = flow.schema()({"address": "AA:BB:CC:DD:EE:FF"})
        self.assertEqual(result["poll_seconds"], 0)
        self.assertEqual(result["ignition_entity"], "")

    def test_config_schema_recommends_two_minute_poll_with_ignition(self):
        flow = importlib.import_module("outequip_test.config_flow")
        result = flow.schema({"ignition_entity": "binary_sensor.ignition"})({"address": "AA:BB:CC:DD:EE:FF"})
        self.assertEqual(result["poll_seconds"], 120)

    async def test_verified_command_keeps_confirmed_snapshot_until_reply(self):
        coordinator = self.integration.OutEquipCoordinator(self.hass, self.entry)
        prior = types.SimpleNamespace(power=2, setpoint=67)
        updated = types.SimpleNamespace(power=2, setpoint=68)
        coordinator.data = prior
        client = types.SimpleNamespace(disconnect=AsyncMock())
        class FakeSession:
            def __init__(self, client, gate): self.gate = gate
            async def start(self): self.gate()
            async def command_snapshot(self, previous): return updated
        async def operation(session):
            self.assertIs(coordinator.data, prior)
            self.assertTrue(coordinator.command_pending)
        with patch.object(self.integration, "establish_connection", AsyncMock(return_value=client)), patch.object(self.integration, "Session", FakeSession):
            await coordinator.exchange(operation)
        self.assertIs(coordinator.data, updated)
        self.assertFalse(coordinator.command_pending)

    async def test_failed_command_invalidates_uncertain_snapshot(self):
        coordinator = self.integration.OutEquipCoordinator(self.hass, self.entry)
        coordinator.data = types.SimpleNamespace(power=2, setpoint=67)
        client = types.SimpleNamespace(disconnect=AsyncMock())
        class FakeSession:
            def __init__(self, client, gate): self.gate = gate
            async def start(self): self.gate()
        async def operation(session):
            self.assertTrue(coordinator.command_pending)
            raise TimeoutError("verification failed")
        with patch.object(self.integration, "establish_connection", AsyncMock(return_value=client)), patch.object(self.integration, "Session", FakeSession):
            with self.assertRaises(self.integration.HomeAssistantError):
                await coordinator.exchange(operation)
        self.assertIsNone(coordinator.data)
        self.assertFalse(coordinator.command_pending)

    async def test_command_waits_for_read_only_poll_to_yield(self):
        coordinator = self.integration.OutEquipCoordinator(self.hass, self.entry)
        entered = asyncio.Event()
        attempted = asyncio.Event()
        client = types.SimpleNamespace(disconnect=AsyncMock())
        integration = self.integration
        class FakeSession:
            def __init__(self, client, gate): self.gate = gate
            async def start(self): self.gate()
            async def snapshot(self):
                entered.set()
                await attempted.wait()
                await asyncio.sleep(0)
                self.gate()
            async def command_snapshot(self, previous):
                return types.SimpleNamespace(observed_at=0)
        async def operation(session):
            self.assertTrue(coordinator.command_pending)
        with patch.object(integration, "establish_connection", AsyncMock(return_value=client)), patch.object(integration, "Session", FakeSession):
            poll = asyncio.create_task(coordinator.exchange(automatic=True))
            await entered.wait()
            attempted.set()
            await coordinator.exchange(operation)
            await poll
        self.assertEqual(coordinator.stats["polls_yielded"], 1)
        self.assertEqual(coordinator.stats["sessions_failed"], 0)
        self.assertEqual(coordinator.stats["sessions_ok"], 1)
        self.assertEqual(client.disconnect.await_count, 2)
