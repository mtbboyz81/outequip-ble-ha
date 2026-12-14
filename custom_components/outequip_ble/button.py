"""Manual query; no change to AC operating settings."""
from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from .entity import OutEquipEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([RefreshButton(entry.runtime_data)])


class RefreshButton(OutEquipEntity, ButtonEntity):
    _attr_name = "Refresh AC state"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator):
        super().__init__(coordinator, "refresh")

    async def async_press(self):
        await self.coordinator.exchange()
