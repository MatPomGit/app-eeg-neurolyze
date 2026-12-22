# Muse S Athena hardware qualification runbook (M03)

Status: preparation only. No physical device measurements have been performed under this change. Related issues: #40, #44, #47, #48, #49, #53.

## Controls and prerequisites

- Update local Windows 11 checkout and virtual environment. Install free optional Bleak locally. Record Bluetooth adapter and driver version, firmware, Python/BrainFlow/Bleak versions, preset and low-latency flag in a local worksheet.
- Keep every real EEG and raw BLE notification JSONL under ignored data/local/. Never upload personal signals, MAC/device address or credentials.
- Run exactly ONE BLE owner at a time: terminate BrainFlow, BlueMuse, OpenMuse, Muse apps and previous Bleak connections before each new run.
- Never auto-install certificates, change firmware, or claim physical or BIDS validation without device evidence.

## Sequential 60-second validation

1. Inspect GATT, recording exact presence of FE8D, control characteristic, and notify property for 0013 and 0014. A non-notifiable 0014 characteristic alone is not proof of a defect.
2. Run a short passive subscription, without device write commands. Treat zero callbacks as no callbacks, not absence of sensor data.
3. Exit/disconnect passive session. Run opt-in raw BLE capture with preset p21 and default latency; preserve partial data on errors.
4. Exit/disconnect Bleak completely. Run a *separate* 60-second BrainFlow recording with matching preset and latency, retaining partial journal if it fails.
5. Repeat serially for other allowlisted presets p1035 and p1041 only after verifying that the firmware supports the commands. Record repetitions and session environment. Do not subtract counts from different runs to infer dropped packets.

## Commands (Windows PowerShell)

```powershell
.\.venv\Scripts\python.exe tools\diagnose_muse_gatt.py --name MuseS-C87B
.\.venv\Scripts\python.exe -m eeg_athenalyze.ble_raw_collector --name MuseS-C87B --duration 15 --output data\local\ble-passive-run01.jsonl
.\.venv\Scripts\python.exe -m eeg_athenalyze.ble_raw_collector --name MuseS-C87B --duration 60 --start-stream --preset p21 --output data\local\ble-p21-run01.jsonl
.\.venv\Scripts\python.exe -m eeg_athenalyze record --device muse-athena --duration 60 --preset p21 --no-low-latency --output data\local\brainflow-p21-run01.eegz
```

## Local analysis after completed runs

```powershell
.\.venv\Scripts\python.exe -m eeg_athenalyze.ble_notification_qc --input data\local\ble-p21-run01.jsonl --report data\local\ble-p21-run01-qc.json
.\.venv\Scripts\python.exe -m eeg_athenalyze.athena_receive_event_qc --input data\local\ble-p21-run01.jsonl --report data\local\ble-p21-run01-events.json --gap-threshold 0.2
.\.venv\Scripts\python.exe -m eeg_athenalyze.backend_comparison --ble data\local\ble-p21-run01.jsonl --eegz data\local\brainflow-p21-run01.eegz --report data\local\p21-independent-comparison.json
```

The final comparison is possible only when BrainFlow produced a complete EEGZ archive; a partial acquisition must NOT be passed off as complete. The 0.2-second threshold is diagnostic, not physical proof.

## Attribution and classification

| Observation | What can be concluded | What remains unknown |
|---|---|---|
| Discovery unsuccessful | Discovery stage did not locate target | Firmware defect or radio loss |
| FE8D/control present but no notify on 0014 | Characteristic does not advertise notify | 0013 EEG failure |
| GATT write fails | Observed initiation stage failed | Root cause without OS trace |
| Zero BLE callbacks | Host callback received none | Whether headband sent data |
| Invalid frames | Raw capture does not match decoder's expected framing | RF packet loss |
| Raw EEG tags present; later BrainFlow buffer empty in separate run | Independent backend runs had different outcomes | Same-packet decoding loss |
| Host gap and counter jump | Both software observations occurred | Physical loss count |
| BrainFlow duplicate timestamps | Source software timestamp issue possible | Headset clock defect |
| Partial journal on disconnect | Session did not complete | Clinical signal quality |

## Issue update evidence (metadata only)

Provide run number, date, system/driver and software versions, firmware if shareable, preset, latency, duration requested/actual, GATT notify capabilities, BLE callback/frame/TAG and EEG sample counts, timestamp duplicate counts, events and error phase. Never upload source bytes, actual EEG or personal identifiers. Human device access and approval are needed to perform the experiment. Physical signal timing, electrode mapping and 50 Hz origin stay blocked until validated.

### Author-only EO/EC collection (Windows 11)

Close all other Muse applications. Wear the headset and keep only one Muse powered on.
From the repository root, install the current branch in the isolated environment and run:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[muse]"
.\.venv\Scripts\python.exe -m eeg_athenalyze.collect_author_eeg --consent
```
Use the consent option only for your own EEG. The program guides 30 s stabilization, 120 s eyes open, 30 s rest and 120 s eyes closed. EO and EC are **separate physical connections and archives**, not one uninterrupted recording. Keep the requested condition until each run finishes. Local output is under `$HOME/EEG-Neurolyze/measurements` and includes EEGZ, quality reports, logs and a SHA-256 manifest. Existing files from failed attempts and partial journals are retained; buffered data not written to disk cannot be recovered. Fixed EO-before-EC ordering confounds condition with order. The program never substitutes simulated data, uploads data, or claims hardware validation.

Optional M03 diagnostics: install Bleak in the same environment, then run:
```powershell
.\.venv\Scripts\python.exe -m pip install bleak
.\.venv\Scripts\python.exe -m eeg_athenalyze.collect_author_eeg --protocol m03 --name "MuseS-C87B" --consent
```
Replace the example name with the advertised headset name. GATT inspection and a passive capture precede three serial BLE/BrainFlow pairs of 60 s each (p21, default latency). The manifest records failures and completed attempts. Review technical quality before interpreting any results. The measured-data BIDS exporter remains unavailable.


## Software QC and exclusion gate for PR #99 (2026-12-22)

The acquisition command stores *all* available partial archives, BLE journals, logs and quality reports locally, even when the process exits nonzero. An exit code of zero means captures passed preliminary **software** screening and still need manual physical inspection. It does **not** make either EO or EC eligible for a scientific EO/EC contrast, clinical inference, BIDS export or hardware qualification. `CAPTURE_COMPLETE_REVIEW_PENDING` and `CAPTURES_COMPLETE_REVIEW_PENDING` are deliberately not labeled `QC_PASS`. A `QC_REJECTED_RETAINED`, `QC_ERROR_RETAINED` or `FAILED` block makes the session `INCOMPLETE`; no partial recordings are silently substituted, padded or deleted.

The current *exploratory*, versioned-in-code screening policy is included in each local manifest, and each assessable block generates a `*-screen.json` report. The following limits are **conservative operational thresholds, not empirically calibrated Muse S Athena acceptance limits**:

- BrainFlow EO/EC: measured Athena recording, exactly four channels, at least two samples, strictly increasing finite source timestamps, at least 99% of the requested 120-second timestamp span, at least 99% of the nominal samples for the requested interval, at most 2% source intervals longer than 1.5 times the nominal sample interval, no source interval longer than 0.1 s, nonconstant values in every channel, and no channel with more than 5% of samples whose absolute amplitude exceeds 700 µV. The timestamp-gap metric is a *software observation*, not a BLE packet-loss estimate.
- Raw BLE M03: valid JSONL schema, at least two callbacks, at most 1% unparseable notifications; for active streaming, at least one EEG tag, host callback span of at least 99% of the requested 60 seconds and maximum observed host callback gap of 0.2 s. Active EEG-bearing callbacks must independently cover 99% of the requested span with maximum gap 0.2 s. The passive 15 s inspection does not demand EEG tags; an explicitly reported connected-but-no-notifications outcome is diagnostic, not an active capture failure.
- Missing or invalid metrics reject screening. Thresholds must not be tuned post hoc to obtain a desired EO/EC result; changes require a new version, rationale and sensitivity analysis. These checks do not establish electrode contact, physiological plausibility, motion artifacts, physical packet loss or timestamp fidelity.

**Before each block:** inspect fit and electrode contact using independently available indicators, if present, and record any adjustments or loss of contact in the private session record. The CLI stores a separate structured operator assessment of electrode contact (adequate, poor, unknown) and placement changes (yes, no, unknown) for each EO/EC block. Poor or unknown contact rejects the preliminary screen, but the recording is retained. The CLI **does not instrumentally measure contact impedance or automatically detect reconnection transients**. Two physical BrainFlow connections can change electrode contact, DC offset, reference and warm-up behavior. Reject the pair from scientific comparison if contact stability is undocumented or reconnection artifacts remain unresolved. Record the connection/reconnection intervals and exclude transient segments only by a prospectively specified rule, never by selectively trimming a condition to manufacture a clean 120 s period. The current CLI does not implement such trimming and conservatively leaves `eo_ec_comparison_eligible=false`.

### M03 pairing, timing and clock validity

Each M03 pair contains a 60-second BLE capture followed by a **different, sequential** 60-second BrainFlow capture. The two backends are mutually exclusive BLE owners and therefore observe different samples. The BLE callback monotonic clock is a *host receipt* clock; BrainFlow timestamps have their own semantics. Neither clock provides a verified common hardware epoch. Consequently cross-backend sample correspondence, drift, BLE-to-BrainFlow latency, packet-loss fraction and pointwise equality are **not identifiable from these serial trials**. `backend_comparison.py` deliberately reports `comparison_mode=independent_sequential_sessions_not_aligned`, `direct_sample_equality_tested=false`, `packet_loss_estimate=null`, `physical_timing_verified=false`. Do not calculate differences of their sample counts or use their relative start times as an estimate of dropped packets or inter-backend delay.

The manifest records the disposition of each of the three pairs; a pair is compared only if both captures passed preliminary screening. Review each available paired report independently: GATT capabilities, notification count, decoder failures, host receive span and maximum callback gap, nominal EEG positions, BrainFlow sample count, source timestamp span, duplicates and backwards timestamps. Each report records the population standard deviation of observed consecutive intervals, in seconds, separately for host BLE notifications and BrainFlow source timestamps (including duplicates). The statistics quantify observed interval variability, not equivalent sample clocks or physical jitter. Cross-backend drift, latency and sample alignment error are explicitly null. These are exploratory per-backend diagnostics only. Genuine time-alignment validation would require a separately designed simultaneous acquisition with independent ground-truth clock or observable common event, a documented clock mapping and reference latency measurement. That experiment is outside PR #99 and cannot be inferred from its data.

### Provenance and evidence status

The local `manifest.json` records the repository commit SHA, the SHA-256 digest of the executed collection script, interpreter and dependency versions, the active QC policy, acquisition parameters and per-artifact SHA-256 digests. The manifest stays outside Git. It does not publish headset identifiers or raw EEG/BLE. Metadata such as firmware or driver versions must be checked before sharing to ensure they cannot identify a device.

GitHub Actions `Core tests` run **#151**, ID `51076391973`, passed on Windows and Ubuntu for the original PR commit `ce7a9fca11ade8d9b63da7f135f471a851032b15`. This is a software check, not a physical validation. Check CI again for every later HEAD. Real Muse S Athena validation, Windows BLE driver behavior, physical timing, contact stability and real packet loss remain **NOT_RUN / BLOCKED (hardware required)**.
