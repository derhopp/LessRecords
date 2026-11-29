"""Per-label immediate purge button.

The button initiates the exact same scoped Recorder logic as the daily
scheduler. It never flips Simulation mode or applies a secondary approval.
"""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription

from .const import CONF_POLICIES, DOMAIN
from .entity import LabelPolicyEntity
from .manager import get_settings


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    """Expose one action button on every configured label device."""
    manager = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [PurgeNowButton(manager, label) for label in get_settings(entry)[CONF_POLICIES]]
    )


class PurgeNowButton(LabelPolicyEntity, ButtonEntity):
    """Start an immediate, label-scoped simulation or live purge."""

    _attr_icon = "mdi:play-circle-outline"

    def __init__(self, manager, label_id: str) -> None:
        super().__init__(manager, label_id, "purge_now", "Purge Now")
        self.entity_description = ButtonEntityDescription(
            key="purge_now",
            name="Purge Now",
            translation_key="purge_now",
            has_entity_name=True,
            entity_registry_enabled_default=True,
            entity_registry_visible_default=True,
        )

    async def async_press(self) -> None:
        """Schedule work immediately and return without waiting on Recorder."""
        self.manager.async_schedule_manual_run(self.label_id)
