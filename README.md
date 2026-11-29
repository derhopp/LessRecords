# LessRecords

**Scheduled, label-based retention for Home Assistant Recorder's detailed state history.**

> [!CAUTION]
> **Irreversible deletion controlled ONLY by each purge device's Simulation mode switch.**
> A newly created purge device starts with **Simulation ON**. Turning it
> **OFF** instructs LessRecords to purge matching state history at its next
> scheduled run, **without another consent screen, approval button, or reset**.
> The person configuring the integration is responsible for a tested, restorable
> backup, the label assignments, and the retention periods. Changes to labels
> or retention can immediately change what will be deleted at the next run.
> This is a beta integration; do not enable live purge without understanding
> these consequences.

LessRecords complements, but never disables, Home Assistant Recorder's
built-in global auto-purge. It uses directly assigned entity labels to select
which *detailed historical state rows* receive a custom retention period.
Unmatched entities are not targeted by LessRecords. Home Assistant's global
Recorder purge still independently affects all recorded entities.

## Home Assistant devices

Each selected label creates a virtual purge device (default name: the label)
with its own editable entities:

| Entity | Meaning |
| --- | --- |
| **Target label** (select) | Select a different direct entity label. |
| **Retention days** (number) | Edit the rule in whole days, 1–3650. |
| **Matching entities** (sensor) | Number of enabled entities directly carrying the label, including helpers. Physical device count is an attribute. |
| **Purge Status** (sensor) | **Idle**, **Working**, or **Error** for the selected device. The last error, run source and completion timestamp are attributes. |
| **Purge Now** (button) | Starts **only this purge device's label** immediately using its current simulation and retention settings. The button returns immediately; status tracks the ongoing worker. |
| **Last run** (timestamp) | Most recent attempted scheduled run, including simulations or technical failures. |
| **Last purge run** (timestamp) | Most recent submitted live Recorder request; **not** confirmation that rows were deleted. |
| **Next purge run** (timestamp) | Next scheduled evaluation, also shown in simulation; the run mode is an attribute. |
| **Simulation mode** (switch) | **ON = log proposed purge, never delete. OFF = request actual deletion at next scheduled run.** |
| **Preserve historical boundary state** (switch) | Experimental synthetic state at the retention boundary, **OFF by default**. |

The integration's **Configure** (gear) opens only **Add purge device**.
Select an existing Home Assistant label and the retention time; the new
device's simulation defaults to ON. The device's own context menu can
remove the label's LessRecords purge policy; this does not remove historical
state data. At least one policy is required.

The LessRecords controller device contains a shared **Daily purge time**
time entity and an **Audit logging** switch (default ON). All label
devices use this one schedule (default **06:30** local time). There is no
automatic startup purge or missed-run replay. **Purge Now** allows an immediate
manual run of only the selected label without changing the daily schedule.

**There are no additional user-approval mechanisms.** No approval button,
no two-step confirmation, and no fingerprint/target-scope authorization.
The user's simulation switch remains unchanged on restarts, upgrades,
label changes, retention changes and device removal. Missing/new switches
default to ON. Turning OFF is an explicit choice to enable live deletion.

## Label overlap and purge scope

- Only **direct labels** on enabled Home Assistant entity registry entries
  are eligible. Labels inherited from areas or devices do not apply.
- If an entity has several configured labels, the **longest retention** wins.
- If *any* matching configured label has simulation ON, that entity is
  simulated rather than deleted by LessRecords.
- Entites without a matching configured label are never passed to LessRecords.
- LessRecords never sends wildcards or broad domain purges to Recorder;
  it sends explicit entity IDs in bounded batches.
- A concurrent change to an entity's label is rechecked before a batch is
  submitted so it cannot accidentally delete a newly unmatched entity.
  This is a data-integrity check, **not an authorization step**.

## Recorder prerequisites

- **Home Assistant 2026.11 or newer** with a **SQLite** Recorder database.
- Keep Recorder's **global** `auto_purge` enabled.
- Set global Recorder `purge_keep_days` **at least as long as the longest
  configured label retention**; otherwise the built-in purge may delete
  history you intended to retain, and LessRecords refuses incompatible runs.
- LessRecords explicitly targets **detailed state history only**; not
  short-term or long-term statistics and not arbitrary unrelated event tables.

For example, to keep global history for 365 days while giving certain
labels shorter retention:

```yaml
recorder:
  auto_purge: true
  purge_keep_days: 365
```

Recorder runs operations on its own queue, **one LessRecords batch at a time**.
LessRecords waits for Recorder's internal purge worker to finish all necessary
partial passes before submitting the next batch. A `request_submitted` audit
event confirms queue submission only; **`request_completed` confirms Recorder
reported that this batch is fully processed**, not a row-by-row deletion
count or freed database disk space. A failed worker reports
`request_failed` and the run reports `run_partial`; an indeterminate
timeout stops submission of further batches. Database compaction remains
Home Assistant's responsibility.

## Logging and diagnostics

A rotating JSON-lines audit file is enabled by default:
`/config/less_records_audit.log` (5 MiB and four backup files).
A LessRecords **Audit log** sensor shows the latest audit event. The
integration's **Download diagnostics** action includes an excerpt of the
most recent 20 events. Disable the dedicated file with the controller's
**Audit logging** switch; events then use the regular HA log.

Audit events include `simulated`, `request_pending`, `request_submitted`,
`request_completed`, `request_failed`, `request_indeterminate`,
`run_completed`, `run_partial`, `blocked`, and `skipped_stale_targets`. The latter two describe technical errors or a
stale batch, not a missing consent or approval. An unwritable audit file
is logged as an error but does not override Simulation mode OFF.

## Experimental historical boundary preservation

Sparse-history entities may otherwise have no detailed state remaining
within their retention window. When **Preserve historical boundary state**
is enabled, an experimental Recorder worker task duplicates the most recent
state older than the cutoff into a synthetic row just inside the retained
window, and then performs the scoped purge. It does **not** alter the
current live state machine.

**Risk:** this relies on version-sensitive Home Assistant Recorder internals.
A synthetic state is an approximation, not an actual observation, and can
mislead counters, totals, integrations, and some graphs. Unknown/unavailable
sources are skipped. A failed anchor write prevents that particular purge
batch to protect database integrity. Leave this option OFF unless it has
been tested on disposable SQLite history and you have a verified backup.

## Development and validation

- Source: [derhopp/LessRecords](https://github.com/derhopp/LessRecords)
- English documentation: [requirements](docs/REQUIREMENTS.md) and
  [test plan](docs/TEST_PLAN.md)
- HACS/Marketplace, Home Assistant hassfest, Python/pytest regression
  suite, Ruff and JSON checks run on GitHub Actions for `main`.

A published beta does **not** certify a full real-Recorder database
end-to-end test or backup restoration. The user is responsible for
testing before enabling destructive mode.

## License

MIT — see [LICENSE](LICENSE).

## Large histories and verified batch processing (0.1.0b6)

Large jobs (for example 851 labeled entities) are split into batches of up to
50 entity IDs. Each batch is processed completely on the Recorder worker
before the next batch is queued. Recorder's own purging may require multiple
passes, each of which is requeued internally before a successful completion
is reported to LessRecords. This avoids flooding Recorder's queue with
18 independent long-running jobs.

With boundary preservation enabled, source-state lookup uses bulk metadata
queries rather than a separate source + duplication query for every entity;
anchors are inserted only once even if Recorder needs multiple purge passes.
Completion and worker failures are reflected in the audit. On worker
failure, the remaining batches are still attempted; when a worker never
reports completion within two hours, the run is labeled indeterminate and
remaining batches are not submitted. A queued task can continue after that
timeout. The status sensors retain the last *submitted* request time, not
last completed request time.

**CI tests and worker acknowledgements still do not prove an actual row
count** or guarantee that SQLite disk space shrinks. For a database that
has been heavily purged, use a read-only history check and a verified backup;
repacking/vacuuming is a separate Recorder responsibility.

## Manual Purge Now and Purge Status

Each label purge device has its own **Purge Now** button and **Purge Status**
sensor. Pressing the button starts a manual run of that label **only**; it
does not run other unrelated labels or alter the daily schedule. The same
Recorder validation, 50-entity batching, overlap retention, boundary option,
audit, and per-device simulation rules apply as during scheduled execution.

- **Simulation ON:** Purge Now records only proposed deletions and returns to
  `Idle`; nothing is sent to Recorder.
- **Simulation OFF:** Purge Now submits real, irreversible deletions for
  eligible entities. There is **no additional confirmation or approval**.
- A shared entity matching another label that is simulated remains protected.
  Longest matching retention still wins.
- **Working:** the selected purge device is processing or waiting for the
  Recorder worker. **Idle:** the run completed without detected errors.
  **Error:** validation, Recorder or another runtime failure occurred.
- Error details, run source (`manual` or `scheduled`), and the last
  completion timestamp are exposed as sensor attributes. Existing timestamp
  sensors are unchanged.
- Manual and scheduled purges share a lock. A second manual request during an
  active or already queued run is refused rather than enqueuing overlapping
  Recorder operations. A restarted Home Assistant instance marks previously
  unfinished `Working` states as `Error`.

**Caution:** `Idle` means the execution completed, not proof of a particular
number of deleted SQLite rows. An interrupted or timed-out Recorder task may
continue inside Recorder. Back up your history before enabling live purging.
