"""Explicit state refresh and experimental read-only register capture."""
from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from .entity import OutEquipEntity

async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([RefreshButton(entry.runtime_data), CaptureButton(entry.runtime_data)])

class RefreshButton(OutEquipEntity, ButtonEntity):
    _attr_name = 'Refresh AC state'
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    def __init__(self, coordinator): super().__init__(coordinator, 'refresh')
    async def async_press(self): await self.coordinator.exchange()

class CaptureButton(OutEquipEntity, ButtonEntity):
    _attr_name = 'Capture experimental registers'
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False
    def __init__(self, coordinator): super().__init__(coordinator, 'capture_registers')
    async def async_press(self): await self.coordinator.exchange(capture=True)
