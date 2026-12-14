"""Telemetry plus an opt-in diagnostic capture, not inferred equipment states."""
from datetime import datetime, timezone
from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import EntityCategory, UnitOfElectricPotential, UnitOfTemperature
from .entity import OutEquipEntity

async def async_setup_entry(hass, entry, async_add_entities):
    c = entry.runtime_data
    async_add_entities([
        OutEquipSensor(c, 'intake', 'Intake temperature', SensorDeviceClass.TEMPERATURE, UnitOfTemperature.CELSIUS),
        OutEquipSensor(c, 'outlet', 'Outlet temperature', SensorDeviceClass.TEMPERATURE, UnitOfTemperature.CELSIUS),
        OutEquipSensor(c, 'voltage', 'AC supply voltage', SensorDeviceClass.VOLTAGE, UnitOfElectricPotential.VOLT),
        CommunicationSensor(c), CandidateSensor(c),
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
    def available(self): return self.coordinator.value(self.field) is not None
    @property
    def native_value(self): return self.coordinator.value(self.field)

class CommunicationSensor(OutEquipEntity, SensorEntity):
    _attr_name = 'Last successful state refresh'
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    def __init__(self, coordinator): super().__init__(coordinator, 'communication')
    @property
    def available(self): return True
    @property
    def native_value(self):
        t = self.coordinator.last_success
        return datetime.fromtimestamp(t, timezone.utc) if t is not None else None
    @property
    def extra_state_attributes(self):
        c = self.coordinator
        # Ages are derived from actual field observations, not the last session time.
        ages = {k: c.field_age(k) for k in ('power','mode','setpoint','fan','intake','outlet','voltage')}
        return {**c.stats, 'last_error': c.last_error, 'freshness_limit_seconds': c.freshness_limit,
                'field_age_seconds': {k: None if v is None else round(v) for k,v in ages.items()}}

class CandidateSensor(OutEquipEntity, SensorEntity):
    _attr_name = 'Experimental register capture'
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    def __init__(self, coordinator): super().__init__(coordinator, 'register_capture')
    @property
    def available(self): return True
    @property
    def native_value(self):
        t = self.coordinator.last_capture
        return datetime.fromtimestamp(t, timezone.utc) if t is not None else None
    @property
    def extra_state_attributes(self): return {'registers': self.coordinator.candidates, 'interpretation': 'raw, unverified'}
