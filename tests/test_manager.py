"""Only per-device Simulation mode controls whether history is purged."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.less_records.manager import LessRecordsManager, normalize_run_time
from custom_components.less_records.policy import PolicyError, PurgePlan


def make_manager(simulation: bool = True):
    entry = SimpleNamespace(
        entry_id="test-entry",
        data={
            "policies": {"a": 7},
            "run_time": "06:30:00",
            "audit_log": True,
            "label_simulations": {"a": simulation},
            "label_boundaries": {"a": False},
        },
        options={},
    )
    hass = SimpleNamespace(
        services=SimpleNamespace(async_call=AsyncMock()),
        config=SimpleNamespace(path=lambda filename: filename),
        async_add_executor_job=AsyncMock(),
    )
    with patch("custom_components.less_records.manager.Store"):
        manager = LessRecordsManager(hass, entry)
    manager._audit = AsyncMock()
    manager._persist = AsyncMock()
    manager._matching_label_ids = MagicMock(return_value={"a"})
    return manager, hass


PLAN = PurgePlan({7: ("sensor.one", "sensor.two")}, "hash-a")
CHANGED = PurgePlan({7: ("sensor.one", "sensor.three")}, "hash-b")


@pytest.mark.asyncio
async def test_simulation_never_calls_recorder():
    manager, hass = make_manager(True)
    with patch("custom_components.less_records.manager.preflight", return_value=PLAN):
        await manager.async_run()
    hass.services.async_call.assert_not_awaited()
    assert any(c.args[0] == "simulated" for c in manager._audit.await_args_list)


@pytest.mark.asyncio
async def test_live_without_approval_submits_recorder_request():
    manager, hass = make_manager(False)
    with patch("custom_components.less_records.manager.preflight", return_value=PLAN):
        await manager.async_run()
    hass.services.async_call.assert_awaited_once_with(
        "recorder",
        "purge_entities",
        {"entity_id": ["sensor.one", "sensor.two"], "keep_days": 7},
        blocking=True,
    )
    actions = [c.args[0] for c in manager._audit.await_args_list]
    assert "request_pending" in actions
    assert "request_submitted" in actions


@pytest.mark.asyncio
async def test_unwritable_audit_does_not_override_simulation_off():
    manager, hass = make_manager(False)
    manager._audit.side_effect = OSError("unwritable audit")
    with patch("custom_components.less_records.manager.preflight", return_value=PLAN):
        await manager.async_run()
    hass.services.async_call.assert_awaited_once()


@pytest.mark.asyncio
async def test_relabeling_during_run_skips_stale_targets():
    manager, hass = make_manager(False)
    with patch(
        "custom_components.less_records.manager.preflight",
        side_effect=[PLAN, CHANGED],
    ):
        await manager.async_run()
    hass.services.async_call.assert_not_awaited()
    assert any(
        c.args[0] == "skipped_stale_targets" for c in manager._audit.await_args_list
    )


@pytest.mark.asyncio
async def test_recording_failure_not_reported_as_success():
    manager, hass = make_manager(False)
    hass.services.async_call.side_effect = RuntimeError("recorder error")
    with patch("custom_components.less_records.manager.preflight", return_value=PLAN):
        await manager.async_run()
    actions = [c.args[0] for c in manager._audit.await_args_list]
    assert "request_failed" in actions
    assert "request_submitted" not in actions


@pytest.mark.asyncio
async def test_overlapping_simulated_label_protects_shared_entity():
    manager, hass = make_manager(False)
    manager.entry.data["policies"] = {"a": 7, "b": 365}
    manager.entry.data["label_simulations"] = {"a": True, "b": False}
    manager._matching_label_ids.return_value = {"a", "b"}
    plan = PurgePlan({365: ("sensor.one",)}, "any-fingerprint")
    with patch("custom_components.less_records.manager.preflight", return_value=plan):
        await manager.async_run()
    hass.services.async_call.assert_not_awaited()
    assert any(c.args[0] == "simulated" for c in manager._audit.await_args_list)


@pytest.mark.asyncio
async def test_each_label_has_independent_simulation_without_approval():
    manager, hass = make_manager(False)
    manager.entry.data["policies"] = {"a": 7, "b": 90}
    manager.entry.data["label_simulations"] = {"a": False, "b": True}
    manager._matching_label_ids.side_effect = (
        lambda entity_id, policies: {"a"} if entity_id == "sensor.one" else {"b"}
    )
    plan = PurgePlan({7: ("sensor.one",), 90: ("sensor.two",)}, "any")
    with patch("custom_components.less_records.manager.preflight", return_value=plan):
        await manager.async_run()
    hass.services.async_call.assert_awaited_once_with(
        "recorder", "purge_entities",
        {"entity_id": ["sensor.one"], "keep_days": 7},
        blocking=True,
    )
    actions = [c.args[0] for c in manager._audit.await_args_list]
    assert "simulated" in actions
    assert "request_submitted" in actions


@pytest.mark.asyncio
async def test_boundary_uses_recorder_queue_when_live():
    manager, hass = make_manager(False)
    manager.entry.data["label_boundaries"] = {"a": True}
    with (
        patch("custom_components.less_records.manager.preflight", return_value=PLAN),
        patch("custom_components.less_records.manager.check_recorder") as recorder,
        patch("custom_components.less_records.manager.queue_boundary_purge") as queued,
    ):
        await manager.async_run()
    hass.services.async_call.assert_not_awaited()
    queued.assert_called_once_with(
        recorder.return_value, ["sensor.one", "sensor.two"], 7
    )


@pytest.mark.parametrize("invalid", ["invalid", "25:01:00", "12:61:00"])
def test_invalid_daily_time(invalid):
    with pytest.raises(PolicyError):
        normalize_run_time(invalid)


def test_valid_daily_time():
    assert normalize_run_time("06:30") == "06:30:00"
