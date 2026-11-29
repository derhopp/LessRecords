# LessRecords 0.1.0b6 — pre-release

This beta addresses large history purges (850+ entities) and the ambiguity between submitted and completed Recorder requests.

## Improvements

- **One outstanding Recorder batch at a time.** A 851-entity purge consists of 18 sequential batches of up to 50 entity IDs. LessRecords submits the next batch only when Recorder's worker confirms the previous one is finished.
- **Real worker completion/error reporting.** New audit events `request_completed`, `request_failed`, `request_indeterminate`, `run_completed` and `run_partial` distinguish queued, worker-confirmed, failed and incomplete work. Recorder may need several partial passes to delete all old rows for one batch.
- **Efficient historical boundary lookup.** A correlated bulk SQL query finds each entity's latest discarded state, a separate bulk query detects preexisting boundary rows, and anchors are inserted just once per batch. This reduces SQL roundtrips for large groups.
- **Worker error propagation.** SQLite/Recorder errors are returned through a thread-safe Future rather than disappearing in Recorder logs. A two-hour timeout stops submission of new batches but does **not** cancel an already enqueued Recorder task.
- Safety scope remains unchanged: SQLite only; direct entity labels only; longest label retention wins; simulation ON means no deletion and OFF means live deletion **without any additional user confirmation**.

## Interpretation of audit logs

- `request_submitted`: Recorder task was enqueued, **not completed**.
- `request_completed`: Recorder worker reports that the **batch completed** all purge passes. Not a deleted-row count.
- `request_failed`: Recorder worker returned an exception.
- `request_indeterminate`: The queued worker did not report within 2 hours; it may still be running.
- `run_partial`: At least one batch failed/skipped. Other completed batches are retained.
- `run_completed`: All submitted non-simulated batches finished.

The old **Last purge run** timestamp is still the time a request was submitted, not evidence that the worker completed or that SQLite freed disk space.

## User action

Before upgrading, **back up the Home Assistant SQLite Recorder database and verify restoration**. This pre-release can irreversibly purge history when a purge-device Simulation mode switch is OFF. No separate live approval is required.

The experimental per-label historical boundary-state function remains OFF by default and can misrepresent historical readings. Use it only with a disposable test database until proven safe on your HA version.

## Testing

Regression tests now cover 851 entity batches, multi-pass Recorder completion, worker exceptions, failure propagation, sparse-boundary preservation and bulk query counts. Automated CI (pytest, Ruff, hassfest and HACS) must pass before publishing. These tests are not a substitute for a full Recorder end-to-end test against real HA history.
