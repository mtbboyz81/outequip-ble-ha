"""Only values from a completed recent session are published."""
from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import UnitOfElectricPotential, UnitOfTemperature

from .entity import OutEquipEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([
        OutEquipSensor(entry.runtime_data, "intake", "Intake temperature",
                       SensorDeviceClass.TEMPERATURE, UnitOfTemperature.CELSIUS),
        OutEquipSensor(entry.runtime_data, "outlet", "Outlet temperature",
                       SensorDeviceClass.TEMPERATURE, UnitOfTemperature.CELSIUS),
        OutEquipSensor(entry.runtime_data, "voltage", "AC supply voltage",
                       SensorDeviceClass.VOLTAGE, UnitOfElectricPotential.VOLT),
    ])


class OutEquipSensor(OutEquipEntity, SensorEntity):
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator, field, name, device_class, unit):
        super().__init__(coordinator, field)
        self.field = field
        self._attr_name = name
        self._attr_device_class = device_class
        self._attr_native_unit_of_measurement = unit

    @property
    def available(self):
        return self.coordinator.fresh

    @property
    def native_value(self):
        return getattr(self.coordinator.data, self.field) if self.coordinator.fresh else None
