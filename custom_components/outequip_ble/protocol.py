"""OutEquip transaction protocol, derived from a device controller.

Nothing here owns a BLE connection or retries a failed operation.  A caller
must serialize sessions, enforce any dial interlock and close the connection.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
import time
from typing import Callable

SERVICE_UUID = "0000ffe0-0000-1000-8000-00805f9b34fb"
RX_UUID = "0000ffe1-0000-1000-8000-00805f9b34fb"
TX_UUID = "0000ffe2-0000-1000-8000-00805f9b34fb"
POWER, MODE, SETPOINT, FAN, INTAKE, OUTLET, VOLTAGE = 1, 2, 3, 4, 7, 8, 0x12
FIELDS = (POWER, MODE, SETPOINT, FAN, INTAKE, OUTLET, VOLTAGE)
TIMEOUT = 3.0
MIN_GAP = 0.45
SETTLE = 1.6  # discard write acknowledgements before the first verification read


class ProtocolError(Exception):
    """No trustworthy response, or an unsafe/unconfirmed operation."""


def encode(key: int, value: int = 0) -> bytes:
    if key not in FIELDS or not 0 <= value <= 255:
        raise ValueError("unsupported field or value")
    prefix = bytes((0x5A, 0x5A, 6, 1, key, value))
    return prefix + bytes((sum(prefix) & 0xFF, 0x0D, 0x0A))


def decode(data: bytes) -> tuple[int, int] | None:
    if len(data) not in (9, 10):
        return None
    if (data[:2] != b"\x5a\x5a" or data[2] != len(data) - 3 or data[3] != 1
            or data[-2:] != b"\r\n" or (sum(data[:-3]) & 0xFF) != data[-3]):
        return None
    key = data[4]
    if key not in FIELDS or (len(data) == 10 and key != VOLTAGE):
        return None
    value = (data[5] << 8 | data[6]) if len(data) == 10 else data[5]
    return key, value


def validate_field(key: int, value: int) -> bool:
    if key == POWER:
        return value in (1, 2)
    if key == MODE:
        return 1 <= value <= 7  # read-only recognition; writes below are narrower
    if key == SETPOINT:
        return 60 <= value <= 86
    if key == FAN:
        return 1 <= value <= 5
    if key in (INTAKE, OUTLET):
        signed = value if value < 128 else value - 256
        return -50 <= signed <= 100
    if key == VOLTAGE:
        return 0 < value < 1000
    return False


@dataclass(frozen=True)
class Snapshot:
    power: int
    mode: int | None
    setpoint: int | None
    fan: int | None
    intake: int | None
    outlet: int | None
    voltage: float | None
    observed_at: float


class Session:
    """Single request at a time; ignore unrelated and unsolicited packets."""

    def __init__(self, client, check_allowed: Callable[[], None] = lambda: None):
        self.client = client
        self.check_allowed = check_allowed
        self._queue: asyncio.Queue[bytes] = asyncio.Queue()
        self._last_tx = 0.0
        self._tx = None
        self._response = True

    async def start(self) -> None:
        self.check_allowed()
        service = self.client.services.get_service(SERVICE_UUID)
        if service is None:
            raise ProtocolError("Expected OutEquip BLE service was not found")
        rx, self._tx = service.get_characteristic(RX_UUID), service.get_characteristic(TX_UUID)
        if rx is None or self._tx is None or not ({"notify", "indicate"} & set(rx.properties)):
            raise ProtocolError("Expected OutEquip BLE characteristics were not found")
        props = set(self._tx.properties)
        if "write" in props:
            self._response = True
        elif "write-without-response" in props:
            self._response = False
        else:
            raise ProtocolError("OutEquip TX characteristic is not writable")
        await self.client.start_notify(rx, lambda _sender, data: self._queue.put_nowait(bytes(data)))

    async def _send(self, key: int, value: int, *, drain: bool = False) -> None:
        self.check_allowed()
        await asyncio.sleep(max(0, MIN_GAP - (time.monotonic() - self._last_tx)))
        self.check_allowed()
        if drain:
            self._drain()
        self._last_tx = time.monotonic()
        await self.client.write_gatt_char(self._tx, encode(key, value), response=self._response)

    def _drain(self) -> None:
        while not self._queue.empty():
            self._queue.get_nowait()

    async def read(self, key: int) -> int:
        await self._send(key, 0, drain=True)
        deadline = time.monotonic() + TIMEOUT
        while True:
            self.check_allowed()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ProtocolError(f"Timed out reading field {key}")
            try:
                raw = await asyncio.wait_for(self._queue.get(), remaining)
            except TimeoutError as err:
                raise ProtocolError(f"Timed out reading field {key}") from err
            packet = decode(raw)
            if packet is None or packet[0] != key:
                continue
            if not validate_field(*packet):
                raise ProtocolError(f"Invalid response for field {key}")
            return packet[1]

    async def write_verified(self, key: int, value: int) -> None:
        allowed = {POWER: (1, 2), MODE: (1, 2, 3), FAN: (1, 2, 3, 4, 5)}
        if key == SETPOINT:
            valid = 60 <= value <= 86
        else:
            valid = value in allowed.get(key, ())
        if not valid:
            raise ValueError("unverified or unsupported write")
        if key != POWER and await self.read(POWER) != 2:
            raise ProtocolError("AC is off; dependent command was not sent")
        if await self.read(key) == value:
            return
        self._drain()
        await self._send(key, value)
        # The ACK may echo any key and is never treated as verification.
        await asyncio.sleep(SETTLE)
        first = await self.read(key)
        await asyncio.sleep(0.9)
        second = await self.read(key)
        if first != value or second != value:
            raise ProtocolError(f"Field {key} change was not confirmed")

    async def snapshot(self) -> Snapshot:
        started_at = time.monotonic()
        readings = {POWER: await self.read(POWER)}
        for key in FIELDS[1:]:
            try:
                readings[key] = await self.read(key)
            except ProtocolError:
                # Re-check the interlock: never conceal a stop signal as a missing field.
                self.check_allowed()
                readings[key] = None
                await asyncio.sleep(0.9)  # isolate a late reply before the next query
        def signed(value):
            return None if value is None else value if value < 128 else value - 256
        voltage = readings[VOLTAGE]
        return Snapshot(readings[POWER], readings[MODE], readings[SETPOINT], readings[FAN],
                        signed(readings[INTAKE]), signed(readings[OUTLET]),
                        voltage / 10.0 if voltage is not None else None, started_at)
