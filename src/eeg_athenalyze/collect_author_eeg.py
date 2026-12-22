"""Local acquisition of the author's EEG with Muse S Athena (no simulation)."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
from importlib.metadata import PackageNotFoundError, version
import json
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
                "python": platform.python_version(), "system": platform.system(),
                "system_release": platform.release(), "dependencies": installed,
                "preset": "p21", "low_latency": False,
                "hardware_validated": False, "status": "RUNNING",
                "firmware": input("Firmware (optional; do not enter a serial number): ").strip(),
                "bluetooth_adapter_driver": input("Bluetooth adapter/driver version (optional): ").strip(),
                "attempts": []}
    write_manifest(folder, manifest)
    print(f"Local output: {folder}", flush=True)
    failed = False
    try:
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
            input(f"{label}: {condition}, {duration}s. Adopt the requested condition now. Confirm one headset only; press Enter to begin. ")
            entry = {"run": label, "condition_instruction": condition,
                     "duration_requested_seconds": duration, "started_utc": utc(),
                     "status": "RUNNING", "file": output.name}
            manifest["attempts"].append(entry)
            write_manifest(folder, manifest)
            code = command(acquisition_args(label, duration, output, name, serial),
                           folder / (label + ".log"), duration + 120)
            entry.update(exit_code=code, ended_utc=utc())
            entry["status"] = "CAPTURE_COMPLETE_QC_PENDING" if code == 0 and output.is_file() else "FAILED"
            if entry["status"] == "CAPTURE_COMPLETE_QC_PENDING":
                entry["sha256"] = sha256(output)
                if is_ble:
                    report = summarize_notification_journal(output)
                    (folder / (label + "-qc.json")).write_text(json.dumps(report, indent=2, allow_nan=False), encoding="utf-8")
                    if label != "ble-passive" and not report["eeg_tag_count"]:
                        entry["status"] = "FAILED_NO_EEG_TAG"
                else:
                    from eeg_athenalyze.hardware_validation import assess_archive
                    assess_archive(output, folder / (label + "-qc.json"))
                if entry["status"] == "CAPTURE_COMPLETE_QC_PENDING":
                    entry["status"] = "COMPLETE"
            if entry["status"] != "COMPLETE" and label != "ble-passive":
                failed = True
            write_manifest(folder, manifest)
            print(f"{label}: {entry['status']}", flush=True)
        if protocol == "m03":
            from eeg_athenalyze.backend_comparison import write_comparison
            for pair in range(1, 4):
                ble = f"ble-{pair:02d}"
                bf = f"brainflow-{pair:02d}"
                statuses = {row["run"]: row["status"] for row in manifest["attempts"]}
                if statuses.get(ble) == statuses.get(bf) == "COMPLETE":
                    write_comparison(folder / (ble + ".jsonl"), folder / (bf + ".eegz"),
                                     folder / f"pair-{pair:02d}-comparison.json")
        manifest["status"] = "INCOMPLETE" if failed else "CAPTURES_COMPLETE_REVIEW_PENDING"
    except (KeyboardInterrupt, EOFError, OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        manifest["status"] = "ABORTED"
        manifest["error_type"] = type(exc).__name__
        for attempt in manifest["attempts"]:
            if attempt["status"] == "RUNNING":
                attempt["status"] = "INTERRUPTED"
        print(f"Session stopped: {exc}. Keep partial files; see local logs.", file=sys.stderr)
    finally:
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
