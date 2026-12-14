# Protocol register ledger

Sources: [BLE baseline](https://github.com/mtbboyz81/outequip-ble-ha/blob/3733449ca2cdb0c0dcadfdf14321867e32c68b0b/custom_components/outequip_ble/protocol.py); [older wired OutEquip protocol documentation](https://github.com/mtbboyz81/OutEquipAC/blob/main/protocol.md). The latter is candidate evidence, not a verified BLE capability list for every model.

BLE service FFE0, notify FFE1, write FFE2. Frames begin 5A 5A, then length, device type 01, key, value, additive checksum modulo 256, CR LF. Queries use value 0 according to the documented protocol. One request at a time; minimum spacing 450 ms; response wait 3 s. Existing write verification uses a 1.6 s settle, separate queries and 0.9 s between verification reads.

| Hex | Register | Candidate encoding | 0.2.0-dev.1 access |
|---|---|---|---|
| 01 | Power | 1 off, 2 on | Routine read; existing guarded write |
| 02 | Mode | 1 cool, 2 heat, 3 fan, 4 ECO, 5 sleep, 6 turbo, 7 wet (meaning uncertain) | Routine read; only 1–3 writable |
| 03 | Setpoint | Fahrenheit 60–86 accepted by baseline; wired documentation says 61–86 F or 17–30 C | Routine read; existing Fahrenheit-only write; resolve mismatch before broad release |
| 04 | Fan | 1–5, semantic mapping pending | Routine read; existing guarded write |
| 05 | Undervoltage | decivolts per wired documentation | Manual candidate capture only |
| 06 | Overvoltage | volts per wired documentation | Manual candidate capture only |
| 07 | Intake | signed Celsius | Routine read |
| 08 | Outlet | signed Celsius | Routine read |
| 0A | LCD | reported 0 on, 1 off when operating; zero query ambiguity | Manual candidate capture only |
| 10 | Swing | 1 off, 2 on | Manual candidate capture only |
| 12 | Voltage | decivolts; one or two byte value accepted | Routine read |
| 13 | Current | two-byte value documented; may always report zero | Manual candidate capture only; zero is not evidence of no current |
| 1C | Light | reported 1 on, 2 off; readback unreliable in wired notes | Manual candidate capture only |
| 42 | Active | factory app reportedly queries on connect, may write 1 if 2 returned | Manual candidate capture only; no initialization write |

Candidate values are captured as raw integers; invalid frames and no reply are not silently converted into zero. The capture explicitly requests a valid power response before scanning. It never attempts arbitrary registers, firmware updates, or protection changes. Candidate read semantics must still be confirmed on hardware; perform supervised testing with the factory remote available.

## Reported firmware quirks requiring hardware investigation

- Write replies may return the previously queried key. Two independent matching readbacks are required; there is still no transaction identifier, so a sufficiently late matching packet cannot be ruled out by software alone.
- Setpoint writes may fail on older firmware. Celsius/Fahrenheit mode identification is unresolved.
- Some older wired implementations report heat briefly engaging after off in heating mode. Do not assume this applies to the current unit; test on supervised equipment and investigate with actual power monitoring. No workaround added in this increment.
- LCD and integrated light encoding and readback may not reflect physical state. Confirm visually.
- No evidence yet establishes simultaneous BLE central support, current scaling, or wet mode meaning.
