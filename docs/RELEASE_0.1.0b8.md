# LessRecords 0.1.0b8 — pre-release

This beta fixes premature termination of large Home Assistant Recorder purges and repairs the retention-days entity on purge devices.

## Fixes

- **No automatic two-hour abort for a slow Recorder batch.** On large SQLite histories, Recorder may need many internal passes for a single group of up to 50 entities. LessRecords now keeps the device in **Working** until Recorder reports success or an actual failure, and it does not skip the remaining groups simply because a batch needs more than two hours.
- **Progress while waiting:** every five minutes, a `request_waiting` audit event records elapsed time and batch size. The Purge Status sensor exposes `last_progress`, `completed_batches`, and `current_batch_wait_seconds` as additional attributes.
- **Retention days controls:** use a proper Home Assistant `NumberEntityDescription` to fix the Home Assistant platform error about the missing `native_unit_of_measurement` field.
- **Regression coverage:** tests verify slow but successful worker completion even after the former deadline, appropriate error reporting when Recorder has stopped, and the number entity interface. Automated Python tests, Ruff, hassfest and HACS checks must pass before publishing.

## Important operational notes

- **Long-running does not necessarily mean stuck.** Recorder executes deletions in bounded passes and a batch may take many hours on a large SQLite database. This release removes the arbitrary two-hour deadline but does not make SQLite deletes faster.
- **A stopped or unresponsive Recorder still requires attention.** Check Home Assistant logs and LessRecords audit events. Do not start a second concurrent purge while the first is running.
- A successful Recorder acknowledgement is not proof of a particular deleted-row count. Existing global auto-purge and longest matching label retention rules remain unchanged.
- The experimental historical-boundary preservation feature remains off by default.

## Data safety

**Simulation mode ON** only logs proposed deletions. **Simulation mode OFF** allows a real, irreversible purge, including via **Purge Now**, with **no extra confirmation**. Verify that your Home Assistant SQLite Recorder backup can be restored before upgrading or enabling live deletion.

This pre-release supports Home Assistant 2026.11+ with SQLite Recorder. Automated checks cannot replace a real-world end-to-end purge verification on an isolated database.
