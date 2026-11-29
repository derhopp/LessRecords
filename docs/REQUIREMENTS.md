# LessRecords — v0.1.0b5 behavior and constraints

## User-owned destructive operation

**There is exactly one user-facing gate: per-device Simulation mode.**
New purge devices start with Simulation ON; existing saved switches stay as
configured across startup, upgrades, policy changes, label changes and device
removal. ON means log a proposed purge without deleting any Recorder rows.
OFF means submit the eligible matching rows to Recorder for irreversible
deletion at the next shared scheduled time. No confirmation, consent dialog,
scope fingerprint or separate activation button is required.

The user bears responsibility for label selection, retention and a verified
restorable backup. The UI displays short German and English data-loss warnings
at setup, in the add-device form and as a simulation-switch attribute.
Documentation foregrounds these risks.

## Policies and entity mapping

- At least one label; each retention is an integer 1–3650 days.
- Multiple labels can match an entity; longest retention is the deletion cutoff.
- Any simulated matching configured label protects the shared entity.
- Only directly labeled, enabled entity registry entries are eligible.
- No inherited area or device labels. No matching label means no LessRecords
  deletion; Recorder's own global purge remains independent.
- One shared daily schedule and optional rotating audit log, both editable
  on the integration hub. Purge rules are added in integration options and
  removed through the device context menu.
- No purge on startup; no missed-run automatic replay.

## Technical integrity checks (not user-consent gates)

- SQLite Recorder only, with running/ready Recorder and the supported
  `recorder.purge_entities` service.
- Keep global Recorder auto-purge enabled with `purge_keep_days` at least
  the longest LessRecords retention, to avoid competing retention rules.
- Explicit entity ID batches only, 50 per request and maximum 1500 targets
  per run; no direct wildcard purges.
- A batch is rechecked against current labels and policy before service
  submission. Changed/stale targets are skipped to avoid deleting an entity
  no longer matching the rule. This is data integrity, not a user-approval
  mechanism.
- An optional audit-file write error is logged, but a user-selected live
  request is not blocked solely because its log file cannot be written.
- Recorder submission errors are reported as failures; `request_submitted`
  is never labeled as verified row deletion.

## Experimental cutoff-state preservation

Optional per-label, default OFF, and requires SQLite. Writes a synthetic
state based on the last historical state before the cutoff via Recorder's
internal worker API, then purges the same batch. This is an experimental
internal API and may misrepresent stateful or cumulative sensors. Missing,
unknown or unavailable sources are not fabricated; a database-write failure
stops that batch to preserve database integrity.

## Release requirements

Functional and regression tests, HACS/Marketplace and hassfest validation
must pass on the release commit. Full disposable SQLite Recorder end-to-end
testing remains a separate production-risk requirement. Release only as an
explicitly requested **GitHub pre-release**, never as a stable release.
