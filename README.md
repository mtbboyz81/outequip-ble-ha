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
