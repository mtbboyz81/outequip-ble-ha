DOMAIN = "outequip_ble"
CONF_ADDRESS = "address"
CONF_IGNITION_ENTITY = "ignition_entity"
CONF_POLL_SECONDS = "poll_seconds"
# Recommended supervised refresh interval. The config flow only applies this
# default when a verified ignition interlock is configured; otherwise polling
# remains disabled.
DEFAULT_POLL_SECONDS = 120
STALE_SECONDS = 300
