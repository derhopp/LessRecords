"""Integration gear contains only the add-purge-device form, no approval."""

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from custom_components.less_records.config_flow import LessRecordsOptionsFlow


@pytest.fixture
def editor(hass):
    entry = SimpleNamespace(
        data={
            "policies": {"heat": 7, "power": 90},
            "run_time": "06:30:00",
            "audit_log": True,
            "label_simulations": {"heat": False, "power": True},
            "label_boundaries": {"heat": False, "power": False},
        },
        options={},
    )
    flow = LessRecordsOptionsFlow(entry)
    flow.hass = hass
    registry = SimpleNamespace(
        labels={
            "heat": SimpleNamespace(name="Heating"),
            "power": SimpleNamespace(name="Energy"),
            "added": SimpleNamespace(name="Added"),
        }
    )
    with patch(
        "custom_components.less_records.config_flow.lr.async_get",
        return_value=registry,
    ):
        yield flow, entry


@pytest.mark.asyncio
async def test_gear_opens_only_add_form(editor):
    flow, _ = editor
    form = await flow.async_step_init()
    assert form["type"] == "form"
    assert form["step_id"] == "init"
    assert {key.schema for key in form["data_schema"].schema} == {
        "label", "keep_days"
    }
    assert not hasattr(flow, "async_step_confirm")
    assert not hasattr(flow, "async_step_activate")


@pytest.mark.asyncio
async def test_add_is_immediate_and_new_simulation_defaults_on(editor):
    flow, entry = editor
    result = await flow.async_step_init({"label": "added", "keep_days": 14})
    assert result["type"] == "create_entry"
    cfg = result["data"]
    assert cfg["policies"] == {"heat": 7, "power": 90, "added": 14}
    assert cfg["label_simulations"] == {
        "heat": False, "power": True, "added": True
    }
    assert cfg["label_boundaries"]["added"] is False
    assert cfg["run_time"] == entry.data["run_time"]
    assert cfg["audit_log"] is True
    assert "approved_fingerprint" not in cfg
    assert "label_approvals" not in cfg


@pytest.mark.asyncio
async def test_duplicate_label_rejected(editor):
    flow, _ = editor
    result = await flow.async_step_init({"label": "heat", "keep_days": 20})
    assert result["errors"]["label"] == "duplicate_label"


@pytest.mark.asyncio
async def test_unknown_label_rejected(editor):
    flow, _ = editor
    result = await flow.async_step_init({"label": "missing", "keep_days": 20})
    assert result["errors"]["label"] == "unknown_label"


@pytest.mark.asyncio
async def test_invalid_retention_rejected(editor):
    flow, _ = editor
    result = await flow.async_step_init({"label": "added", "keep_days": 1.5})
    assert result["errors"]["keep_days"] == "invalid_retention"
