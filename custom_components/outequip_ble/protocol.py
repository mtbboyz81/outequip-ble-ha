"""OutEquip BLE framing and conservative, serialized transactions."""
from __future__ import annotations
import asyncio
from dataclasses import dataclass, field
import time
from typing import Callable

SERVICE_UUID = "0000ffe0-0000-1000-8000-00805f9b34fb"
RX_UUID = "0000ffe1-0000-1000-8000-00805f9b34fb"
TX_UUID = "0000ffe2-0000-1000-8000-00805f9b34fb"
POWER, MODE, SETPOINT, FAN, INTAKE, OUTLET, VOLTAGE = 1, 2, 3, 4, 7, 8, 0x12
UNDERVOLT, OVERVOLT, LCD, SWING, CURRENT, LIGHT, ACTIVE = 5, 6, 10, 16, 19, 28, 66
FIELDS = (POWER, MODE, SETPOINT, FAN, INTAKE, OUTLET, VOLTAGE)
CANDIDATES = (UNDERVOLT, OVERVOLT, LCD, SWING, CURRENT, LIGHT, ACTIVE)
TIMEOUT, MIN_GAP, SETTLE = 3.0, 0.45, 1.6

@dataclass(frozen=True)
class Register:
    name: str
    widths: tuple[int, ...] = (1,)
    writable: bool = False
    candidate: bool = False

REGISTERS = {
    POWER: Register('power', writable=True), MODE: Register('mode', writable=True),
    SETPOINT: Register('setpoint', writable=True), FAN: Register('fan', writable=True),
    INTAKE: Register('intake'), OUTLET: Register('outlet'), VOLTAGE: Register('voltage', (1, 2)),
    UNDERVOLT: Register('undervoltage', candidate=True), OVERVOLT: Register('overvoltage', candidate=True),
    LCD: Register('lcd', candidate=True), SWING: Register('swing', candidate=True),
    CURRENT: Register('current', (1, 2), candidate=True), LIGHT: Register('light', candidate=True),
    ACTIVE: Register('active', candidate=True),
}

class ProtocolError(Exception):
    """No trustworthy response or blocked operation."""


def valid_write(key, value):
    if key == SETPOINT:
        return 60 <= value <= 86
    return value in {POWER: (1, 2), MODE: (1, 2, 3), FAN: (1, 2, 3, 4, 5)}.get(key, ())


def encode(key: int, value: int = 0) -> bytes:
    if key not in REGISTERS or not isinstance(value, int) or (value != 0 and not valid_write(key, value)):
        raise ValueError('unsupported field or value')
    prefix = bytes((0x5A, 0x5A, 6, 1, key, value))
    return prefix + bytes((sum(prefix) & 255, 13, 10))


def decode(data: bytes) -> tuple[int, int] | None:
    if len(data) not in (9, 10):
        return None
    if (data[:2] != b'\x5a\x5a' or data[2] != len(data)-3 or data[3] != 1
            or data[-2:] != b'\r\n' or (sum(data[:-3]) & 255) != data[-3]):
        return None
    key = data[4]
    if key not in REGISTERS or len(data)-8 not in REGISTERS[key].widths:
        return None
    return key, int.from_bytes(data[5:-3], 'big')


def validate_field(key: int, value: int) -> bool:
    if key == POWER: return value in (1, 2)
    if key == MODE: return 1 <= value <= 7
    if key == SETPOINT: return 60 <= value <= 86  # unchanged until unit handling is verified
    if key == FAN: return 1 <= value <= 5
    if key in (INTAKE, OUTLET): return -50 <= (value if value < 128 else value-256) <= 100
    if key == VOLTAGE: return 0 < value < 1000
    # Candidate values are raw observations, NOT validated physical states.
    if key in CANDIDATES: return 0 <= value <= (65535 if key == CURRENT else 255)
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
    field_times: dict[str, float] = field(default_factory=dict)


class Session:
    def __init__(self, client, check_allowed: Callable[[], None] = lambda: None):
        self.client, self.check_allowed = client, check_allowed
        self._queue: asyncio.Queue[bytes] = asyncio.Queue(maxsize=128)
        self._last_tx = 0.0
        self.readings = {}
        self.field_times = {}
        self._tx = None
        self._response = True
        self.stats = dict(frames_tx=0, frames_rx=0, invalid_frames=0, unrelated_frames=0, timeouts=0, dropped_frames=0)

    def _notify(self, _sender, data):
        self.stats['frames_rx'] += 1
        if self._queue.full():
            self.stats['dropped_frames'] += 1
            return
        self._queue.put_nowait(bytes(data))

    async def start(self):
        self.check_allowed()
        service = self.client.services.get_service(SERVICE_UUID)
        if service is None: raise ProtocolError('Expected OutEquip BLE service was not found')
        rx, self._tx = service.get_characteristic(RX_UUID), service.get_characteristic(TX_UUID)
        if rx is None or self._tx is None or not ({'notify', 'indicate'} & set(rx.properties)):
            raise ProtocolError('Expected OutEquip BLE characteristics were not found')
        props = set(self._tx.properties)
        if 'write' in props: self._response = True
        elif 'write-without-response' in props: self._response = False
        else: raise ProtocolError('OutEquip TX characteristic is not writable')
        await self.client.start_notify(rx, self._notify)

    def _drain(self):
        while not self._queue.empty(): self._queue.get_nowait()

    async def _send(self, key, value, *, drain=False):
        self.check_allowed()
        await asyncio.sleep(max(0, MIN_GAP-(time.monotonic()-self._last_tx)))
        self.check_allowed()
        if drain: self._drain()
        self._last_tx = time.monotonic()
        self.stats['frames_tx'] += 1
        await self.client.write_gatt_char(self._tx, encode(key, value), response=self._response)

    async def read(self, key):
        await self._send(key, 0, drain=True)
        deadline = time.monotonic()+TIMEOUT
        while True:
            self.check_allowed()
            remaining = deadline-time.monotonic()
            try:
                if remaining <= 0: raise TimeoutError
                raw = await asyncio.wait_for(self._queue.get(), remaining)
            except TimeoutError as err:
                self.stats['timeouts'] += 1
                raise ProtocolError(f'Timed out reading field {key}') from err
            self.check_allowed()
            packet = decode(raw)
            if packet is None:
                self.stats['invalid_frames'] += 1
                continue
            if packet[0] != key:
                self.stats['unrelated_frames'] += 1
                continue
            if not validate_field(*packet): raise ProtocolError(f'Invalid response for field {key}')
            self.readings[key] = packet[1]
            self.field_times[REGISTERS[key].name] = time.monotonic()
            return packet[1]

    async def write_verified(self, key, value):
        if not valid_write(key, value): raise ValueError('unverified or unsupported write')
        if key != POWER and await self.read(POWER) != 2:
            raise ProtocolError('AC is off; dependent command was not sent')
        if await self.read(key) == value: return
        # Changed power/mode may alter dependent settings; discard pre-write observations.
        invalidate = FIELDS if key in (POWER, MODE) else (key,)
        for field in invalidate:
            self.readings.pop(field, None)
            self.field_times.pop(REGISTERS[field].name, None)
        self._drain()
        await self._send(key, value)
        await asyncio.sleep(SETTLE)
        first = await self.read(key)
        await asyncio.sleep(0.9)
        second = await self.read(key)
        if first != value or second != value: raise ProtocolError(f'Field {key} change was not confirmed')

    async def snapshot(self, *, reuse=False, core_only=False):
        readings, times = {}, {}
        for key in FIELDS:
            if core_only and key not in (POWER, MODE, SETPOINT, FAN):
                readings[key] = None
                continue
            try:
                self.check_allowed()
                readings[key] = self.readings[key] if reuse and key in self.readings else await self.read(key)
                times[REGISTERS[key].name] = self.field_times[REGISTERS[key].name]
            except ProtocolError:
                self.check_allowed()
                if key == POWER: raise
                readings[key] = None
                await asyncio.sleep(0.9)
        def signed(v): return None if v is None else v if v < 128 else v-256
        voltage = readings[VOLTAGE]
        return Snapshot(readings[POWER], readings[MODE], readings[SETPOINT], readings[FAN],
                        signed(readings[INTAKE]), signed(readings[OUTLET]),
                        None if voltage is None else voltage/10, times['power'], times)

    async def command_snapshot(self, previous):
        # Reuse only this transaction's verified observations. Prior environmental
        # data retains original timestamps in the coordinator, never refreshed by writes.
        return await self.snapshot(reuse=True, core_only=previous is not None)

    async def capture_candidates(self):
        """Explicit diagnostics only. Never initialize or write candidate registers."""
        result = {}
        for key in CANDIDATES:
            self.check_allowed()
            name = f'0x{key:02X}_{REGISTERS[key].name}'
            try:
                result[name] = {'raw': await self.read(key), 'status': 'unverified'}
            except ProtocolError as err:
                self.check_allowed()
                result[name] = {'raw': None, 'status': str(err)}
                await asyncio.sleep(0.9)
        return result
