# LessRecords 0.1.0b7 — pre-release

This pre-release adds immediate per-label purge actions, observable run status, and a consolidated English user guide. It includes all fixes from 0.1.0b6.

## New: Purge Now on every label purge device

- Press **Purge Now** on a label device to run **that label only**, without changing the shared daily schedule or manually running unrelated label rules.
- The button returns immediately while the Recorder worker processes the run. A second manual trigger is rejected while a purge is already active or pending.
- The button uses the label's existing **Simulation mode** and retention. **Simulation ON** only logs proposed deletions; **Simulation OFF** may irreversibly purge detailed history **immediately, without an additional confirmation**.
- Matching labels retain their overlap semantics: longest retention wins, and an entity with *any* simulated matching label is protected from LessRecords deletion.

## New: Purge Status on every label purge device

- **Idle:** no run is active and the last execution finished without detected errors, or no run has occurred.
- **Working:** the label is being evaluated, simulated, or processed by the Recorder worker.
- **Error:** validation, Recorder failures, skipped/failed batches, or interrupted runs were detected.
- Attributes include the last error, whether the run was `manual` or `scheduled`, and the last completion timestamp.
- A previously persisted `Working` status is changed to `Error` on restart rather than misleadingly reporting success.

## Documentation

- The English README is now a single user-oriented installation, setup, operation, diagnostics and troubleshooting guide.
- Obsolete `docs/REQUIREMENTS.md` and `docs/TEST_PLAN.md` were removed. Historical release notes remain available.

## Important: irreversible deletion

New purge devices start with Simulation ON; existing devices retain their switch setting. **Turning Simulation OFF enables actual Recorder history deletion without further approval, including immediately via Purge Now.** Check your direct entity labels, whole-day retention periods, and a tested/restorable SQLite Recorder backup before using it.

**Compatibility:** Home Assistant 2026.11+ with SQLite Recorder only. Global Recorder auto-purge must remain enabled; `purge_keep_days` must be at least as long as the longest LessRecords retention. Historical boundary-state preservation is experimental and OFF by default.

## Validation

Automated functional/safety tests, Ruff, hassfest and HACS checks must pass on the release commit before this pre-release is published. These checks do **not** substitute for real database end-to-end testing or verified backup restoration.
