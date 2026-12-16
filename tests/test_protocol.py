"""Host-side simulated AC tests; these never open a Bluetooth connection."""
import asyncio
import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import AsyncMock, patch

path = Path(__file__).parents[1] / "custom_components/outequip_ble/protocol.py"
spec = importlib.util.spec_from_file_location("outequip_protocol", path)
protocol = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = protocol
spec.loader.exec_module(protocol)


def response(key, value):
    if value > 255:
        prefix = bytes((0x5A, 0x5A, 7, 1, key, value >> 8, value & 0xFF))
    else:
        prefix = bytes((0x5A, 0x5A, 6, 1, key, value))
    return prefix + bytes((sum(prefix) & 255, 13, 10))


class FakeChar:
    def __init__(self, properties):
        self.properties = properties


class FakeService:
    def get_characteristic(self, uuid):
        return FakeChar(["notify"] if uuid == protocol.RX_UUID else ["write"])


class FakeClient:
    def __init__(self):
        self.services = type("Services", (), {"get_service": lambda s, uuid: FakeService()})()
        self.values = {1: 2, 2: 1, 3: 72, 4: 3, 7: 22, 8: 18, 0x12: 128}
        self.writes = []
        self.change_on_write = True
        self.sent_bad_packet = False
        self.closed = False

    async def start_notify(self, characteristic, callback):
        self.callback = callback

    async def write_gatt_char(self, char, data, response):
        key, value = data[4:6]
        self.writes.append((key, value))
        if value and self.change_on_write:
            self.values[key] = value
        # Write acknowledgements are not valid confirmation on their own.
        if not self.sent_bad_packet:
            self.callback(None, b"bad packet")
            self.sent_bad_packet = True
        self.callback(None, globals()["response"](key, self.values[key]))


class TestProtocol(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.client = FakeClient()
        self.session = protocol.Session(self.client)
        self.sleep = patch.object(protocol.asyncio, "sleep", new=AsyncMock())
        self.sleep.start()
        self.addCleanup(self.sleep.stop)

    def test_frames_and_validation(self):
        self.assertEqual(protocol.encode(1, 0).hex(), "5a5a06010100bc0d0a")
        self.assertEqual(protocol.encode(1, 1).hex(), "5a5a06010101bd0d0a")
        self.assertEqual(protocol.decode(response(0x12, 276)), (0x12, 276))
        corrupt = bytearray(response(1, 1)); corrupt[6] ^= 1
        self.assertIsNone(protocol.decode(corrupt))
        self.assertIsNone(protocol.decode(response(99, 1)))
        self.assertFalse(protocol.validate_field(1, 0))

    async def test_snapshot_is_reads_only(self):
        await self.session.start()
        snap = await self.session.snapshot()
        self.assertEqual((snap.power, snap.setpoint, snap.voltage), (2, 72, 12.8))
        self.assertTrue(all(value == 0 for key, value in self.client.writes))

    async def test_off_only_one_write_followed_by_two_reads(self):
        await self.session.start()
        await self.session.write_verified(protocol.POWER, 1)
        self.assertEqual(self.client.writes, [(1, 0), (1, 1), (1, 0), (1, 0)])

    async def test_already_off_sends_no_power_write(self):
        self.client.values[1] = 1
        await self.session.start()
        await self.session.write_verified(protocol.POWER, 1)
        self.assertEqual(self.client.writes, [(1, 0)])

    async def test_no_temp_or_mode_write_when_off(self):
        self.client.values[1] = 1
        await self.session.start()
        with self.assertRaises(protocol.ProtocolError):
            await self.session.write_verified(protocol.SETPOINT, 74)
        self.assertEqual(self.client.writes, [(1, 0)])

    async def test_mismatched_readback_is_failure_and_no_retry(self):
        self.client.change_on_write = False
        await self.session.start()
        with self.assertRaises(protocol.ProtocolError):
            await self.session.write_verified(protocol.POWER, 1)
        self.assertEqual(self.client.writes.count((1, 1)), 1)

    async def test_interlock_blocks_before_any_query(self):
        def denied():
            raise protocol.ProtocolError("ignition on")
        session = protocol.Session(self.client, denied)
        with self.assertRaises(protocol.ProtocolError):
            await session.start()
        self.assertEqual(self.client.writes, [])

    async def test_experimental_eco_write_is_rejected(self):
        await self.session.start()
        with self.assertRaises(ValueError):
            await self.session.write_verified(protocol.MODE, 4)
        self.assertEqual(self.client.writes, [])

    async def test_interlock_change_during_write_prevents_any_later_frame(self):
        gate = {"allowed": True}
        def check():
            if not gate["allowed"]:
                raise protocol.ProtocolError("ignition on")
        session = protocol.Session(self.client, check)
        await session.start()
        original = self.client.write_gatt_char
        async def changing_write(char, data, response):
            await original(char, data, response)
            if data[4:6] == bytes((1, 1)):
                gate["allowed"] = False
        self.client.write_gatt_char = changing_write
        with self.assertRaises(protocol.ProtocolError):
            await session.write_verified(protocol.POWER, 1)
        self.assertEqual(self.client.writes, [(1, 0), (1, 1)])

    async def test_optional_sensor_timeout_does_not_hide_valid_power(self):
        await self.session.start()
        original = self.client.write_gatt_char
        async def skip_outlet(char, data, response):
            if data[4] == protocol.OUTLET:
                self.client.writes.append((data[4], data[5]))
                return
            await original(char, data, response)
        self.client.write_gatt_char = skip_outlet
        with patch.object(protocol, "TIMEOUT", 0.005):
            snap = await self.session.snapshot()
        self.assertEqual(snap.power, 2)
        self.assertIsNone(snap.outlet)
        self.assertEqual(snap.voltage, 12.8)

    async def test_no_power_reply_prevents_off_write(self):
        await self.session.start()
        async def no_response(char, data, response):
            self.client.writes.append((data[4], data[5]))
        self.client.write_gatt_char = no_response
        with patch.object(protocol, "TIMEOUT", 0.005):
            with self.assertRaises(protocol.ProtocolError):
                await self.session.write_verified(protocol.POWER, 1)
        self.assertEqual(self.client.writes, [(1, 0)])

    async def test_command_snapshot_reuses_verified_core_and_skips_environment(self):
        await self.session.start()
        await self.session.write_verified(protocol.SETPOINT, 74)
        count = len(self.client.writes)
        snap = await self.session.command_snapshot(object())
        self.assertEqual(snap.setpoint, 74)
        self.assertEqual(snap.power, 2)
        self.assertEqual(self.client.writes[count:], [(protocol.MODE, 0), (protocol.FAN, 0)])
        self.assertNotIn('intake', snap.field_times)

    async def test_power_change_invalidates_previous_mode_read(self):
        self.client.values[1] = 1
        await self.session.start()
        await self.session.read(protocol.MODE)
        await self.session.write_verified(protocol.POWER, 2)
        self.client.values[2] = 2
        snap = await self.session.command_snapshot(object())
        self.assertEqual(snap.mode, 2)

    async def test_combined_order_uses_one_session_and_verifies_each_write(self):
        self.client.values[1] = 1
        await self.session.start()
        await self.session.write_verified(protocol.POWER, 2)
        await self.session.write_verified(protocol.MODE, 2)
        await self.session.write_verified(protocol.SETPOINT, 68)
        snap = await self.session.command_snapshot(object())
        self.assertEqual((snap.power, snap.mode, snap.setpoint), (2, 2, 68))
        self.assertEqual([w for w in self.client.writes if w[1]], [(1,2),(2,2),(3,68)])


if __name__ == "__main__":
    unittest.main()
