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
