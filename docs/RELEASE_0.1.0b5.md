# LessRecords 0.1.0b5 — pre-release

**Change in behavior:** Live purge is now controlled **exclusively** by
each purge device's **Simulation mode** switch. This release intentionally
removes the previous additional authorization mechanisms at the project
owner's request.

## Removed

- Per-device **Approve live purge** button and its two-click admin confirmation.
- Scope-approval and fingerprint-based authorization blocking.
- Initial-installation acknowledgement screen.
- Add-purge-device acknowledgement screen.
- The old global dry-run/approval workflow.

## New operational contract

- **Simulation ON:** record possible deletions only; never submit a
  destructive Recorder request.
- **Simulation OFF:** submit matching detailed history to Recorder for
  irreversible purging at the next shared scheduled time, **without further
  prompts or approvals**.
- New devices start in Simulation ON. Existing simulation switch values
  are preserved on updates, restarts, and policy edits.
- Label conflicts still use the longest retention. If any matching
  configured label is in simulation, that shared entity is simulated.
- The UI and English documentation carry conspicuous data-loss warnings
  and instruct operators to verify a restorable backup.

## Remaining technical integrity checks

The integration still refuses unsupported/non-SQLite Recorder configurations,
invalid entity IDs, or incompatible global auto-purge settings. It rechecks
an active batch against current labels to avoid purging an entity that is no
longer eligible. These are technical validity checks, **not secondary user
authorization**.

Dedicated audit-log write failures no longer override an intentionally
selected live purge; the error is reported to Home Assistant logs instead.
Recorder errors and experimental boundary-state insertion failures remain
technical failures, not user approval gates.

## Compatibility and caution

Home Assistant **2026.11+**, **SQLite Recorder only**. Recorder's built-in
auto-purge stays enabled; its `purge_keep_days` must be at least the longest
configured label retention.

**This pre-release can permanently delete history without further
confirmation.** Review all labels, retention periods and Simulation mode
switches before upgrading. Keep a recent tested and restorable backup.
The synthetic retention-boundary datapoint option is experimental and OFF
by default. CI/hassfest/HACS passes do not certify every Recorder runtime
or production database configuration.
