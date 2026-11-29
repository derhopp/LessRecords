"""Policy editing preserves per-device simulation state without approvals."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from custom_components.less_records import settings
from homeassistant.exceptions import HomeAssistantError


def fixture():
    entry = SimpleNamespace(
        data={
            "policies": {"heat": 7, "important": 365},
            "label_simulations": {"heat": False, "important": True},
            "label_boundaries": {"heat": False, "important": False},
            "policy_ids": {"heat": "stable-a", "important": "stable-b"},
        },
        options={},
    )
    hass = MagicMock()
    registry = SimpleNamespace(
        labels={
            "heat": SimpleNamespace(name="Heat"),
            "important": SimpleNamespace(name="Important"),
            "new": SimpleNamespace(name="New"),
        }
    )
    return hass, entry, registry


@pytest.mark.asyncio
async def test_retention_change_keeps_independent_simulation_modes():
    hass, entry, registry = fixture()
    with patch("custom_components.less_records.settings.lr.async_get", return_value=registry):
        await settings.async_update_policy(hass, entry, "heat", days=14)
    changed = hass.config_entries.async_update_entry.call_args.kwargs["options"]
    assert changed["policies"] == {"heat": 14, "important": 365}
    assert changed["label_simulations"] == {"heat": False, "important": True}
    assert changed["policy_ids"] == entry.data["policy_ids"]
    assert "label_approvals" not in changed


@pytest.mark.asyncio
async def test_label_change_keeps_mode_and_stable_device_identity():
    hass, entry, registry = fixture()
    with patch("custom_components.less_records.settings.lr.async_get", return_value=registry):
        await settings.async_update_policy(hass, entry, "heat", new_label_id="new")
    changed = hass.config_entries.async_update_entry.call_args.kwargs["options"]
    assert changed["policies"] == {"important": 365, "new": 7}
    assert changed["policy_ids"]["new"] == "stable-a"
    assert changed["label_simulations"] == {"important": True, "new": False}


@pytest.mark.asyncio
async def test_cannot_retarget_to_existing_label():
    hass, entry, registry = fixture()
    with (
        patch("custom_components.less_records.settings.lr.async_get", return_value=registry),
        pytest.raises(HomeAssistantError, match="already"),
    ):
        await settings.async_update_policy(hass, entry, "heat", new_label_id="important")
    hass.config_entries.async_update_entry.assert_not_called()


@pytest.mark.asyncio
async def test_boundary_change_requires_no_new_approval():
    hass, entry, registry = fixture()
    with patch("custom_components.less_records.settings.lr.async_get", return_value=registry):
        await settings.async_update_policy(hass, entry, "heat", boundary=True)
    changed = hass.config_entries.async_update_entry.call_args.kwargs["options"]
    assert changed["label_boundaries"]["heat"] is True
    assert changed["label_simulations"] == {"heat": False, "important": True}


@pytest.mark.asyncio
async def test_switch_off_persists_without_any_approval():
    hass, entry, registry = fixture()
    entry.data["label_simulations"]["heat"] = True
    await settings.async_set_simulation(hass, entry, "heat", False)
    changed = hass.config_entries.async_update_entry.call_args.kwargs["options"]
    assert changed["label_simulations"] == {"heat": False, "important": True}
    hass.services.async_call.assert_not_called()


def test_only_new_devices_default_to_simulation():
    cfg = {"policies": {"heat": 7, "new": 14}, "label_simulations": {"heat": False}}
    changed = settings.reconcile_simulations(cfg)
    assert changed["label_simulations"] == {"heat": False, "new": True}
    assert settings.is_simulation({"policies": {"heat": 7}}, "heat") is True
