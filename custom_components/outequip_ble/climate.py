"""Climate controls; only a user-invoked action can write equipment state."""
from homeassistant.components.climate import ClimateEntity, ClimateEntityFeature, HVACMode
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.exceptions import HomeAssistantError

from .entity import OutEquipEntity
from .protocol import FAN, MODE, POWER, SETPOINT

MODES = {1: HVACMode.COOL, 2: HVACMode.HEAT, 3: HVACMode.FAN_ONLY}
MODE_TO_RAW = {value: key for key, value in MODES.items()}
FANS = {n: f"Raw level {n}" for n in range(1, 6)}


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([OutEquipClimate(entry.runtime_data)])


class OutEquipClimate(OutEquipEntity, ClimateEntity):
    _attr_name = None
    _attr_native_temperature_unit = UnitOfTemperature.FAHRENHEIT
    _attr_min_temp = 60
    _attr_max_temp = 86
    _attr_target_temperature_step = 1
    _attr_hvac_modes = [HVACMode.OFF, HVACMode.COOL, HVACMode.HEAT, HVACMode.FAN_ONLY]
    _attr_fan_modes = list(FANS.values())
    _attr_supported_features = (ClimateEntityFeature.TARGET_TEMPERATURE |
                                ClimateEntityFeature.FAN_MODE |
                                ClimateEntityFeature.TURN_OFF)

    def __init__(self, coordinator):
        super().__init__(coordinator, "climate")

    @property
    def available(self):
        # Advertising is not evidence that power, mode or GATT are working.
        return self.coordinator.advertised or self.coordinator.fresh

    @property
    def hvac_mode(self):
        data = self.coordinator.data if self.coordinator.fresh else None
        return None if data is None else HVACMode.OFF if data.power == 1 else MODES.get(data.mode)

    @property
    def native_current_temperature(self):
        data = self.coordinator.data if self.coordinator.fresh else None
        return None if data is None or data.intake is None else data.intake * 9 / 5 + 32

    @property
    def native_target_temperature(self):
        data = self.coordinator.data if self.coordinator.fresh else None
        return None if data is None else data.setpoint

    @property
    def fan_mode(self):
        data = self.coordinator.data if self.coordinator.fresh else None
        return None if data is None else FANS.get(data.fan)

    @property
    def extra_state_attributes(self):
        data = self.coordinator.data if self.coordinator.fresh else None
        return {"raw_mode": data.mode if data else None,
                "state_fresh": self.coordinator.fresh,
                "last_error": self.coordinator.last_error}

    async def async_set_hvac_mode(self, hvac_mode):
        if hvac_mode != HVACMode.OFF and hvac_mode not in MODE_TO_RAW:
            raise HomeAssistantError("Unsupported HVAC mode")

        async def operation(session):
            if hvac_mode == HVACMode.OFF:
                await session.write_verified(POWER, 1)
                return
            # A request for an active mode is an explicit request to turn on.
            await session.write_verified(POWER, 2)
            await session.write_verified(MODE, MODE_TO_RAW[hvac_mode])
        await self.coordinator.exchange(operation)

    async def async_turn_off(self):
        await self.async_set_hvac_mode(HVACMode.OFF)

    async def async_set_temperature(self, **kwargs):
        temperature = kwargs.get(ATTR_TEMPERATURE)
        if temperature is None or int(temperature) != temperature or not 60 <= temperature <= 86:
            raise HomeAssistantError("Temperature must be a whole number from 60 to 86 °F")
        async def operation(session):
            await session.write_verified(SETPOINT, int(temperature))
        await self.coordinator.exchange(operation)

    async def async_set_fan_mode(self, fan_mode):
        raw = next((key for key, value in FANS.items() if value == fan_mode), None)
        if raw is None:
            raise HomeAssistantError("Unknown raw fan level")
        async def operation(session):
            await session.write_verified(FAN, raw)
        await self.coordinator.exchange(operation)
