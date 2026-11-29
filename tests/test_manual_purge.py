"""Manual Purge Now and per-device Purge Status regression tests."""

import asyncio
from concurrent.futures import Future
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.less_records.boundary import PurgeOutcome
from custom_components.less_records.button import PurgeNowButton
from custom_components.less_records.manager import LessRecordsManager
from custom_components.less_records.policy import PolicyError, PurgePlan
from custom_components.less_records.sensor import PurgePolicySensor, SENSORS
from homeassistant.exceptions import HomeAssistantError


def make_manager():
    entry = SimpleNamespace(
        entry_id="test-entry",
        data={
            "policies": {"a": 7, "b": 30},
            "label_simulations": {"a": False, "b": True},
            "label_boundaries": {"a": False, "b": False},
            "run_time": "06:30:00",
            "audit_log": True,
        },
        options={},
    )
    hass = MagicMock()
    hass.config.language = "en"
    with patch("custom_components.less_records.manager.Store"):
        manager = LessRecordsManager(hass, entry)
    manager._audit = AsyncMock()
    manager._persist = AsyncMock()
    manager._matching_label_ids = MagicMock(
        side_effect=lambda entity, policies: {
            "sensor.a": {"a"},
            "sensor.b": {"b"},
            "sensor.overlap": {"a", "b"},
        }[entity]
    )
    return manager, hass


def test_new_purge_button_is_named_and_uniquely_identified():
    manager, _ = make_manager()
    with patch(
        "custom_components.less_records.entity.lr.async_get",
        return_value=SimpleNamespace(
            labels={"a": SimpleNamespace(name="Label A")}
        ),
    ):
        button = PurgeNowButton(manager, "a")
    assert button.unique_id.endswith("_purge_now")
    assert button.entity_description.name == "Purge Now"
    assert button.entity_description.translation_key == "purge_now"
    assert button.entity_description.entity_registry_visible_default is True


@pytest.mark.asyncio
async def test_button_triggers_only_its_label_and_returns_immediately():
    manager, _ = make_manager()
    manager.async_schedule_manual_run = MagicMock()
    with patch(
        "custom_components.less_records.entity.lr.async_get",
        return_value=SimpleNamespace(labels={}),
    ):
        button = PurgeNowButton(manager, "a")
    await button.async_press()
    manager.async_schedule_manual_run.assert_called_once_with("a")


@pytest.mark.asyncio
async def test_manual_label_scoping_respects_overlap_and_simulated_other_label():
    manager, hass = make_manager()
    plan = PurgePlan(
        {7: ("sensor.a",), 30: ("sensor.b", "sensor.overlap")}, "test-plan"
    )
    future = Future()
    future.set_result(PurgeOutcome(1, 0))
    with (
        patch("custom_components.less_records.manager.preflight", return_value=plan),
        patch("custom_components.less_records.manager.check_recorder"),
        patch(
            "custom_components.less_records.manager.queue_verified_purge",
            return_value=future,
        ) as queue,
    ):
        await manager.async_run(label_id="a")
    assert queue.call_count == 1
    assert queue.call_args.args[1] == ["sensor.a"]
    assert manager.status["a"]["purge_status"] == "Idle"
    assert manager.status["a"]["run_source"] == "manual"
    assert "b" not in manager.status
    assert any(
        c.args == ("simulated",) and "sensor.overlap" in c.kwargs["entities"]
        for c in manager._audit.await_args_list
    )
    hass.services.async_call.assert_not_called()


@pytest.mark.asyncio
async def test_working_then_idle_after_worker_completion():
    manager, _ = make_manager()
    plan = PurgePlan({7: ("sensor.a",)}, "test-plan")
    future = Future()
    with (
        patch("custom_components.less_records.manager.preflight", return_value=plan),
        patch("custom_components.less_records.manager.check_recorder"),
        patch(
            "custom_components.less_records.manager.queue_verified_purge",
            return_value=future,
        ),
    ):
        task = asyncio.create_task(manager.async_run(label_id="a"))
        for _ in range(10):
            await asyncio.sleep(0)
            if manager.status.get("a", {}).get("purge_status") == "Working":
                break
        assert manager.status["a"]["purge_status"] == "Working"
        assert not task.done()
        future.set_result(PurgeOutcome(2, 0))
        await task
    assert manager.status["a"]["purge_status"] == "Idle"
    assert manager.status["a"]["last_error"] is None


@pytest.mark.asyncio
async def test_failed_worker_leaves_only_requested_device_in_error():
    manager, _ = make_manager()
    plan = PurgePlan({7: ("sensor.a",)}, "test-plan")
    future = Future()
    future.set_exception(RuntimeError("Recorder worker failed"))
    with (
        patch("custom_components.less_records.manager.preflight", return_value=plan),
        patch("custom_components.less_records.manager.check_recorder"),
        patch(
            "custom_components.less_records.manager.queue_verified_purge",
            return_value=future,
        ),
    ):
        await manager.async_run(label_id="a")
    assert manager.status["a"]["purge_status"] == "Error"
    assert "Recorder worker failed" in manager.status["a"]["last_error"]
    assert "b" not in manager.status


@pytest.mark.asyncio
async def test_preflight_failure_reports_error_and_no_recorder_call():
    manager, _ = make_manager()
    with (
        patch(
            "custom_components.less_records.manager.preflight",
            side_effect=PolicyError("Recorder is unavailable"),
        ),
        patch("custom_components.less_records.manager.queue_verified_purge") as queue,
    ):
        await manager.async_run(label_id="a")
    queue.assert_not_called()
    assert manager.status["a"]["purge_status"] == "Error"
    assert "Recorder is unavailable" in manager.status["a"]["last_error"]


def test_status_sensor_shows_idle_working_error_and_error_attribute():
    manager, _ = make_manager()
    with patch(
        "custom_components.less_records.entity.lr.async_get",
        return_value=SimpleNamespace(labels={}),
    ):
        sensor = PurgePolicySensor(manager, "a", "purge_status", SENSORS["purge_status"])
    assert sensor.native_value == "Idle"
    manager.status["a"] = {"purge_status": "Working", "run_source": "manual"}
    assert sensor.native_value == "Working"
    assert sensor.extra_state_attributes["run_source"] == "manual"
    manager.status["a"] = {"purge_status": "Error", "last_error": "DB unavailable"}
    assert sensor.native_value == "Error"
    assert sensor.extra_state_attributes["last_error"] == "DB unavailable"


@pytest.mark.asyncio
async def test_manual_button_rejects_duplicate_or_missing_rule():
    manager, hass = make_manager()
    with pytest.raises(HomeAssistantError, match="no longer exists"):
        manager.async_schedule_manual_run("missing")
    manager._manual_pending = True
    with pytest.raises(HomeAssistantError, match="already working"):
        manager.async_schedule_manual_run("a")
    hass.async_create_task.assert_not_called()


@pytest.mark.asyncio
async def test_interrupted_working_state_recovers_as_error_after_restart():
    manager, _ = make_manager()
    manager._store.async_load = AsyncMock(
        return_value={
            "status": {"a": {"purge_status": "Working"}},
            "last_audit": {},
        }
    )
    await manager.async_load()
    assert manager.status["a"]["purge_status"] == "Error"
    assert "restarted" in manager.status["a"]["last_error"]
