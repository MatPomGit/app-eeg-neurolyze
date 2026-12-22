"""Offline protocol and argument tests. No real device is accessed."""
import unittest
from pathlib import Path
from unittest.mock import patch
from eeg_athenalyze.collect_author_eeg import acquisition_args, main, plan, screen_capture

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

    def test_brainflow_qc_rejects_partial_and_contact_artifacts(self):
        report = {"checks": {"four_channels": True, "has_samples": True,
                             "timestamp_monotonic": True},
                  "recording_elapsed_seconds": 120, "sampling_rate_nominal_hz": 256,
                  "sample_count": 30720, "suspected_long_intervals": 0,
                  "channel_ranges_uv": {str(i): {"fraction_abs_above_700_uv": 0}
                                        for i in range(4)}}
        self.assertEqual(screen_capture("brainflow-eo", 120, report)["status"],
                         "SCREEN_PASS_REVIEW_REQUIRED")
        self.assertFalse(screen_capture("brainflow-eo", 120, report)["hardware_validated"])
        partial = dict(report, recording_elapsed_seconds=90)
        self.assertIn("incomplete_time_span", screen_capture("brainflow-eo", 120, partial)["reasons"])
        artifact = dict(report, channel_ranges_uv={
            **report["channel_ranges_uv"], "0": {"fraction_abs_above_700_uv": 0.1}})
        self.assertEqual(screen_capture("brainflow-ec", 120, artifact)["status"],
                         "SCREEN_REJECT")
        self.assertEqual(screen_capture("brainflow-ec", 120, {})["status"], "SCREEN_REJECT")

    def test_m03_host_clock_is_not_packet_loss(self):
        report = {"notification_count": 100, "parsed_notification_count": 100,
                  "eeg_tag_count": 50, "first_host_monotonic_seconds": 100.,
                  "last_host_monotonic_seconds": 160.,
                  "largest_host_notification_gap_seconds": 0.1}
        passed = screen_capture("ble-01", 60, report)
        self.assertEqual(passed["status"], "SCREEN_PASS_REVIEW_REQUIRED")
        self.assertIsNone(passed["packet_loss_fraction"])
        partial = dict(report, last_host_monotonic_seconds=110.)
        self.assertIn("incomplete_receive_span", screen_capture("ble-01", 60, partial)["reasons"])
        bad = dict(report, largest_host_notification_gap_seconds=0.5)
        self.assertIn("large_host_callback_gap", screen_capture("ble-01", 60, bad)["reasons"])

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
