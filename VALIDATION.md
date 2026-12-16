# Validation record and hardware test plan

## Current evidence — 2026-12-16

Dev.5 (source baseline cfeb27896f82a150a61b7b01e339f47e893d055b) has been loaded on an owner HA installation. Live status confirmed combined-climate capability, fresh telemetry and repeated successful BLE sessions and frame exchanges. Owner reported a supervised combined preconditioning start and manual cancellation. This supports a limited read/control feasibility result, not independent physical verification of every register, long-duration reliability, multi-client operation, local shutdown during HA failure, or a certified safety controller. No private installation details are published here. The tests below remain a staged commissioning plan, not a completed checklist.

## Historical evidence

- 0.1.0 physical read test: project owner reports correct status after pressing manual refresh, 2026-12-14.
- 0.2.0-dev.1: Python source compilation and 17 newly added host-side simulation tests executed locally. See TEST_RESULTS.txt. HA interfaces are minimal test stubs, not the real HA libraries. The existing baseline tests need to be rerun in the local repository with their dependencies.
- At dev.1 these were not yet validated: candidate BLE reads, automatic polling, HA entity loading, retries on real adapters, standby current, controller handoff, all physical writes, proxy compatibility. Later read/runtime evidence above supersedes the first three as blanket unknowns. No old Elecrow logs were directly reviewed in this increment.

## Hardware test sequence

Keep factory remote available; supervise the unit. Preserve the working 0.1.0 integration and configuration for rollback. Avoid simultaneous dial/app BLE connections until verified. Do not use candidate reads or climate automation on unattended equipment in this development stage.

| Test | Action | Pass criteria | Record |
|---|---|---|---|
| A | Install overlay on test branch, restart HA with polling disabled | Existing device and entity IDs unchanged; no setup BLE traffic or state changes | HA version, logs |
| B | Press existing refresh button three times | Correct status, temperatures and voltage; disconnects after each transaction | Timestamp, field ages, diagnostic counters |
| C | Change remote setting while HA disconnected, refresh again | State follows equipment; no write frames from HA refresh | Before/after raw values |
| D | Enable experimental capture button in device entities; press once with AC off | Raw response or explicit error for each candidate; no equipment change | Diagnostic sensor attributes and physical observation |
| E | Repeat capture while operating normally; change LCD/swing/light only with factory remote and repeat | Candidate values correlate with observed setting; record mismatches without assuming semantics | Raw before/after values, mode, hardware version |
| F | Enable 120 s polling only with verified ignition sensor off and dial BLE disconnected | Three or more successful polls, no changes; verify on/unknown stops new sessions | Poll counts, field ages, current draw |
| G | Disconnect or disable BLE adapter during read-only polling; restore | Poll backs off and recovers; last known values retain original ages and expire | Errors, timestamps, recovery latency |
| H | Test a normal manual climate change separately, after verifying factory behavior | Independent readback matches and physical behavior matches; no repeated write after failure | Command, observed state, current |
| I | Leave parked system supervised for 30 minutes off, comparing polling disabled vs enabled | Measure possible standby penalty; no unintended wake/operation | SmartShunt current, AC state |

Stop on unexpected heating/cooling, protection changes, ambiguous control state, or unexpected controller conflict. Restore normal factory settings using the remote. For failures, disable polling, restore the previous integration files, and restart HA. No production automation until successful hardware validation.

## Test report template

Date / HA version / device model / firmware (if known) / adapter / dial connected? / ignition state / unit power and mode / test ID / expected / actual / raw observations / physical observation / pass-fail / follow-up issue.
