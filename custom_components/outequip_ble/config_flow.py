"""Manual configuration: never connect while adding the integration."""
from __future__ import annotations

import re
import probatio as vol
from homeassistant import config_entries

from .const import CONF_ADDRESS, CONF_IGNITION_ENTITY, CONF_POLL_SECONDS, DEFAULT_POLL_SECONDS, DOMAIN


def default_poll_seconds(defaults):
    """Recommend two-minute refresh only when an interlock is present."""
    if CONF_POLL_SECONDS in defaults:
        return defaults[CONF_POLL_SECONDS]
    return DEFAULT_POLL_SECONDS if defaults.get(CONF_IGNITION_ENTITY, "").strip() else 0


def schema(defaults=None):
    defaults = defaults or {}
    return vol.Schema({
        vol.Required(CONF_ADDRESS, default=defaults.get(CONF_ADDRESS, "")): str,
        vol.Optional(CONF_IGNITION_ENTITY, default=defaults.get(CONF_IGNITION_ENTITY, "")): str,
        vol.Required(CONF_POLL_SECONDS, default=default_poll_seconds(defaults)):
            vol.All(vol.Coerce(int), vol.Range(min=0, max=3600)),
    })


def options_schema(defaults):
    return vol.Schema({
        vol.Optional(CONF_IGNITION_ENTITY, default=defaults.get(CONF_IGNITION_ENTITY, "")): str,
        vol.Required(CONF_POLL_SECONDS, default=default_poll_seconds(defaults)):
            vol.All(vol.Coerce(int), vol.Range(min=0, max=3600)),
    })


def check(data):
    address = data[CONF_ADDRESS].strip().upper()
    ignition = data.get(CONF_IGNITION_ENTITY, "").strip()
    poll = data[CONF_POLL_SECONDS]
    if not re.fullmatch(r"(?:[0-9A-F]{2}:){5}[0-9A-F]{2}", address):
        return None, "invalid_address"
    if ignition and not re.fullmatch(r"binary_sensor\.[a-z0-9_]+", ignition):
        return None, "invalid_ignition"
    if poll and (poll < 60 or not ignition):
        return None, "poll_requires_ignition"
    return {CONF_ADDRESS: address, CONF_IGNITION_ENTITY: ignition, CONF_POLL_SECONDS: poll}, None


class OutEquipConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @staticmethod
    def async_get_options_flow(config_entry):
        return OutEquipOptionsFlow()

    async def async_step_user(self, user_input=None):
        errors = {}
        if user_input is not None:
            data, error = check(user_input)
            if error:
                errors["base"] = error
            else:
                await self.async_set_unique_id(data[CONF_ADDRESS])
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title="OutEquip AC", data=data)
        return self.async_show_form(step_id="user", data_schema=schema(user_input), errors=errors)


class OutEquipOptionsFlow(config_entries.OptionsFlow):
    async def async_step_init(self, user_input=None):
        defaults = {**self.config_entry.data, **self.config_entry.options}
        errors = {}
        if user_input is not None:
            checked, error = check({CONF_ADDRESS: defaults[CONF_ADDRESS], **user_input})
            if error:
                errors["base"] = error
                defaults.update(user_input)
            else:
                return self.async_create_entry(title="", data={
                    CONF_IGNITION_ENTITY: checked[CONF_IGNITION_ENTITY],
                    CONF_POLL_SECONDS: checked[CONF_POLL_SECONDS],
                })
        return self.async_show_form(step_id="init", data_schema=options_schema(defaults), errors=errors)
