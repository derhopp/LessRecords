# LessRecords

**Flexible, label-based retention for Home Assistant Recorder's detailed state history.** LessRecords supplements Home Assistant's global auto-purge with different retention periods for entities that carry selected labels.

> [!CAUTION]
> **Live purging permanently deletes historical states.** New purge devices start with **Simulation mode ON**. Turning a device's simulation **OFF** permits real deletion on its next scheduled run **or immediately if you press Purge Now**, with **no additional confirmation**. Verify your entity labels, retention periods, and a restorable Recorder database backup before enabling live purging. Existing simulation switch values are not automatically reset after configuration changes or upgrades.

## Features

- Independently configurable retention periods of **1–3650 whole days** for any number of Home Assistant entity labels (at least one label).
- One shared daily schedule and a **Purge Now** button on every label's virtual purge device.
- A per-device simulation switch and an **Idle / Working / Error** status sensor.
- Longest matching retention wins; any matching label still in simulation protects the shared entity.
- Optional rotating audit file, integration diagnostics and worker-completion logging.
- Optional, experimental preservation of a synthetic historical state at the retention cutoff, **OFF by default**.

Only labels **directly assigned to enabled entity registry entries** are considered. Device and area labels are not inherited. Entities that do not match any configured LessRecords label are not targeted by LessRecords, but Home Assistant's separate global Recorder purge still applies.

## Compatibility and Recorder configuration

LessRecords supports **Home Assistant 2026.11+** with **SQLite Recorder only**. Recorder must be running, with global auto-purge enabled and global retention at least as long as your **longest** label retention.

For example, to keep global history for 365 days while shorter label rules purge selected history earlier:

```yaml
recorder:
  auto_purge: true
  purge_keep_days: 365
```

LessRecords targets **detailed historical state rows**, not long-term statistics, short-term statistics or unrelated event tables. If Recorder's global retention is shorter than your longest LessRecords policy, LessRecords rejects the run. Global Recorder can independently delete history outside the labels covered by LessRecords.

## Installation

### HACS

1. Open **HACS** and add `https://github.com/derhopp/LessRecords` as a custom **Integration** repository if necessary.
2. Install **LessRecords**. To install a beta, select the intended pre-release tag in HACS.
3. Restart Home Assistant.
4. Go to **Settings → Devices & services → Add integration** and search for **LessRecords**.

The documentation on `main` describes the current development branch; the latest published [pre-release](https://github.com/derhopp/LessRecords/releases) may not yet include every feature shown here. Check the release notes for your installed tag.

### Manual installation

Copy the repository directory `custom_components/less_records` to:

```text
<home-assistant-config>/custom_components/less_records/
```

Restart Home Assistant and add the integration under **Settings → Devices & services**.

## Configure LessRecords

During first-time setup, choose a **daily purge time** (default **06:30** in Home Assistant's local time zone), optionally enable the dedicated **audit log** (ON by default), and choose at least one existing Home Assistant label with its retention period. You can add further label rules during setup.

LessRecords creates **one purge device per label**. Every newly created purge device starts with **Simulation mode ON**. No purge starts automatically when the integration is installed or when Home Assistant restarts.

### Central LessRecords controller

| Entity | Function |
| --- | --- |
| **Daily purge time** | Sets the shared schedule for all purge devices. |
| **Audit logging** | Enables or disables the dedicated file, default ON. |
| **Audit log** | Shows the latest event; download diagnostics for recent entries. |

The integration's **Configure** gear opens only **Add purge device**. To change an existing policy, edit the entities on its device. To delete a policy, open its purge device's **context menu → Delete**. Removing a purge device removes its LessRecords rule, **not** any historical Recorder rows. The final remaining policy cannot be removed this way.

### Purge-device entities

| Entity | Function |
| --- | --- |
| **Target label** | Choose another existing label for this rule. |
| **Retention days** | Set the number of whole days, from 1 to 3650. |
| **Simulation mode** | **ON:** audit only. **OFF:** allow irreversible Recorder deletion. |
| **Purge Now** | Run **only this label** immediately, respecting simulation and overlaps. |
| **Purge Status** | `Idle`, `Working` or `Error`, with details in its attributes. |
| **Matching entities** | Number of enabled entities directly carrying the label, including helpers. Physical device count is an attribute. |
| **Last run** | Last scheduled or manual run attempt, including simulation. |
| **Last purge run** | Last submitted live Recorder request; **not** proof of finished deletion. |
| **Next purge run** | Next scheduled evaluation, including while simulating. |
| **Preserve historical boundary state** | Experimental synthetic cutoff state; **OFF by default**. |

Entity names are available in English and German. Device names default to the label name.

## Simulation, overlapping labels and Purge Now

**Simulation ON** means an audit of proposed deletions without changing Recorder history for matching entities. **Simulation OFF** permits actual deletion at the next scheduled run or on **Purge Now**. No secondary approval, scope fingerprint or confirmation dialog is used. Newly added rules simulate by default, while existing simulation switches keep their chosen state when edited.

If an entity has several configured labels, the **longest retention** is applied. If **any** of those labels has simulation ON, that entity remains protected from LessRecords deletion.

Example: label A retains **10 days**, label B **30 days**. An entity carrying both labels uses **30 days** when both labels have simulation OFF. If either label has simulation ON, the shared entity is simulated instead of deleted.

Pressing **Purge Now** runs only the selected label, without triggering unrelated labels or changing the daily schedule. The button returns immediately while the Recorder worker continues. Manual and scheduled runs share a lock: a second manual request during active or queued work is rejected.

### Purge Status

| Status | Meaning |
| --- | --- |
| **Idle** | No run active. The last run finished without a detected error, or this device has not run yet. |
| **Working** | The label is being evaluated, simulated or processed by the Recorder worker. |
| **Error** | Validation, a failed/skipped batch, timeout or interrupted run was detected. |

The status entity also exposes **last error**, **run source** (`manual` / `scheduled`), **last completion**, **last progress**, **completed batch count**, and **current batch wait duration**. After a restart, a persisted unfinished `Working` state becomes `Error`.

`Idle` does **not** prove a specific number of SQLite rows were deleted.

## Large databases and audit logging

LessRecords accepts up to **1,500 targeted entities per run** and splits deletion into batches of up to **50 entities**. The next batch is queued only after the Recorder worker reports that the previous one completed. For example, a purge involving **851 entities** requires **18 batches**. Some batches can succeed even if others fail.

The dedicated rotating audit file defaults to:

```text
/config/less_records_audit.log
```

It is limited to **5 MiB** per file with **four backups**. The integration's **Download diagnostics** action includes a recent excerpt. If the file is disabled, audit events go to the regular Home Assistant log.

| Audit event | Interpretation |
| --- | --- |
| `simulated` | Proposed action only; no deletion submitted for the batch. |
| `request_pending` | About to queue a live batch. |
| `request_submitted` | Queued with Recorder; **not yet completed**. |
| `request_completed` | Recorder reported that the batch processing completed. |
| `request_waiting` | Recorder is still processing the current batch; reports elapsed seconds every five minutes. |
| `request_failed` | A queue/worker operation failed. |
| `request_indeterminate` | Recorder worker ended without a confirmed result, e.g. due to a stopped recorder. |
| `run_completed` | Run finished without detected batch failures. |
| `run_partial` | Some batches failed or were skipped. |
| `blocked` / `skipped_stale_targets` | Technical incompatibility or a changed/invalid target. |

A `request_completed` event does not report the **number of deleted rows** or guarantee that the SQLite database file shrinks. Database compaction is separate.

## Troubleshooting

**History was not deleted:** Check **Simulation mode** first. Then inspect **Purge Status → last error**, the audit log and Recorder errors. Confirm that labels are assigned directly to the intended entities, Recorder uses SQLite, global `auto_purge` is enabled and `purge_keep_days` covers the longest label retention.

**`request_submitted` appears but the purge seems incomplete:** Look for `request_completed`, `request_failed`, `request_indeterminate` and `run_partial`. Recorder may need several processing passes. On large SQLite histories, one batch can take longer than two hours. LessRecords keeps the purge in **Working**, logs periodic `request_waiting` events, and waits for Recorder's real completion instead of abandoning the remaining batches at a fixed two-hour deadline. Do not rely on database file size to verify row deletion; check historical data against a backed-up test instance.

**Purge Now or Purge Status is missing:** Confirm that your installed HACS tag contains those features and restart Home Assistant after upgrading. The `main` branch may be ahead of the published pre-release.

**Another purge is already working:** A concurrent manual run is rejected to avoid overlapping Recorder work. A slow Recorder batch remains **Working** until it reports completion or an actual failure. Other manual purges will not be queued simultaneously.

## Experimental: preserve historical boundary state

Sparse-history entities may otherwise have no remaining state within the retention window. When enabled for a label, LessRecords attempts to create a **synthetic historical state** just inside the cutoff from the last older value, before purging that batch.

This value is **not a real measurement**. It may mislead graphs, counters, totals or integrations that depend on the precise meaning of historical states. This feature relies on version-sensitive Recorder internals, skips unknown/unavailable source values and can fail independently of ordinary purging. **Keep it OFF unless you have tested it on disposable SQLite history and verified your backup.**

## Support and license

Report bugs using [GitHub Issues](https://github.com/derhopp/LessRecords/issues). Include the installed version, relevant Recorder errors, Purge Status attributes and **redacted** audit events; do not post personal entity names or household history publicly.

Source, automated validation and pre-releases are on [GitHub](https://github.com/derhopp/LessRecords). Automated pytest, Ruff, hassfest and HACS checks do not replace a real Recorder end-to-end test or a verified backup restoration.

MIT license — see [LICENSE](LICENSE).
