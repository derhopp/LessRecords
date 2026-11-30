"""Daily Recorder orchestration, one label device per retention policy."""

from __future__ import annotations

import asyncio
from datetime import date, datetime, time, timezone
import json
import logging
from time import monotonic
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er, label_registry as lr
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.storage import Store

from .audit import append_audit
from .boundary import queue_verified_purge
from .const import (
    AUDIT_FILENAME,
    BATCH_SIZE,
    CONF_AUDIT_LOG,
    CONF_POLICIES,
    CONF_RUN_TIME,
    DEFAULT_AUDIT_LOG,
    DEFAULT_RUN_TIME,
    DOMAIN,
    STATE_STORE_VERSION,
)
from .policy import PolicyError, PurgePlan, build_plan, validate_policies
from .recorder_guard import check_recorder

_LOGGER = logging.getLogger(__name__)


def get_settings(entry: Any) -> dict[str, Any]:
    """Merge configuration and options, including migrated per-label settings."""
    return {**entry.data, **entry.options}


def normalize_run_time(value: str) -> str:
    """Check a local clock time without converting into a UTC timestamp."""
    try:
        parsed = time.fromisoformat(value)
    except (TypeError, ValueError) as err:
        raise PolicyError("Invalid daily purge time") from err
    if parsed.tzinfo is not None:
        raise PolicyError("Daily purge time must not contain a UTC offset")
    return parsed.replace(microsecond=0).isoformat()


def current_plan(hass: HomeAssistant, settings: dict[str, Any]) -> PurgePlan:
    """Compute the effective longest-retention rule for each labeled entity."""
    return build_plan(
        settings[CONF_POLICIES],
        lr.async_get(hass).labels.keys(),
        er.async_get(hass).entities.values(),
    )


def preflight(hass: HomeAssistant, settings: dict[str, Any]) -> PurgePlan:
    """All destructive paths require this validation."""
    normalize_run_time(settings.get(CONF_RUN_TIME, DEFAULT_RUN_TIME))
    plan = current_plan(hass, settings)
    check_recorder(hass, settings[CONF_POLICIES])
    return plan


def targets_for_policy(hass: HomeAssistant, label_id: str) -> tuple[set[str], set[str]]:
    """Return directly labeled entities and unique physical device IDs."""
    entities = set()
    devices = set()
    for entry in er.async_get(hass).entities.values():
        if entry.disabled_by is not None or label_id not in (entry.labels or set()):
            continue
        entities.add(entry.entity_id)
        if entry.device_id:
            devices.add(entry.device_id)
    return entities, devices


class LessRecordsManager:
    """Own the global scheduler, per-label run state and audit notifications."""

    def __init__(self, hass: HomeAssistant, entry: Any) -> None:
        self.hass = hass
        self.entry = entry
        self._unsubscribe: Any = None
        self._lock = asyncio.Lock()
        self._manual_pending = False
        self._last_run_date: date | None = None
        self._store: Store = Store(hass, STATE_STORE_VERSION, f"{DOMAIN}.{entry.entry_id}")
        self.status: dict[str, dict[str, str | None]] = {}
        self.last_audit: dict[str, Any] = {}
        self.signal = f"{DOMAIN}_update_{entry.entry_id}"

    async def async_load(self) -> None:
        """Restore timestamp sensors across Home Assistant restarts."""
        data = await self._store.async_load()
        if isinstance(data, dict):
            self.status = {
                label: values
                for label, values in data.get("status", {}).items()
                if isinstance(label, str) and isinstance(values, dict)
            }
            self.last_audit = data.get("last_audit", {})
            # An interrupted in-progress worker cannot be reported as Idle.
            for values in self.status.values():
                if values.get("purge_status") == "Working":
                    values["purge_status"] = "Error"
                    values["last_error"] = "Home Assistant restarted during purge"

    async def _persist(self) -> None:
        await self._store.async_save(
            {"status": self.status, "last_audit": self.last_audit}
        )
        async_dispatcher_send(self.hass, self.signal)

    @callback
    def async_start(self) -> None:
        """Schedule exactly one callback per day in HA's local timezone."""
        settings = get_settings(self.entry)
        schedule = time.fromisoformat(
            normalize_run_time(settings.get(CONF_RUN_TIME, DEFAULT_RUN_TIME))
        )

        @callback
        def _scheduled(now: datetime) -> None:
            if now.date() == self._last_run_date:
                return
            self._last_run_date = now.date()
            self.hass.async_create_task(self.async_run())

        self._unsubscribe = async_track_time_change(
            self.hass,
            _scheduled,
            hour=schedule.hour,
            minute=schedule.minute,
            second=schedule.second,
        )

    @callback
    def async_stop(self) -> None:
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None

    async def _audit(self, action: str, **details: Any) -> None:
        """Persist a machine-readable audit entry before any live request."""
        record = {
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "action": action,
            **details,
        }
        settings = get_settings(self.entry)
        if settings.get(CONF_AUDIT_LOG, DEFAULT_AUDIT_LOG):
            await self.hass.async_add_executor_job(
                append_audit,
                self.hass.config.path(AUDIT_FILENAME),
                record,
            )
        else:
            _LOGGER.info("LessRecords audit (file disabled): %s", json.dumps(record))
        self.last_audit = record
        async_dispatcher_send(self.hass, self.signal)

    def _matching_label_ids(self, entity_id: str, policies: dict[str, int]) -> set[str]:
        entry = er.async_get(self.hass).async_get(entity_id)
        if entry is None:
            raise PolicyError(f"Entity removed from registry: {entity_id}")
        return set(entry.labels or ()) & policies.keys()

    @callback
    def async_schedule_manual_run(self, label_id: str) -> None:
        """Queue a single-label run without blocking the button service call."""
        from homeassistant.exceptions import HomeAssistantError

        policies = get_settings(self.entry).get(CONF_POLICIES, {})
        if not isinstance(policies, dict) or label_id not in policies:
            raise HomeAssistantError("This LessRecords purge device no longer exists")
        if self._lock.locked() or self._manual_pending:
            raise HomeAssistantError("Another LessRecords purge is already working")

        self._manual_pending = True
        try:
            task = self.hass.async_create_task(self.async_run(label_id=label_id))
        except Exception:
            self._manual_pending = False
            raise
        task.add_done_callback(self._manual_task_done)

    @callback
    def _manual_task_done(self, task: asyncio.Task) -> None:
        """Allow another run after the previous task has fully exited."""
        self._manual_pending = False
        if task.cancelled():
            return
        try:
            task.result()
        except Exception:
            _LOGGER.exception("Unexpected error in manual LessRecords run")

    async def async_run(self, label_id: str | None = None) -> None:
        """Run all policies on schedule, or exactly one selected label now.

        Both paths use the same Recorder validation and per-label simulation
        rules. Manual triggering never changes simulation or retention.
        """
        if self._lock.locked() or (label_id is None and self._manual_pending):
            _LOGGER.warning("LessRecords skipped concurrent scheduled run")
            return

        async with self._lock:
            settings = get_settings(self.entry)
            configured = settings.get(CONF_POLICIES, {})
            if not isinstance(configured, dict):
                configured = {}
            selected = (
                [label_id] if label_id is not None
                else list(configured)
            )
            if label_id is not None and label_id not in configured:
                _LOGGER.warning("Purge Now label %s no longer exists", label_id)
                return

            started = datetime.now(timezone.utc).isoformat()
            trigger = "manual" if label_id is not None else "scheduled"
            for label in selected:
                state = self.status.setdefault(label, {})
                state["last_run"] = started
                state["purge_status"] = "Working"
                state["last_error"] = None
                state["run_source"] = trigger
                state["completed_batches"] = 0
                state["current_batch_wait_seconds"] = None
                state["last_progress"] = started
            # This dispatcher notification makes Working immediately visible.
            await self._persist()

            errors: dict[str, str] = {}
            finished = False
            try:
                await self._async_execute_batches(label_id, selected, errors)
                finished = True
            except (KeyError, TypeError, PolicyError) as err:
                _LOGGER.error("LessRecords purge refused: %s", err)
                for label in selected:
                    errors[label] = str(err)
                await self._safe_audit(
                    "blocked", trigger=trigger, target_label=label_id,
                    reason=str(err),
                )
            except Exception as err:
                _LOGGER.exception("LessRecords unexpected purge failure")
                for label in selected:
                    errors[label] = str(err)
                await self._safe_audit(
                    "run_failed", trigger=trigger, target_label=label_id,
                    reason=str(err),
                )
            finally:
                # A cancelled/aborted run must never retain a false Idle
                # status, even when some Recorder batches succeeded.
                if not finished and not errors:
                    errors.update(dict.fromkeys(selected, "Run interrupted"))
                completed_at = datetime.now(timezone.utc).isoformat()
                for label in selected:
                    state = self.status.setdefault(label, {})
                    state["purge_status"] = "Error" if label in errors else "Idle"
                    state["last_error"] = errors.get(label)
                    state["last_completed"] = completed_at
                await self._persist()

    async def _safe_audit(self, action: str, **details: Any) -> None:
        """Audit without letting an optional log-file error change purge mode."""
        try:
            await self._audit(action, **details)
        except OSError:
            _LOGGER.exception("Could not write LessRecords audit event %s", action)

    async def _await_recorder_completion(
        self,
        outcome_future: Any,
        recorder: Any,
        context: dict[str, Any],
        labels: list[str],
    ) -> Any:
        """Wait for Recorder to finish, without an arbitrary total-time limit.

        One batch can legitimately take many hours on a large SQLite database.
        Short timed waits only produce progress notifications; they NEVER
        abandon an active Recorder task and permit overlapping work.
        """
        pending = asyncio.wrap_future(outcome_future)
        started = monotonic()
        while True:
            done, _ = await asyncio.wait({pending}, timeout=300)
            if done:
                return pending.result()
            elapsed = int(monotonic() - started)
            _LOGGER.info(
                "LessRecords still waiting on Recorder (%s entities, %ss)",
                len(context["entities"]),
                elapsed,
            )
            for label in labels:
                state = self.status.setdefault(label, {})
                state["current_batch_wait_seconds"] = elapsed
                state["last_progress"] = datetime.now(timezone.utc).isoformat()
            await self._safe_audit(
                "request_waiting",
                target_label=context["target_label"],
                labels=labels,
                keep_days=context["keep_days"],
                batch_size=len(context["entities"]),
                elapsed_seconds=elapsed,
            )
            if getattr(recorder, "is_running", True) is False:
                raise RuntimeError(
                    "Recorder stopped before confirming batch completion; "
                    "the result is unknown"
                )

    async def _async_execute_batches(
        self,
        label_id: str | None,
        selected: list[str],
        errors: dict[str, str],
    ) -> None:
        """Execute all eligible batches with one outstanding Recorder job."""
        from .settings import boundary_enabled, is_simulation

        settings = get_settings(self.entry)
        policies = validate_policies(settings[CONF_POLICIES])
        plan = preflight(self.hass, settings)
        submitted_batches = 0
        completed_batches = 0
        failed_batches = 0
        simulated_batches = 0
        trigger = "manual" if label_id is not None else "scheduled"

        for days, entities in plan.by_retention.items():
            groups: dict[tuple[bool, bool], list[tuple[str, list[str]]]] = {}
            for entity_id in entities:
                matches = sorted(self._matching_label_ids(entity_id, policies))
                if label_id is not None and label_id not in matches:
                    continue
                if not matches:
                    raise PolicyError(
                        f"Entity {entity_id} lost its configured labels"
                    )
                simulation = any(
                    is_simulation(settings, label) for label in matches
                )
                preserve = any(
                    boundary_enabled(settings, label) for label in matches
                )
                groups.setdefault((simulation, preserve), []).append(
                    (entity_id, matches)
                )

            for (simulation, preserve), items in groups.items():
                for offset in range(0, len(items), BATCH_SIZE):
                    batch_items = items[offset : offset + BATCH_SIZE]
                    batch = [entity_id for entity_id, _ in batch_items]
                    affected_labels = sorted({
                        label
                        for _, matches in batch_items
                        for label in matches
                    })
                    reported_labels = (
                        [label_id] if label_id is not None
                        else affected_labels
                    )

                    if not simulation:
                        # Recheck current data integrity before the destructive
                        # submission. No secondary user authorization exists.
                        try:
                            current_settings = get_settings(self.entry)
                            fresh = preflight(self.hass, current_settings)
                            current_policies = validate_policies(
                                current_settings[CONF_POLICIES]
                            )
                            if any(
                                is_simulation(current_settings, label)
                                for label in affected_labels
                            ):
                                await self._safe_audit(
                                    "simulated",
                                    trigger=trigger,
                                    target_label=label_id,
                                    labels=affected_labels,
                                    entities=batch,
                                    keep_days=days,
                                    reason="Simulation switched on during run",
                                )
                                simulated_batches += 1
                                continue
                            for entity_id, matches in batch_items:
                                if (
                                    entity_id not in fresh.by_retention.get(
                                        days, ()
                                    )
                                    or self._matching_label_ids(
                                        entity_id, current_policies
                                    ) != set(matches)
                                    or any(
                                        boundary_enabled(
                                            current_settings, label
                                        )
                                        for label in matches
                                    ) != preserve
                                ):
                                    raise PolicyError(
                                        "Target policy changed during run"
                                    )
                        except (KeyError, PolicyError, TypeError) as err:
                            _LOGGER.warning(
                                "LessRecords skipped stale batch: %s", err
                            )
                            await self._safe_audit(
                                "skipped_stale_targets",
                                trigger=trigger,
                                target_label=label_id,
                                reason=str(err),
                                labels=affected_labels,
                                entities=batch,
                                keep_days=days,
                            )
                            for label in reported_labels:
                                errors[label] = str(err)
                            failed_batches += 1
                            continue

                    context = {
                        "entities": batch,
                        "labels": affected_labels,
                        "keep_days": days,
                        "dry_run": simulation,
                        "preserve_boundary": preserve,
                        "fingerprint": plan.fingerprint,
                        "trigger": trigger,
                        "target_label": label_id,
                    }
                    await self._safe_audit(
                        "simulated" if simulation else "request_pending",
                        **context,
                    )
                    if simulation:
                        simulated_batches += 1
                        continue

                    try:
                        recorder = check_recorder(self.hass, policies)
                        outcome_future = queue_verified_purge(
                            recorder, batch, days, preserve
                        )
                        submitted_batches += 1
                        now = datetime.now(timezone.utc).isoformat()
                        for label in reported_labels:
                            self.status.setdefault(label, {})[
                                "last_purge_run"
                            ] = now
                        await self._safe_audit(
                            "request_submitted", **context
                        )
                        result = await self._await_recorder_completion(
                            outcome_future, recorder, context, reported_labels
                        )
                    except Exception as err:
                        failed_batches += 1
                        _LOGGER.exception(
                            "LessRecords Recorder batch failed (%s targets)",
                            len(batch),
                        )
                        for label in reported_labels:
                            errors[label] = str(err)
                        await self._safe_audit(
                            "request_failed", **context, reason=str(err)
                        )
                        continue

                    completed_batches += 1
                    for label in reported_labels:
                        state = self.status.setdefault(label, {})
                        state["completed_batches"] = (
                            state.get("completed_batches", 0) + 1
                        )
                        state["current_batch_wait_seconds"] = None
                        state["last_progress"] = datetime.now(
                            timezone.utc
                        ).isoformat()
                    await self._safe_audit(
                        "request_completed",
                        **context,
                        recorder_passes=result.passes,
                        boundary_anchors_created=result.anchors_created,
                        note="Recorder worker finished the batch; not a row count",
                    )

        await self._safe_audit(
            "run_partial" if failed_batches else "run_completed",
            trigger=trigger,
            target_label=label_id,
            submitted_batches=submitted_batches,
            completed_batches=completed_batches,
            failed_batches=failed_batches,
            simulated_batches=simulated_batches,
        )
