# OutEquip BLE development roadmap

Baseline: public `mtbboyz81/outequip-ble-ha`, commit `3733449ca2cdb0c0dcadfdf14321867e32c68b0b`, version 0.1.0. On December 14, 2026 the project owner reported successful installation, manual refresh, and correct status on physical equipment. This establishes read-path feasibility, not physical validation of all writes.

| Version | Deliverable | Exit criterion |
|---|---|---|
| 0.1.0 | BLE proof of concept | Manual refresh and status observed on actual unit (owner-reported) |
| 0.2.0 | Reliable transport and diagnostic reads | Automatic polling with interlock, failure recovery, freshness and diagnostics verified in HA and on unit |
| 0.3.0 | Complete climate control | Power, cool, heat, fan, ECO, sleep, turbo, fan mapping, units and swing individually validated; dry mode only if confirmed |
| 0.4.0 | Peripherals | LCD, light, protection telemetry, current availability validated; no protection writes without separate review |
| 0.5.0 | Controller coexistence | Factory remote synchronization, explicit BLE ownership/handoff, standalone dial fallback, Bluetooth proxy tests, measured standby impact |
| 0.9.0 | Public beta | Discovery, capability detection, supported model matrix, actual HA library tests, HACS release/install/update testing |
| 1.0.0 | Production | Documented verified features, stable entity identities, extended hardware validation and no unintended commands |

## Current development boundary — 2026-12-16

Dev.5 is the current observed installation baseline on one unit. Repeated live polls, HA loading and combined climate capability have been observed; owner-supervised start/cancel reported. Full physical validation and independent timeout remain open. Retain per-transaction BLE ownership and ignition safeguards until a single local control owner and handoff have been verified. Priority scheduling is now implemented for a waiting command; persistent connection, proxy/coexistence, ECO and broader register support are not established. See VALIDATION.md.

## 0.2.0 development increment 1 (historical)

Implemented in overlay: complete known register registry, opt-in candidate capture, protocol counters, field ages, bounded connection-establishment retry, failed-poll backoff, no automatic command replay, and a guarded 120-second recommended polling interval when a trusted ignition binary sensor is configured. Without an interlock, polling remains disabled. Freshness expires at 300 seconds, allowing a missed two-minute poll without immediately blanking the climate card. Manual requests during a transaction are still rejected rather than queued; priority scheduling is deferred until coexistence is validated. Candidate captures are separate from routine refresh and only expose raw readings. No new writes.

Next increments: hardware results, real HA integration test suite, session timing measurements, Bluetooth proxy compatibility, safe command priority, adaptive polling, sanitized downloadable diagnostics, automatic discovery and model-specific feature gates. Review the HA-supported connection helper before replacing direct BleakClient usage. Do not add undocumented dependencies without checking installed HA runtime compatibility.

## Design constraints

- Equipment readback is authoritative; a write acknowledgment is not proof of operation. Physical behavior must be checked separately.
- Setup, polling, recovery and diagnostics must not send setting writes. Never replay stale command intents after connection failure.
- Keep factory protection independent. Do not expose unrestricted raw writes to HA.
- Preserve existing entity unique IDs and standalone physical dial control. Coordinate BLE ownership before using multiple central clients.
- Vehicle-specific battery and ignition automations belong in HA configuration, not hardcoded into a public general-purpose integration.
- Prior Elecrow findings should be imported with source logs and confidence labels. No old test log or firmware has been independently recovered for this increment.
