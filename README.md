# Offline Sync Lab

Replay offline edits against a small deterministic sync model. Try every reconnect
order, inspect the result, and turn a failure into a portable scenario fixture.
No service, credentials, dependencies, or network calls. Python 3.10+.

## Demo: a deleted task comes back

```sh
python3 sync_lab.py examples/task-resurrection.json --explore
python3 sync_lab.py examples/task-resurrection.json --policy delete-wins --explore
```

Alice deletes a task while offline. Bob edits the same task. Under arrival-order
resolution, syncing Alice then Bob resurrects it; reversing the order doesn't.
The tombstone policy keeps it deleted in both orders. Add `--json` to inspect
each delivery, duplicate retry, and post-step local and server state. A failing
assertion exits 1, a passing run exits 0, and invalid input exits 2.

## Model and fixture format

- List replicas in `clients` and optionally seed string-valued records in
  `initial`. In `before`, schedule offline `put` (with key and value) or
  `delete` (with key) operations; every event requires a client.
- `reconnect` lists the clients to sync. With `--explore`, every permutation
  of those clients is tested, up to six clients. Use `after` for subsequent
  edits, `sync` (push pending writes then pull), or `retry` (redeliver the
  last batch without pulling).
- `expect_deleted` lists keys that must not be live at the end.
  `expect_converged` defaults to true and requires every replica to match
  the server view with no writes still queued.
- `arrival` applies accepted operations in server delivery order. `logical`
  uses a Lamport-style counter with client ID as the tie-breaker.
  `delete-wins` retains permanent tombstones (no undelete or ID reuse).
  All policies deduplicate operations by client ID and logical counter.

This is a simulator, not a sync server or an adapter for a production database.
It models a single coordinator, complete point-in-time pulls, and in-memory
state; it does not model arbitrary partitions, tombstone expiry, or
cross-record transactions. Use synthetic scenario data.

```sh
python3 -m unittest discover -s tests -v
```
