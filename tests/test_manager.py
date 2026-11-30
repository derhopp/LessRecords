"""Per-device simulation, sequential verified batches and worker outcomes."""

from concurrent.futures import Future
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.less_records.boundary import PurgeOutcome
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


def complete(*, passes: int = 2, anchors: int = 0):
    future: Future[PurgeOutcome] = Future()
    future.set_result(PurgeOutcome(passes, anchors))
    return future


PLAN = PurgePlan({7: ("sensor.one", "sensor.two")}, "hash-a")
CHANGED = PurgePlan({7: ("sensor.one", "sensor.three")}, "hash-b")


@pytest.mark.asyncio
async def test_simulation_never_queues_recorder():
    manager, _ = make_manager(True)
    with (
        patch("custom_components.less_records.manager.preflight", return_value=PLAN),
        patch("custom_components.less_records.manager.queue_verified_purge") as queued,
    ):
        await manager.async_run()
    queued.assert_not_called()
    actions = [c.args[0] for c in manager._audit.await_args_list]
    assert "simulated" in actions
    assert "run_completed" in actions


@pytest.mark.asyncio
async def test_live_batch_waits_for_worker_and_logs_actual_completion():
    manager, hass = make_manager(False)
    with (
        patch("custom_components.less_records.manager.preflight", return_value=PLAN),
        patch("custom_components.less_records.manager.check_recorder") as recorder,
        patch(
            "custom_components.less_records.manager.queue_verified_purge",
            return_value=complete(passes=3, anchors=1),
        ) as queued,
    ):
        await manager.async_run()
    queued.assert_called_once_with(
        recorder.return_value, ["sensor.one", "sensor.two"], 7, False
    )
    actions = [c.args[0] for c in manager._audit.await_args_list]
    assert actions.index("request_submitted") < actions.index("request_completed")
    assert "run_completed" in actions
    completed = next(c for c in manager._audit.await_args_list if c.args[0] == "request_completed")
    assert completed.kwargs["recorder_passes"] == 3
    assert completed.kwargs["boundary_anchors_created"] == 1
    assert manager.status["a"]["last_purge_run"]
    hass.services.async_call.assert_not_awaited()


@pytest.mark.asyncio
async def test_large_851_entity_run_has_at_most_one_outstanding_batch():
    manager, _ = make_manager(False)
    plan = PurgePlan(
        {7: tuple(f"sensor.entity_{i}" for i in range(851))}, "many"
    )
    outstanding: list[Future[PurgeOutcome]] = []
    calls: list[list[str]] = []

    def queue(_recorder, batch, days, preserve):
        # The previous worker task MUST report completion before enqueue.
        assert not outstanding or outstanding[-1].done()
        assert days == 7 and not preserve
        assert 0 < len(batch) <= 100
        calls.append(batch)
        task = Future()
        outstanding.append(task)
        asyncio.get_running_loop().call_soon(
            task.set_result, PurgeOutcome(2, 0)
        )
        return task

    with (
        patch("custom_components.less_records.manager.preflight", return_value=plan),
        patch("custom_components.less_records.manager.check_recorder"),
        patch("custom_components.less_records.manager.queue_verified_purge", side_effect=queue),
    ):
        await manager.async_run()
    assert len(calls) == 18
    assert len({entity for batch in calls for entity in batch}) == 851
    assert sum(map(len, calls)) == 851
    actions = [c.args[0] for c in manager._audit.await_args_list]
    assert actions.count("request_completed") == 18
    assert actions.count("request_submitted") == 18
    assert "run_partial" not in actions
    summary = manager._audit.await_args_list[-1]
    assert summary.args == ("run_completed",)
    assert summary.kwargs["completed_batches"] == 18


@pytest.mark.asyncio
async def test_worker_failure_is_reported_and_other_batches_continue():
    manager, _ = make_manager(False)
    plan = PurgePlan(
        {7: tuple(f"sensor.entity_{i}" for i in range(101))}, "several"
    )
    outcomes: list[Future[PurgeOutcome]] = [complete(), Future(), complete()]
    outcomes[1].set_exception(RuntimeError("SQLite I/O failed"))
    with (
        patch("custom_components.less_records.manager.preflight", return_value=plan),
        patch("custom_components.less_records.manager.check_recorder"),
        patch("custom_components.less_records.manager.queue_verified_purge", side_effect=outcomes),
    ):
        await manager.async_run()
    actions = [c.args[0] for c in manager._audit.await_args_list]
    assert actions.count("request_submitted") == 3
    assert actions.count("request_completed") == 2
    assert actions.count("request_failed") == 1
    assert actions[-1] == "run_partial"


@pytest.mark.asyncio
async def test_unwritable_audit_does_not_override_simulation_off():
    manager, _ = make_manager(False)
    manager._audit.side_effect = OSError("audit unavailable")
    with (
        patch("custom_components.less_records.manager.preflight", return_value=PLAN),
        patch("custom_components.less_records.manager.check_recorder"),
        patch(
            "custom_components.less_records.manager.queue_verified_purge",
            return_value=complete(),
        ) as queued,
    ):
        await manager.async_run()
    queued.assert_called_once()


@pytest.mark.asyncio
async def test_relabeling_during_run_skips_stale_targets():
    manager, _ = make_manager(False)
    with (
        patch(
            "custom_components.less_records.manager.preflight",
            side_effect=[PLAN, CHANGED],
        ),
        patch("custom_components.less_records.manager.queue_verified_purge") as queued,
    ):
        await manager.async_run()
    queued.assert_not_called()
    actions = [c.args[0] for c in manager._audit.await_args_list]
    assert "skipped_stale_targets" in actions
    assert "run_partial" in actions


@pytest.mark.asyncio
async def test_queue_failure_not_reported_as_success():
    manager, _ = make_manager(False)
    with (
        patch("custom_components.less_records.manager.preflight", return_value=PLAN),
        patch("custom_components.less_records.manager.check_recorder"),
        patch(
            "custom_components.less_records.manager.queue_verified_purge",
            side_effect=RuntimeError("queue unavailable"),
        ),
    ):
        await manager.async_run()
    actions = [c.args[0] for c in manager._audit.await_args_list]
    assert "request_failed" in actions
    assert "request_completed" not in actions


@pytest.mark.asyncio
async def test_overlapping_simulated_label_protects_shared_entity():
    manager, _ = make_manager(False)
    manager.entry.data["policies"] = {"a": 7, "b": 365}
    manager.entry.data["label_simulations"] = {"a": True, "b": False}
    manager._matching_label_ids.return_value = {"a", "b"}
    plan = PurgePlan({365: ("sensor.one",)}, "overlap")
    with (
        patch("custom_components.less_records.manager.preflight", return_value=plan),
        patch("custom_components.less_records.manager.queue_verified_purge") as queued,
    ):
        await manager.async_run()
    queued.assert_not_called()
    assert any(c.args[0] == "simulated" for c in manager._audit.await_args_list)


@pytest.mark.asyncio
async def test_each_label_has_independent_simulation():
    manager, _ = make_manager(False)
    manager.entry.data["policies"] = {"a": 7, "b": 90}
    manager.entry.data["label_simulations"] = {"a": False, "b": True}
    manager._matching_label_ids.side_effect = (
        lambda entity_id, policies: {"a"} if entity_id == "sensor.one" else {"b"}
    )
    plan = PurgePlan({7: ("sensor.one",), 90: ("sensor.two",)}, "mixed")
    with (
        patch("custom_components.less_records.manager.preflight", return_value=plan),
        patch("custom_components.less_records.manager.check_recorder"),
        patch(
            "custom_components.less_records.manager.queue_verified_purge",
            return_value=complete(),
        ) as queued,
    ):
        await manager.async_run()
    queued.assert_called_once()
    assert any(c.args[0] == "simulated" for c in manager._audit.await_args_list)


@pytest.mark.asyncio
async def test_boundary_preservation_is_carried_to_recorder_worker():
    manager, _ = make_manager(False)
    manager.entry.data["label_boundaries"] = {"a": True}
    with (
        patch("custom_components.less_records.manager.preflight", return_value=PLAN),
        patch("custom_components.less_records.manager.check_recorder") as recorder,
        patch(
            "custom_components.less_records.manager.queue_verified_purge",
            return_value=complete(anchors=2),
        ) as queued,
    ):
        await manager.async_run()
    queued.assert_called_once_with(
        recorder.return_value, ["sensor.one", "sensor.two"], 7, True
    )


@pytest.mark.parametrize("invalid", ["invalid", "25:01:00", "12:61:00"])
def test_invalid_daily_time(invalid):
    with pytest.raises(PolicyError):
        normalize_run_time(invalid)


def test_valid_daily_time():
    assert normalize_run_time("06:30") == "06:30:00"


@pytest.mark.asyncio
async def test_long_running_recorder_batch_does_not_fail_at_two_hours():
    """A slow but live Recorder batch must keep Working, never time out."""
    manager, _ = make_manager(False)
    future: Future[PurgeOutcome] = Future()
    future.set_result(PurgeOutcome(37, 15))

    async def simulated_wait(pending, timeout):
        assert timeout == 300
        simulated_wait.calls += 1
        if simulated_wait.calls == 1:
            return set(), set(pending)
        return set(pending), set()

    simulated_wait.calls = 0
    context = {
        "entities": ["sensor.one"],
        "keep_days": 30,
        "target_label": "a",
    }
    with (
        patch("custom_components.less_records.manager.asyncio.wait",
              side_effect=simulated_wait),
        patch("custom_components.less_records.manager.monotonic",
              side_effect=[1000, 9000]),
    ):
        result = await manager._await_recorder_completion(
            future, SimpleNamespace(is_running=True), context, ["a"]
        )
    assert result.passes == 37
    assert simulated_wait.calls == 2
    assert manager.status["a"]["current_batch_wait_seconds"] == 8000
    assert any(
        c.args == ("request_waiting",)
        and c.kwargs["elapsed_seconds"] == 8000
        for c in manager._audit.await_args_list
    )


@pytest.mark.asyncio
async def test_stopped_recorder_fails_only_on_real_unavailability():
    manager, _ = make_manager(False)
    pending = Future()

    async def timed_wait(tasks, timeout):
        return set(), set(tasks)

    with (
        patch("custom_components.less_records.manager.asyncio.wait",
              side_effect=timed_wait),
        patch("custom_components.less_records.manager.monotonic",
              side_effect=[100, 400]),
        pytest.raises(RuntimeError, match="Recorder stopped"),
    ):
        await manager._await_recorder_completion(
            pending,
            SimpleNamespace(is_running=False),
            {
                "entities": ["sensor.one"],
                "keep_days": 30,
                "target_label": "a",
            },
            ["a"],
        )
