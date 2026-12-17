#!/usr/bin/env python3
"""Find which clip-metadata key each setting controls: set it, record a short clip, compare.

Usage: clip_probe.py PRESET_ID

Uses PRESET_ID as the scratch preset: a custom video preset whose lock flags (#260-#271) are all
0, so every image setting can be changed. For each setting in TARGETS and each of its options,
records a short clip, reads the settings GoPro writes into the clip's header (see gpmf.py),
deletes the clip, and records what differs from a baseline clip. Results go to clip_probe.json
in the camera's data directory; settings already there are skipped, so a cut-off run resumes.

Every preset is saved to presets_before_clip_probe.json first and restored from it at the end;
a resumed run reuses that file (delete it to start from the camera's current presets).
Only clips this run recorded are deleted.
"""

import json
import sys
import time

import gpmf
from gopro import Camera, save_json
from probe import diff, sample

RECORD_SECONDS = 1.5
# Image, Capture and Audio menu settings.
TARGETS = [13, 115, 116, 117, 118, 198, 199, 218, 258, 259, 182, 183, 135, 145]
# Not #105: at 2 it delays the start of recording, so a quick stop is ignored (capture delay?).
TARGETS += [147, 200, 257, 6, 203, 214, 139, 256]
STOP_RETRIES = 6
STOP_WAIT_SECONDS = 10.0


class ClipRecorder:
    def __init__(self, cam: Camera) -> None:
        self.cam = cam
        self.preexisting = cam.media_files()

    def record(self) -> dict[str, object]:
        """Record a short clip, return its settings keys, and delete it."""
        self.cam.wait_until_idle()
        self.cam.shutter(True)
        try:
            time.sleep(RECORD_SECONDS)
        finally:
            self.stop()
        clip = self.cam.last_captured()
        if clip in self.preexisting:
            raise RuntimeError(
                f"{clip} was on the card before this run; not touching it"
            )
        keys = gpmf.settings(self.cam.read_moov(clip))
        self.cam.delete_file(clip)
        return keys

    def stop(self) -> None:
        """Stop recording, repeating the stop if a setting (such as a start delay) ignored it."""
        for _ in range(STOP_RETRIES):
            self.cam.shutter(False)
            try:
                self.cam.wait_until_idle(timeout=STOP_WAIT_SECONDS)
                return
            except TimeoutError:
                continue
        raise TimeoutError("camera won't stop recording")


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    scratch = int(sys.argv[1])
    cam = Camera()
    data = cam.data_dir()
    out = data / "clip_probe.json"
    results: dict[str, dict] = json.loads(out.read_text()) if out.exists() else {}
    options = {
        s["id"]: [o["id"] for o in s["options"]]
        for s in cam.get("/gp/gpControl")["settings"]
    }

    with cam.usb_control():
        snapshot_file = data / "presets_before_clip_probe.json"
        if snapshot_file.exists():
            saved = json.loads(snapshot_file.read_text())
            snapshot = {
                int(p): {int(k): v for k, v in s.items()} for p, s in saved.items()
            }
        else:
            snapshot = cam.capture_presets()
            save_json(snapshot_file, snapshot)
        if any(snapshot[scratch].get(flag) for flag in range(260, 272)):
            sys.exit(f"Preset {scratch} has lock flags set; pick a preset without them")
        cam.load_preset(scratch)
        recorder = ClipRecorder(cam)
        baseline, again = recorder.record(), recorder.record()
        noisy = {k for k in baseline if baseline[k] != again.get(k)}
        results["baseline"] = {"keys": baseline, "noisy": sorted(noisy)}
        save_json(out, results)

        for sid in TARGETS:
            if str(sid) in results or sid not in options:
                continue
            base = cam.settings()
            r = results[str(sid)] = {}
            for opt in sample(options[sid], base.get(sid)):
                if not cam.set_setting(sid, opt):
                    r[str(opt)] = {"accepted": False}
                    continue
                after = cam.settings()
                keys = recorder.record()
                r[str(opt)] = {
                    "accepted": after.get(sid) == opt,
                    "settings": diff(base, after, {sid}),
                    "keys": diff(baseline, keys, noisy),
                }
            cam.apply(base)
            changed = sorted({k for o in r.values() for k in o.get("keys", {})})
            print(
                f"#{sid}: {sum(o['accepted'] for o in r.values())}/{len(r)} accepted; keys {changed}"
            )
            save_json(out, results)

        print("Restoring presets...")
        for pid, settings in snapshot.items():
            cam.load_preset(pid)
            if stuck := cam.apply(settings):
                now = cam.settings()
                print(
                    f"preset {pid} not restored: { {k: [settings[k], now.get(k)] for k in stuck} }"
                )
    print(f"Wrote {out}")


if __name__ == "__main__":
    main()
