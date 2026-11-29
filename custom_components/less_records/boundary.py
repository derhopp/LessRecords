"""SQLite Recorder-thread jobs with verified per-batch completion.

Unlike Home Assistant's fire-and-forget purge_entities service, LessRecords'
task resolves a thread-safe Future only *after* Recorder reports that all
rows for the batch were processed. A partial purge is rescheduled on the
Recorder queue; the next LessRecords batch is not enqueued until completion.
No SQL is ever executed on the Home Assistant event loop.
"""

from __future__ import annotations

from concurrent.futures import Future
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import logging

from sqlalchemy import select

from homeassistant.components.recorder import purge
from homeassistant.components.recorder.db_schema import States, StatesMeta
from homeassistant.components.recorder.tasks import RecorderTask
from homeassistant.helpers.recorder import session_scope

_LOGGER = logging.getLogger(__name__)

BOUNDARY_MARGIN = timedelta(seconds=30)
MAX_ANCHOR_ENTITIES = 100
# A hard bound avoids rescheduling a permanently non-progressing task forever.
# In normal Recorder processing each pass removes up to instance.max_bind_vars
# historical rows. The number of passes is a *diagnostic*, not a row count.
MAX_PURGE_PASSES = 100_000


class BoundaryError(RuntimeError):
    """A safe Recorder batch cannot be completed."""


@dataclass(frozen=True, slots=True)
class PurgeOutcome:
    """Recorder-worker confirmed that it has finished its purge batch."""

    passes: int
    anchors_created: int


def create_boundary_states(
    session, entity_ids: tuple[str, ...], purge_before: datetime
) -> int:
    """Create missing historical anchors in three bulk SQL queries.

    The correlated scalar subquery selects the newest discarded state using
    Recorder's metadata/time index, rather than issuing two separate queries
    per entity. This avoids hundreds of round trips on 800+ entity policies.
    All operations run in Recorder's worker transaction.
    """
    if not 0 < len(entity_ids) <= MAX_ANCHOR_ENTITIES:
        raise BoundaryError("Invalid number of state preservation targets")
    if purge_before.tzinfo is None:
        raise BoundaryError("A timezone-aware cutoff is required")

    cutoff = purge_before.timestamp()
    anchor_time = (purge_before + BOUNDARY_MARGIN).timestamp()

    # Find the newest discarded state ID per requested metadata row. SQLite's
    # correlated ORDER BY / LIMIT 1 query can use the Recorder index; an
    # unbounded window sort over millions of historical rows is avoided.
    newest_state_id = (
        select(States.state_id)
        .where(
            States.metadata_id == StatesMeta.metadata_id,
            States.last_updated_ts < cutoff,
        )
        .order_by(States.last_updated_ts.desc(), States.state_id.desc())
        .limit(1)
        .correlate(StatesMeta)
        .scalar_subquery()
    )
    selected_ids = (
        select(newest_state_id)
        .select_from(StatesMeta)
        .where(StatesMeta.entity_id.in_(entity_ids))
    )
    sources = session.scalars(
        select(States).where(States.state_id.in_(selected_ids))
    ).all()
    if not sources:
        return 0

    metadata_ids = [state.metadata_id for state in sources]
    with_boundary_state = set(
        session.scalars(
            select(States.metadata_id)
            .where(
                States.metadata_id.in_(metadata_ids),
                States.last_updated_ts >= cutoff,
                States.last_updated_ts <= anchor_time,
            )
            .distinct()
        ).all()
    )

    inserted = 0
    for source in sources:
        if (
            source.metadata_id in with_boundary_state
            or source.state in (None, "unknown", "unavailable")
        ):
            continue
        session.add(
            States(
                metadata_id=source.metadata_id,
                state=source.state,
                attributes_id=source.attributes_id,
                last_changed_ts=anchor_time,
                last_updated_ts=anchor_time,
                last_reported_ts=anchor_time,
                old_state_id=None,
                context_id_bin=None,
            )
        )
        inserted += 1
    return inserted


@dataclass(slots=True)
class VerifiedPurgeTask(RecorderTask):
    """Complete one batch on Recorder's own thread, including all retries."""

    entity_ids: tuple[str, ...]
    purge_before: datetime
    preserve_boundary: bool
    done: Future[PurgeOutcome]
    passes: int = 0
    anchors_created: int = 0
    anchors_processed: bool = False
    _allowed: frozenset[str] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self._allowed = frozenset(self.entity_ids)

    def run(self, instance) -> None:
        """Run one bounded Recorder pass; reschedule until completely purged."""
        if self.done.done():
            return
        try:
            if not str(getattr(instance, "db_url", "")).startswith("sqlite:///"):
                raise BoundaryError("Recorder backend changed; SQLite required")
            if self.passes >= MAX_PURGE_PASSES:
                raise BoundaryError(
                    f"Recorder purge not complete after {self.passes} passes"
                )
            if self.preserve_boundary and not self.anchors_processed:
                # Any exception aborts this batch without calling purge.
                with session_scope(session=instance.get_session()) as session:
                    self.anchors_created = create_boundary_states(
                        session, self.entity_ids, self.purge_before
                    )
                self.anchors_processed = True
            self.passes += 1
            if purge.purge_entity_data(
                instance, self._allowed.__contains__, self.purge_before
            ):
                self.done.set_result(
                    PurgeOutcome(self.passes, self.anchors_created)
                )
                return
            # A False return means Recorder deliberately processed only a
            # chunk; requeue this *same* task rather than reporting success.
            instance.queue_task(self)
        except Exception as err:
            _LOGGER.exception(
                "LessRecords Recorder worker failed batch (%s entities, pass %s)",
                len(self.entity_ids),
                self.passes,
            )
            if not self.done.done():
                self.done.set_exception(err)


def queue_verified_purge(
    recorder, entity_ids: list[str], keep_days: int, preserve_boundary: bool
) -> Future[PurgeOutcome]:
    """Queue only one batch and return a Future for its actual completion."""
    if not 0 < len(entity_ids) <= MAX_ANCHOR_ENTITIES:
        raise BoundaryError("Invalid purge batch size")
    if len(set(entity_ids)) != len(entity_ids):
        raise BoundaryError("Duplicate entity IDs in Recorder purge batch")
    if type(keep_days) is not int or keep_days < 1:
        raise BoundaryError("Invalid retention days for Recorder task")
    if not str(getattr(recorder, "db_url", "")).startswith("sqlite:///"):
        raise BoundaryError("Only SQLite Recorder is supported")

    cutoff = datetime.now(timezone.utc) - timedelta(days=keep_days)
    done: Future[PurgeOutcome] = Future()
    task = VerifiedPurgeTask(
        tuple(entity_ids), cutoff, preserve_boundary, done
    )
    recorder.queue_task(task)
    return done
