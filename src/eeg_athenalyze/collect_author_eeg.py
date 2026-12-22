"""Local acquisition of the author's EEG with Muse S Athena (no simulation)."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
from importlib.metadata import PackageNotFoundError, version
import json
import math
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import time


def plan(protocol: str) -> list[tuple[str, int, str]]:
    """Return fixed capture duration and operator condition; never label samples."""
    if protocol == "eoec":
        return [("brainflow-eo", 120, "eyes_open"), ("brainflow-ec", 120, "eyes_closed")]
    if protocol == "m03":
        return [("ble-passive", 15, "diagnostic")] + [
            (f"{backend}-{pair:02d}", 60, "rest")
            for pair in range(1, 4)
            for backend in ("ble", "brainflow")
        ]
    raise ValueError("Unknown protocol")


def acquisition_args(run: str, duration: int, output: Path, name: str,
                     serial: str = "") -> list[str]:
    """Route real captures only through the supported, existing CLI."""
    if run.startswith("ble-"):
        command = ["-m", "eeg_athenalyze.ble_raw_collector", "--name", name,
                   "--duration", str(duration), "--output", str(output)]
        if run != "ble-passive":
            command += ["--start-stream", "--preset", "p21"]
        return command
    if run.startswith("brainflow-"):
        command = ["-m", "eeg_athenalyze", "record", "--device", "muse-athena",
                   "--duration", str(duration), "--preset", "p21",
                   "--no-low-latency", "--output", str(output)]
        if serial:
            command += ["--serial-number", serial]
        return command
    raise ValueError("Unknown capture")


def utc() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def command(args: list[str], log: Path, timeout: int) -> int:
    with log.open("x", encoding="utf-8") as stream:
        return subprocess.run([sys.executable, *args], stdout=stream,
                              stderr=subprocess.STDOUT, timeout=timeout,
                              check=False).returncode


def write_manifest(folder: Path, manifest: dict) -> None:
    temporary = folder / "manifest.tmp"
    temporary.write_text(json.dumps(manifest, indent=2, allow_nan=False) + "\n",
                         encoding="utf-8")
    temporary.replace(folder / "manifest.json")


# Conservative exploratory thresholds; these are not validated Muse hardware limits.
QC_POLICY = {
    "minimum_duration_fraction": 0.99,
    "maximum_gap_fraction": 0.02,
    "maximum_source_gap_seconds": 0.1,
    "maximum_high_amplitude_fraction": 0.05,
    "maximum_invalid_notification_fraction": 0.01,
    "maximum_host_gap_seconds": 0.2,
}


def finite_number(value: object) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def screen_capture(run: str, duration: int, report: dict,
                   contact: dict | None = None) -> dict:
    """Screen for incomplete captures. All passes require human contact review."""
    reasons: list[str] = []
    if run.startswith("brainflow-"):
        checks = report.get("checks")
        checks = checks if isinstance(checks, dict) else {}
        for key in ("four_channels", "has_samples", "timestamp_monotonic"):
            if checks.get(key) is not True:
                reasons.append(key)
        span = report.get("recording_elapsed_seconds")
        fs = report.get("sampling_rate_nominal_hz")
        count = report.get("sample_count")
        if not finite_number(span) or span < duration * QC_POLICY["minimum_duration_fraction"]:
            reasons.append("incomplete_time_span")
        if type(count) is not int or not finite_number(fs) or fs <= 0 or count < duration * fs * QC_POLICY["minimum_duration_fraction"]:
            reasons.append("insufficient_sample_count")
        gaps = report.get("suspected_long_intervals")
        if type(gaps) is not int or gaps < 0 or type(count) is not int or count <= 1 or gaps / (count - 1) > QC_POLICY["maximum_gap_fraction"]:
            reasons.append("suspected_timestamp_gaps")
        largest = report.get("largest_interval_seconds")
        if not finite_number(largest) or largest <= 0 or largest > QC_POLICY["maximum_source_gap_seconds"]:
            reasons.append("large_source_timestamp_gap")
        channels = report.get("channel_ranges_uv")
        if not isinstance(channels, dict) or len(channels) != 4:
            reasons.append("missing_channel_statistics")
        else:
            for channel, values in channels.items():
                values = values if isinstance(values, dict) else {}
                fraction = values.get("fraction_abs_above_700_uv")
                if not finite_number(fraction) or not 0 <= fraction <= QC_POLICY["maximum_high_amplitude_fraction"]:
                    reasons.append(f"high_amplitude_fraction:{channel}")
                low, high = values.get("minimum_uv"), values.get("maximum_uv")
                if not finite_number(low) or not finite_number(high) or high <= low:
                    reasons.append(f"flat_or_invalid_channel:{channel}")
        if run in ("brainflow-eo", "brainflow-ec") and (not isinstance(contact, dict) or contact.get("observed_contact") != "adequate"):
            reasons.append("operator_contact_not_confirmed")
    else:
        total = report.get("notification_count")
        valid = report.get("parsed_notification_count")
        if type(total) is not int or total < 2 or type(valid) is not int or not 0 <= valid <= total or (total - valid) / total > QC_POLICY["maximum_invalid_notification_fraction"]:
            reasons.append("invalid_notifications")
        if run != "ble-passive":
            if type(report.get("eeg_tag_count")) is not int or report["eeg_tag_count"] <= 0:
                reasons.append("no_eeg_tags")
            eeg_first = report.get("first_eeg_host_seconds")
            eeg_last = report.get("last_eeg_host_seconds")
            eeg_gap = report.get("largest_eeg_host_gap_seconds")
            if not finite_number(eeg_first) or not finite_number(eeg_last) or eeg_last - eeg_first < duration * QC_POLICY["minimum_duration_fraction"]:
                reasons.append("incomplete_eeg_receive_span")
            if not finite_number(eeg_gap) or not 0 <= eeg_gap <= QC_POLICY["maximum_host_gap_seconds"]:
                reasons.append("large_eeg_callback_gap")
            first = report.get("first_host_monotonic_seconds")
            last = report.get("last_host_monotonic_seconds")
            if not finite_number(first) or not finite_number(last) or not math.isfinite(last - first) or last - first < duration * QC_POLICY["minimum_duration_fraction"]:
                reasons.append("incomplete_receive_span")
            gap = report.get("largest_host_notification_gap_seconds")
            if not finite_number(gap) or not 0 <= gap <= QC_POLICY["maximum_host_gap_seconds"]:
                reasons.append("large_host_callback_gap")
    return {
        "status": "SCREEN_REJECT" if reasons else "SCREEN_PASS_REVIEW_REQUIRED",
        "reasons": reasons, "policy": QC_POLICY,
        "hardware_validated": False, "packet_loss_fraction": None,
        "interpretation": "Software-only screening; contact, physical timing, packet loss and sample alignment are not verified.",
    }


def operator_contact() -> dict:
    """Record operator observations, not measured impedance or reference quality."""
    def choose(prompt: str, choices: tuple[str, ...]) -> str:
        value = input(prompt).strip().lower()
        return value if value in choices else "unknown"

    return {
        "method": "operator_observation_not_instrumental",
        "observed_contact": choose(
            "Electrode seating/contact (adequate/poor/unknown): ",
            ("adequate", "poor", "unknown")),
        "placement_adjusted": choose(
            "Headset/electrode position changed since prior block or setup (yes/no/unknown): ",
            ("yes", "no", "unknown")),
    }


def run_session(protocol: str, name: str, serial: str, root: Path) -> int:
    """Capture serially; retain failed attempts and partial files locally."""
    dependencies = ["brainflow", "numpy"] + (["bleak"] if protocol == "m03" else [])
    installed = {package: version(package) for package in dependencies}
    repo = Path(__file__).resolve().parents[2]
    root = root.resolve()
    if root.is_relative_to(repo):
        raise ValueError("Choose an output root outside the Git checkout.")
    result = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"],
                            capture_output=True, text=True, check=False)
    if result.returncode:
        raise RuntimeError("Run from an identifiable Git checkout.")
    dirty = subprocess.run(["git", "-C", str(repo), "status", "--porcelain",
                            "--untracked-files=no"], capture_output=True, text=True,
                           check=True)
    if dirty.stdout.strip():
        raise RuntimeError("Use a checkout without modified tracked files.")
    root.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="athena-", dir=root))
    manifest = {"schema": 1, "protocol": protocol, "consent": "operator_own_eeg",
                "started_utc": utc(), "source_commit": result.stdout.strip(),
                "script_sha256": sha256(Path(__file__)), "qc_policy": QC_POLICY,
                "python": platform.python_version(), "system": platform.system(),
                "system_release": platform.release(), "dependencies": installed,
                "preset": "p21", "low_latency": False,
                "hardware_validated": False, "status": "RUNNING",
                "attempts": []}
    write_manifest(folder, manifest)
    print(f"Local output: {folder}", flush=True)
    failed = False
    try:
        manifest["firmware"] = input("Firmware (optional; do not enter a serial number): ").strip()
        manifest["bluetooth_adapter_driver"] = input("Bluetooth adapter/driver version (optional): ").strip()
        write_manifest(folder, manifest)
        if command(["-m", "eeg_athenalyze", "devices", "check", "--device", "muse-athena"],
                   folder / "preflight.log", 60):
            raise RuntimeError("BrainFlow descriptor check failed; see preflight.log.")
        if protocol == "m03":
            input("Close all other Muse/BLE programs. Press Enter for GATT inspection. ")
            if command([str(repo / "tools" / "diagnose_muse_gatt.py"), "--name", name],
                       folder / "gatt.log", 60):
                raise RuntimeError("GATT inspection failed; see gatt.log.")
            from eeg_athenalyze.ble_notification_qc import summarize_notification_journal
        else:
            input("Sit comfortably, adjust electrodes, keep eyes open. Press Enter to stabilize. ")
            time.sleep(30)
        for label, duration, condition in plan(protocol):
            is_ble = label.startswith("ble-")
            output = folder / (label + (".jsonl" if is_ble else ".eegz"))
            if condition == "eyes_closed":
                print("Rest for 30 seconds; prepare to close your eyes.", flush=True)
                time.sleep(30)
            contact = operator_contact() if protocol == "eoec" else None
            input(f"{label}: {condition}, {duration}s. Adopt the requested condition now. Confirm one headset only; press Enter to begin. ")
            entry = {"run": label, "condition_instruction": condition,
                     "contact_check": contact,
                     "reconnection_artifact_check": "not_instrumentally_verified",
                     "duration_requested_seconds": duration, "started_utc": utc(),
                     "status": "RUNNING", "file": output.name}
            manifest["attempts"].append(entry)
            write_manifest(folder, manifest)
            try:
                code = command(acquisition_args(label, duration, output, name, serial),
                               folder / (label + ".log"), duration + 120)
            except subprocess.TimeoutExpired:
                code = None
                entry["error_type"] = "TimeoutExpired"
            entry.update(exit_code=code, ended_utc=utc())
            entry["status"] = "CAPTURE_COMPLETE_QC_PENDING" if code == 0 and output.is_file() else "FAILED"
            write_manifest(folder, manifest)
            if output.is_file():
                entry["sha256"] = sha256(output)
                try:
                    if is_ble:
                        report = summarize_notification_journal(output)
                        (folder / (label + "-qc.json")).write_text(
                            json.dumps(report, indent=2, allow_nan=False), encoding="utf-8")
                    else:
                        from eeg_athenalyze.hardware_validation import assess_archive
                        report = assess_archive(output, folder / (label + "-qc.json"))
                    screening = screen_capture(label, duration, report, contact)
                    (folder / (label + "-screen.json")).write_text(
                        json.dumps(screening, indent=2, allow_nan=False), encoding="utf-8")
                    entry["screen_status"] = screening["status"]
                    entry["screen_reasons"] = screening["reasons"]
                    if label == "ble-passive" and code == 1 and report.get("notification_count") == 0 and "CONNECTED_NO_NOTIFICATIONS" in (folder / (label + ".log")).read_text(encoding="utf-8", errors="replace"):
                        entry["status"] = "PASSIVE_NO_NOTIFICATIONS_OBSERVED"
                    elif entry["status"] == "CAPTURE_COMPLETE_QC_PENDING":
                        entry["status"] = ("CAPTURE_COMPLETE_REVIEW_PENDING"
                                           if not screening["reasons"] else "QC_REJECTED_RETAINED")
                except (OSError, RuntimeError, ValueError) as exc:
                    entry["qc_error_type"] = type(exc).__name__
                    if entry["status"] == "CAPTURE_COMPLETE_QC_PENDING":
                        entry["status"] = "QC_ERROR_RETAINED"
            if entry["status"] not in ("CAPTURE_COMPLETE_REVIEW_PENDING", "PASSIVE_NO_NOTIFICATIONS_OBSERVED"):
                failed = True
            write_manifest(folder, manifest)
            print(f"{label}: {entry['status']}", flush=True)
        if protocol == "m03":
            from eeg_athenalyze.backend_comparison import write_comparison
            manifest["m03_pairs"] = []
            for pair in range(1, 4):
                ble = f"ble-{pair:02d}"
                bf = f"brainflow-{pair:02d}"
                statuses = {row["run"]: row["status"] for row in manifest["attempts"]}
                pair_entry = {"pair": pair, "ble_status": statuses.get(ble),
                              "brainflow_status": statuses.get(bf),
                              "status": "NOT_COMPARED_SCREEN_OR_CAPTURE_FAILED"}
                manifest["m03_pairs"].append(pair_entry)
                if statuses.get(ble) == statuses.get(bf) == "CAPTURE_COMPLETE_REVIEW_PENDING":
                    try:
                        write_comparison(folder / (ble + ".jsonl"), folder / (bf + ".eegz"),
                                         folder / f"pair-{pair:02d}-comparison.json")
                        pair_entry["status"] = "INDEPENDENT_DIAGNOSTICS_ONLY"
                    except (OSError, RuntimeError, ValueError) as exc:
                        pair_entry.update(status="COMPARISON_ERROR", error_type=type(exc).__name__)
                        failed = True
                write_manifest(folder, manifest)
        manifest["status"] = "INCOMPLETE" if failed else "CAPTURES_COMPLETE_REVIEW_PENDING"
        manifest["eo_ec_comparison_eligible"] = False
        manifest["m03_sample_alignment_verified"] = False
    except (KeyboardInterrupt, EOFError, OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        manifest["status"] = "ABORTED"
        manifest["error_type"] = type(exc).__name__
        for attempt in manifest["attempts"]:
            if attempt["status"] == "RUNNING":
                attempt["status"] = "INTERRUPTED"
            elif attempt["status"] == "CAPTURE_COMPLETE_QC_PENDING":
                attempt["status"] = "QC_INTERRUPTED_RETAINED"
        print(f"Session stopped: {exc}. Keep partial files; see local logs.", file=sys.stderr)
    finally:
        manifest.setdefault("eo_ec_comparison_eligible", False)
        manifest.setdefault("m03_sample_alignment_verified", False)
        manifest["ended_utc"] = utc()
        manifest["artifacts"] = {p.name: sha256(p) for p in sorted(folder.iterdir())
                                 if p.is_file() and p.name not in ("manifest.json", "manifest.tmp")}
        write_manifest(folder, manifest)
    print(f"{manifest['status']}: {folder}", flush=True)
    return 0 if manifest["status"] == "CAPTURES_COMPLETE_REVIEW_PENDING" else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--protocol", choices=("m03", "eoec"), default="eoec")
    parser.add_argument("--name", default="", help="Exact advertised Muse name (M03 only)")
    parser.add_argument("--serial-number", default="", help="Optional BrainFlow device selector; local only")
    parser.add_argument("--output-root", type=Path, default=Path.home() / "EEG-Neurolyze" / "measurements")
    parser.add_argument("--consent", action="store_true", help="Confirm that this is your own EEG and you agree to acquisition")
    args = parser.parse_args(argv)
    if not args.consent:
        parser.error("Use --consent only when you are the person being recorded.")
    if args.protocol == "m03" and not args.name.strip():
        parser.error("M03 requires --name with the exact advertised device name.")
    try:
        return run_session(args.protocol, args.name, args.serial_number, args.output_root)
    except (PackageNotFoundError, OSError, RuntimeError, ValueError, EOFError, KeyboardInterrupt, subprocess.SubprocessError) as exc:
        print(f"Cannot prepare session: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
