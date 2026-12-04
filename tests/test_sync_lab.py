import json
from pathlib import Path
import subprocess
import sys
import unittest

from sync_lab import Lab, exercise

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "task-resurrection.json"


class LabTests(unittest.TestCase):
    def setUp(self):
        self.scenario = json.loads(EXAMPLE.read_text())

    def test_arrival_order_exposes_resurrection(self):
        runs = exercise(self.scenario, "arrival", True)["runs"]
        self.assertEqual([r["pass"] for r in runs], [False, True])
        self.assertEqual(runs[0]["resurrected"], ["task-42"])

    def test_delete_wins_converges_in_both_orders(self):
        result = exercise(self.scenario, "delete-wins", True)
        self.assertTrue(result["pass"])
        self.assertTrue(all(not r["server"] for r in result["runs"]))

    def test_logical_deterministic_even_at_equal_counter(self):
        runs = exercise(self.scenario, "logical", True)["runs"]
        self.assertEqual(runs[0]["server"], runs[1]["server"])

    def test_duplicate_retry_cannot_reverse_later_delete(self):
        lab = Lab({}, ["a", "b"], "arrival")
        for op, client in [("put", "a"), ("sync", "a"), ("delete", "b"),
                           ("sync", "b"), ("retry", "a")]:
            lab.step({"op": op, "client": client, "key": "x", "value": "hello"})
        self.assertEqual(lab.visible(lab.server), {})
        self.assertEqual(lab.trace[-1]["deliveries"][0]["result"], "duplicate")

    def test_unsynced_queue_detected(self):
        scenario = {**self.scenario, "reconnect": [], "after": []}
        runs = exercise(scenario, "arrival")["runs"]
        self.assertEqual(runs[0]["divergent_clients"], self.scenario["clients"])

    def test_invalid_reconnect_rejected(self):
        with self.assertRaises(ValueError):
            exercise({**self.scenario, "reconnect": ["ghost"]}, "arrival")

    def test_cli_status_and_json(self):
        base = [sys.executable, str(ROOT / "sync_lab.py"), str(EXAMPLE), "--json"]
        bad = subprocess.run(base, capture_output=True, text=True)
        ok = subprocess.run(base + ["--policy", "delete-wins"], capture_output=True, text=True)
        self.assertEqual((bad.returncode, ok.returncode), (1, 0))
        self.assertTrue(json.loads(ok.stdout)["pass"])


if __name__ == "__main__":
    unittest.main()
