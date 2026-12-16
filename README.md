# OutEquip BLE for Home Assistant

Experimental, unverified local Bluetooth control for compatible OutEquip air
conditioners. This project has not been tested against physical hardware or
loaded in a real Home Assistant instance. Do not rely on it for battery or
equipment protection.

The integration offers a climate entity, read-only AC telemetry, and a manual
refresh button. It defaults to no background polling; automatic polling requires
a verified ignition binary sensor that reports `off`. Each transaction opens a
BLE connection and then disconnects. A competing controller may be interrupted
or blocked because simultaneous-client support has not been verified.

ECO is not supported because its command semantics are unverified. Fan settings
are exposed as raw protocol levels. The integration includes no battery rules,
no automatic power-on, and no startup control commands. AC responses are
read back, but a response does not prove physical load or equipment behavior.

To test the protocol and coordinator with simulated devices, run
`python3 -m unittest discover -s tests -v`. Successful simulation does not
establish Home Assistant compatibility or hardware safety.

## 0.2.0-dev.1 development overlay

This development update adds conservative protocol-register metadata, an opt-in raw diagnostic capture, per-field freshness and communication diagnostics, bounded connection-establishment retry, failed-poll backoff, and transport counters. It adds no new setting writes. Automatic polling remains disabled by default and still requires a configured ignition interlock.

Candidate register values are raw and unverified. The capture button is disabled by default. Physical BLE behavior, Home Assistant runtime loading, controller coexistence, climate writes, and vehicle operation remain unvalidated. See [PROTOCOL.md](PROTOCOL.md), [VALIDATION.md](VALIDATION.md), and [ROADMAP.md](ROADMAP.md).

## 0.2.0-dev.2 guarded polling

When a verified ignition interlock is configured, the setup/options flow recommends a 120-second read-only refresh interval. Without an interlock, polling remains disabled. The five-minute freshness window allows a missed poll without immediately blanking the climate card. Polling and dial coexistence still require supervised hardware validation.

## 0.2.0-dev.5 latency candidate

Commands reuse verified same-session control readings and omit unrelated environmental queries when prior telemetry exists, keeping original field timestamps. `climate.set_temperature` may include `hvac_mode` to issue verified power, mode and target changes in one connection. Read-only polls yield at protocol checks to one waiting command; overlapping writes remain rejected, not replayed. Communication diagnostics report transaction phase timings in milliseconds. Dual readbacks, conservative delays and ignition interlock remain unchanged. Hardware latency and multi-client behavior require supervised validation; no persistent connection or independent dial transport yet.
