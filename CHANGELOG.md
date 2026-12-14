sed: custom-integrations/outequip/CHANGELOG.md: No such file or directory
# Changelog

## 0.2.0-dev.1 — 2026-12-14

- Add typed descriptions for 14 documented protocol registers. Preserve existing four writable registers and write verification.
- Add disabled-by-default experimental register capture button and timestamped raw diagnostic sensor.
- Preserve last successful sensor observation times through partial read-only refreshes; never reuse missing climate controls in a new snapshot or publish old state after an uncertain command. Last known data expires at five minutes.
- Retry connection establishment once after successful cleanup; no operation replay. Apply bounded poll-failure backoff.
- Track frame counts, timeouts, connection attempts, dropped frames, session outcomes and field ages.
- Keep ignition interlock, setup-without-connection behavior, manual polling default, and existing entity unique identifiers.
- Add 17 stand-alone simulation tests and hardware validation plan.
- This is a development overlay, not a validated HACS release. No actual HA runtime or BLE device was available in the development environment.

## 0.1.0

Initial public integration. Owner reported successful HA manual refresh and correct state on December 14, 2026. Remaining commands and operating conditions not independently validated.
