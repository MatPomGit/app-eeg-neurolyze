"""Offline protocol and argument tests. No real device is accessed."""
import unittest
from pathlib import Path
from unittest.mock import patch
from eeg_athenalyze.collect_author_eeg import acquisition_args, main, plan

class CollectorTests(unittest.TestCase):
    def test_six_serial_trials_and_passive(self):
        runs = plan("m03")
        self.assertEqual(len(runs), 7)
        self.assertEqual(runs[0], ("ble-passive", 15, "diagnostic"))
        for i in range(3):
            self.assertEqual(runs[2*i+1], (f"ble-{i+1:02d}", 60, "rest"))
            self.assertEqual(runs[2*i+2], (f"brainflow-{i+1:02d}", 60, "rest"))

    def test_real_brainflow_commands(self):
        args = acquisition_args("brainflow-01", 60, Path("sample.eegz"), "", "local")
        self.assertIn("record", args)
        self.assertIn("muse-athena", args)
        self.assertIn("--no-low-latency", args)
        self.assertIn("p21", args)
        self.assertNotIn("synthetic-record", args)
        self.assertEqual(args[-2:], ["--serial-number", "local"])

    def test_passive_never_starts_stream(self):
        args = acquisition_args("ble-passive", 15, Path("passive.jsonl"), "Muse")
        self.assertNotIn("--start-stream", args)
        self.assertIn("--start-stream", acquisition_args("ble-01", 60, Path("run.jsonl"), "Muse"))

    def test_eoec_separate(self):
        self.assertEqual(plan("eoec"), [("brainflow-eo", 120, "eyes_open"), ("brainflow-ec", 120, "eyes_closed")])

    @patch("eeg_athenalyze.collect_author_eeg.run_session")
    def test_consent_and_name_required(self, run):
        for args in ([], ["--consent", "--protocol", "m03"]):
            with self.assertRaises(SystemExit):
                main(args)
        run.assert_not_called()
        run.return_value = 0
        self.assertEqual(main(["--consent", "--protocol", "m03", "--name", "Muse"]), 0)
        run.assert_called_once()

if __name__ == "__main__":
    unittest.main()
