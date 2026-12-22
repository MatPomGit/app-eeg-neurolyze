"""Offline protocol and argument tests. No real device is accessed."""
import json
import subprocess
import tempfile
import unittest
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import patch
from eeg_athenalyze.collect_author_eeg import acquisition_args, main, plan, run_session, screen_capture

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

    def brainflow_report(self):
        return {"checks": {"four_channels": True, "has_samples": True,
                             "timestamp_monotonic": True},
                  "recording_elapsed_seconds": 120, "sampling_rate_nominal_hz": 256,
                  "sample_count": 30720, "suspected_long_intervals": 0,
                  "largest_interval_seconds": 1 / 256,
                  "channel_ranges_uv": {str(i): {"fraction_abs_above_700_uv": 0,
                                                     "minimum_uv": -10, "maximum_uv": 10}
                                        for i in range(4)}}
    def test_brainflow_qc_rejects_partial_and_contact_artifacts(self):
        report = self.brainflow_report()
        self.assertEqual(screen_capture("brainflow-eo", 120, report, {"observed_contact": "adequate"})["status"],
                         "SCREEN_PASS_REVIEW_REQUIRED")
        self.assertFalse(screen_capture("brainflow-eo", 120, report, {"observed_contact": "adequate"})["hardware_validated"])
        self.assertIn("operator_contact_not_confirmed", screen_capture("brainflow-eo", 120, report)["reasons"])
        partial = dict(report, recording_elapsed_seconds=90)
        self.assertIn("incomplete_time_span", screen_capture("brainflow-eo", 120, partial)["reasons"])
        artifact = dict(report, channel_ranges_uv={
            **report["channel_ranges_uv"], "0": {"fraction_abs_above_700_uv": 0.1}})
        self.assertEqual(screen_capture("brainflow-ec", 120, artifact)["status"],
                         "SCREEN_REJECT")
        self.assertEqual(screen_capture("brainflow-ec", 120, {})["status"], "SCREEN_REJECT")

    def test_single_large_gap_flat_channel_and_invalid_metrics(self):
        report = self.brainflow_report()
        gap = dict(report, suspected_long_intervals=1, largest_interval_seconds=0.3)
        self.assertIn("large_source_timestamp_gap", screen_capture("brainflow-eo", 120, gap)["reasons"])
        report["channel_ranges_uv"]["0"]["maximum_uv"] = -10
        self.assertIn("flat_or_invalid_channel:0", screen_capture("brainflow-eo", 120, report, {"observed_contact": "adequate"})["reasons"])
        malformed = dict(self.brainflow_report(), suspected_long_intervals=-1)
        self.assertIn("suspected_timestamp_gaps", screen_capture("brainflow-eo", 120, malformed)["reasons"])

    def test_session_keeps_files_and_records_contact_when_qc_fails(self):
        def fake_command(args, log, timeout):
            log.write_text("test fixture", encoding="utf-8")
            if "--output" in args:
                Path(args[args.index("--output") + 1]).write_bytes(b"fixture")
            return 0

        inputs = ["", "", "", "adequate", "no", "", "poor", "yes", ""]
        with tempfile.TemporaryDirectory() as root:
            with patch("eeg_athenalyze.collect_author_eeg.version", return_value="fixture"), \
                 patch("eeg_athenalyze.collect_author_eeg.subprocess.run", side_effect=[
                     SimpleNamespace(returncode=0, stdout="test-sha"),
                     SimpleNamespace(returncode=0, stdout="")]), \
                 patch("eeg_athenalyze.collect_author_eeg.command", side_effect=fake_command), \
                 patch("eeg_athenalyze.collect_author_eeg.time.sleep"), \
                 patch("builtins.input", side_effect=inputs), \
                 patch("eeg_athenalyze.hardware_validation.assess_archive",
                       side_effect=[ValueError("test QC error"), self.brainflow_report()]):
                self.assertEqual(run_session("eoec", "", "", Path(root)), 1)
            folder = next(Path(root).iterdir())
            manifest = json.loads((folder / "manifest.json").read_text())
            self.assertEqual(manifest["status"], "INCOMPLETE")
            self.assertFalse(manifest["eo_ec_comparison_eligible"])
            eo, ec = manifest["attempts"]
            self.assertEqual(eo["status"], "QC_ERROR_RETAINED")
            self.assertEqual(ec["status"], "QC_REJECTED_RETAINED")
            self.assertEqual(eo["contact_check"]["observed_contact"], "adequate")
            self.assertEqual(ec["contact_check"]["placement_adjusted"], "yes")
            self.assertIn("operator_contact_not_confirmed", ec["screen_reasons"])
            for attempt in (eo, ec):
                self.assertTrue((folder / attempt["file"]).exists())
                self.assertEqual(attempt["sha256"], manifest["artifacts"][attempt["file"]])

    def test_m03_host_clock_is_not_packet_loss(self):
        report = {"notification_count": 601, "parsed_notification_count": 601,
                  "eeg_tag_count": 50,
                  "first_eeg_host_seconds": 100., "last_eeg_host_seconds": 160.,
                  "largest_eeg_host_gap_seconds": 0.1, "first_host_monotonic_seconds": 100.,
                  "last_host_monotonic_seconds": 160.,
                  "largest_host_notification_gap_seconds": 0.1}
        passed = screen_capture("ble-01", 60, report)
        self.assertEqual(passed["status"], "SCREEN_PASS_REVIEW_REQUIRED")
        self.assertIsNone(passed["packet_loss_fraction"])
        self.assertIn("incomplete_eeg_receive_span", screen_capture("ble-01", 60, dict(report, last_eeg_host_seconds=100.))["reasons"])
        partial = dict(report, last_host_monotonic_seconds=110.)
        self.assertIn("incomplete_receive_span", screen_capture("ble-01", 60, partial)["reasons"])
        bad = dict(report, largest_host_notification_gap_seconds=0.5)
        self.assertIn("large_host_callback_gap", screen_capture("ble-01", 60, bad)["reasons"])

    def test_m03_passive_empty_timeout_and_pair_disposition(self):
        def fake_command(args, log, timeout):
            log.write_text("fixture", encoding="utf-8")
            if "--output" not in args:
                return 0
            output = Path(args[args.index("--output") + 1])
            if output.stem == "ble-passive":
                output.touch()
                log.write_text("CONNECTED_NO_NOTIFICATIONS", encoding="utf-8")
                return 1
            output.write_bytes(b"fixture")
            if output.stem == "ble-02":
                raise subprocess.TimeoutExpired(args, timeout)
            return 0

        def ble_report(output):
            if output.stem == "ble-passive":
                return {"notification_count": 0, "parsed_notification_count": 0}
            return {"notification_count": 601, "parsed_notification_count": 601,
                    "eeg_tag_count": 601, "first_eeg_host_seconds": 100.,
                    "last_eeg_host_seconds": 160., "largest_eeg_host_gap_seconds": 0.1,
                    "first_host_monotonic_seconds": 100., "last_host_monotonic_seconds": 160.,
                    "largest_host_notification_gap_seconds": 0.1}

        with tempfile.TemporaryDirectory() as root:
            with patch("eeg_athenalyze.collect_author_eeg.version", return_value="fixture"), \
                 patch("eeg_athenalyze.collect_author_eeg.subprocess.run", side_effect=[
                     SimpleNamespace(returncode=0, stdout="test-sha"),
                     SimpleNamespace(returncode=0, stdout="")]), \
                 patch("eeg_athenalyze.collect_author_eeg.command", side_effect=fake_command), \
                 patch("builtins.input", return_value=""), \
                 patch("eeg_athenalyze.ble_notification_qc.summarize_notification_journal", side_effect=ble_report), \
                 patch("eeg_athenalyze.hardware_validation.assess_archive", return_value=self.brainflow_report()), \
                 patch("eeg_athenalyze.backend_comparison.write_comparison") as compare:
                self.assertEqual(run_session("m03", "Muse", "", Path(root)), 1)
            folder = next(Path(root).iterdir())
            manifest = json.loads((folder / "manifest.json").read_text())
            self.assertEqual(manifest["status"], "INCOMPLETE")
            self.assertEqual(len(manifest["attempts"]), 7)
            self.assertEqual(manifest["attempts"][0]["status"], "PASSIVE_NO_NOTIFICATIONS_OBSERVED")
            timed_out = manifest["attempts"][3]
            self.assertEqual(timed_out["error_type"], "TimeoutExpired")
            self.assertEqual(timed_out["status"], "FAILED")
            self.assertEqual(timed_out["sha256"], manifest["artifacts"]["ble-02.jsonl"])
            self.assertEqual([p["status"] for p in manifest["m03_pairs"]],
                             ["INDEPENDENT_DIAGNOSTICS_ONLY",
                              "NOT_COMPARED_SCREEN_OR_CAPTURE_FAILED",
                              "INDEPENDENT_DIAGNOSTICS_ONLY"])
            self.assertEqual(compare.call_count, 2)
            self.assertFalse(manifest["m03_sample_alignment_verified"])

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
