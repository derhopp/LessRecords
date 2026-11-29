# LessRecords testing plan — simulation-only decision gate

## Required automated CI checks

- Python 3.14 / Home Assistant 2026.11 pytest regression tests.
- Ruff lint, Python compilation and JSON translations/manifest validation.
- Home Assistant hassfest and HACS/Marketplace validation.

## Critical regression matrix

| Scenario | Expected behavior |
| --- | --- |
| Newly created purge device | Simulation mode ON |
| Existing device restarted or updated | Simulation unchanged |
| Simulated device at scheduled time | Audit only; no Recorder request |
| Simulation OFF, without approval or fingerprint | Direct, explicit Recorder request |
| Retention or label changed | Preserve Simulation mode; no new authorization |
| Integration setup or added label | No warning-acknowledgement form |
| Device context-menu removal | Only remove policy/device; no immediate Recorder write |
| Overlapping labels with one simulated | Shared entity is not deleted |
| Overlapping live labels | Longest retention period used |
| Unmatched or disabled entities | Never targeted by LessRecords |
| Stale label/retention mapping during active run | Skip stale batch |
| Audit file unwritable, Simulation OFF | Log the error and still submit Recorder request |
| Recorder submission fails | Record failure; do not claim deletion |
| Wrong backend / Recorder unavailable / incompatible global purge | No unsupported SQL operation |
| Sparse boundary opt-in | Only technical Recorder-worker path, OFF by default |
| Three timestamp sensors | Visible with distinct names and correct run semantics |
| Matching entities | Count enabled directly labeled entities, not physical devices |

## Manual tests needed before production use

- Run simulation and live requests on a disposable, backed-up SQLite
  Recorder database with sparse, overlapping and unlabeled entities.
- Verify timestamps, shared schedule, audit logs, independent device modes,
  label retargeting and Recorder's global auto-purge coexistence.
- Test backup restoration and experimental boundary-state compatibility.
- Confirm HACS installation from the correct published pre-release.

Passing automated CI is mandatory for a beta but does not prove that the
integration has passed all manual Recorder end-to-end testing.

## High-cardinality Recorder regression cases (0.1.0b6)

- [ ] 851 entities in 50-entity batches results in 18 sequential submissions;
  at most one worker Future remains pending at any time.
- [ ] Recorder `purge_entity_data` returns False twice and then True: the
  worker requeues itself and resolves its Future only on the third pass.
- [ ] Exceptions in the Recorder thread are forwarded as failed batch outcomes;
  no success or row deletion is claimed.
- [ ] An individual failed batch is logged without suppressing subsequent
  eligible batches; the run summary marks partial success.
- [ ] A hung task is reported as indeterminate; stop queuing new work.
- [ ] For 50 sparse entities, boundary lookups use O(1) SQL roundtrips,
  insert anchors once, and never write from the event loop.
- [ ] Manual test on a disposable full Home Assistant SQLite Recorder database:
  verify actual deletion of pre-cutoff states, idempotency, sparse boundary
  rows, queue fairness, restart recovery, and 800+ entity performance.

## Per-label manual run and status

- [ ] Both EN/DE device labels and unique IDs show a Purge Now button and
  Purge Status sensor (Idle, Working, Error).
- [ ] Simulation ON + Purge Now records a simulation and never calls Recorder;
  Simulation OFF performs the real purge, without another confirmation.
- [ ] Manual label A does not purge unrelated label B. Shared entities use
  longest-retention semantics and remain simulated if another label is ON.
- [ ] Purge Status becomes Working before Recorder completion and Idle only
  after the final Future resolves; worker failures and preflight errors
  produce Error and retain a helpful error attribute.
- [ ] Concurrent manual presses and manual/scheduled overlap cannot queue
  extra work. Manual pressing does not adjust the next scheduled daily run.
- [ ] After a restart, persisted Working status must become Error.
- [ ] Large 851+ entity runs retain sequential Recorder batching and do not
  regress due to manual triggering.
