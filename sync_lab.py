"""Deterministic offline-first sync simulator. No network or dependencies."""
import argparse
from copy import deepcopy
from dataclasses import asdict, dataclass, field
from itertools import permutations
import json
from pathlib import Path
import sys

MAX_ORDERS = 720


@dataclass(frozen=True)
class Change:
    key: str
    value: str | None
    logical: int
    actor: str

    @property
    def stamp(self):
        return self.logical, self.actor


@dataclass
class Client:
    records: dict = field(default_factory=dict)
    pending: list = field(default_factory=list)
    sent: list = field(default_factory=list)
    clock: int = 0


class Lab:
    def __init__(self, initial, clients, policy):
        if policy not in ("arrival", "logical", "delete-wins"):
            raise ValueError("unknown conflict policy")
        self.policy = policy
        self.server = {k: Change(k, v, 0, "") for k, v in initial.items()}
        self.clients = {name: Client(dict(self.server)) for name in clients}
        self.delivered = set()
        self.trace = []

    @staticmethod
    def visible(records):
        return {k: c.value for k, c in sorted(records.items()) if c.value is not None}

    def merge(self, op):
        if op.stamp in self.delivered:
            return "duplicate"
        self.delivered.add(op.stamp)
        old = self.server.get(op.key)
        if old and self.policy != "arrival":
            if self.policy == "delete-wins":
                if old.value is None and op.value is not None:
                    return "blocked by tombstone"
                if old.value is not None and op.value is None:
                    self.server[op.key] = op
                    return "delete won"
            if old.stamp >= op.stamp:
                return "older logical stamp"
        self.server[op.key] = op
        return "applied"

    def step(self, event):
        kind, actor = event["op"], event["client"]
        c = self.clients[actor]
        outcomes = []
        if kind in ("put", "delete"):
            c.clock += 1
            change = Change(event["key"], event["value"] if kind == "put" else None,
                            c.clock, actor)
            c.pending.append(change)
            c.records[change.key] = change
        elif kind in ("sync", "retry"):
            if kind == "sync":
                batch = tuple(c.pending)
                c.pending.clear()
                c.sent = batch
            else:
                batch = c.sent
            for change in batch:
                outcomes.append({"change": asdict(change), "result": self.merge(change)})
            if kind == "sync":
                c.records = dict(self.server)
                c.clock = max([c.clock, *(r.logical for r in self.server.values())])
        else:
            raise ValueError(f"unknown operation: {kind}")
        self.trace.append({"event": deepcopy(event), "deliveries": outcomes,
                           "server": self.visible(self.server),
                           "local": self.visible(c.records)})

    def result(self, required_deleted, require_converged):
        server = self.visible(self.server)
        clients = {name: self.visible(c.records) for name, c in self.clients.items()}
        resurrected = sorted(k for k in required_deleted if k in server)
        divergent = sorted(name for name, view in clients.items()
                           if view != server or self.clients[name].pending)
        return {"pass": not resurrected and (not require_converged or not divergent),
                "server": server, "clients": clients, "resurrected": resurrected,
                "divergent_clients": divergent, "trace": self.trace}


def validate(scenario):
    if not isinstance(scenario, dict):
        raise ValueError("scenario must be an object")
    clients = scenario["clients"]
    if (not isinstance(clients, list) or not clients
            or any(not isinstance(c, str) or not c for c in clients)
            or len(set(clients)) != len(clients)):
        raise ValueError("clients must be distinct, nonempty names")
    initial = scenario.get("initial", {})
    if not isinstance(initial, dict) or any(not isinstance(x, str) for x in initial.values()):
        raise ValueError("initial must be a mapping from keys to strings")
    for section in ("before", "after"):
        events = scenario.get(section, [])
        if not isinstance(events, list):
            raise ValueError(f"{section} must be an array")
        for event in events:
            if not isinstance(event, dict) or event.get("client") not in clients:
                raise ValueError(f"invalid event or unknown client in {section}")
            op = event.get("op")
            if op not in {"put", "delete", "sync", "retry"}:
                raise ValueError(f"invalid operation: {op}")
            if op in {"put", "delete"} and not isinstance(event.get("key"), str):
                raise ValueError(f"{op} requires a string key")
            if op == "put" and not isinstance(event.get("value"), str):
                raise ValueError("put requires a string value")
    order = scenario.get("reconnect", clients)
    if (not isinstance(order, list) or any(c not in clients for c in order)
            or len(order) != len(set(order))):
        raise ValueError("reconnect must list distinct known clients")
    deleted = scenario.get("expect_deleted", [])
    if not isinstance(deleted, list) or any(not isinstance(k, str) for k in deleted):
        raise ValueError("expect_deleted must list string keys")
    if not isinstance(scenario.get("expect_converged", True), bool):
        raise ValueError("expect_converged must be true or false")
    return clients, initial, order, deleted


def exercise(scenario, policy, explore=False):
    clients, initial, order, deleted = validate(scenario)
    if explore and len(order) > 6:
        raise ValueError(f"exploration is limited to {MAX_ORDERS} permutations")
    results = []
    for ordered in (permutations(order) if explore else [order]):
        lab = Lab(initial, clients, policy)
        for event in scenario.get("before", []):
            lab.step(event)
        for actor in ordered:
            lab.step({"op": "sync", "client": actor})
        for event in scenario.get("after", []):
            lab.step(event)
        result = lab.result(deleted, scenario.get("expect_converged", True))
        result["order"] = list(ordered)
        results.append(result)
    return {"policy": policy, "pass": all(r["pass"] for r in results), "runs": results}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("scenario", type=Path)
    p.add_argument("--policy", choices=("arrival", "logical", "delete-wins"),
                   default="arrival")
    p.add_argument("--explore", action="store_true", help="try all reconnect orders")
    p.add_argument("--json", action="store_true", help="emit full replay traces")
    args = p.parse_args(argv)
    try:
        result = exercise(json.loads(args.scenario.read_text(encoding="utf-8")),
                          args.policy, args.explore)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f"Invalid scenario: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        for run in result["runs"]:
            print(f"{'PASS' if run['pass'] else 'FAIL'} | {' → '.join(run['order']) or '(none)'}"
                  f" | resurrected: {', '.join(run['resurrected']) or '-'}"
                  f" | divergent: {', '.join(run['divergent_clients']) or '-'}")
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
