#!/usr/bin/env python3
"""Probe settings the Open GoPro spec doesn't name: set each option, record side effects, restore.

Changes settings on a scratch preset (the built-in VIDEO preset) and writes probe.json to the
camera's data directory:
  {setting_id: {option: {"accepted": bool, "settings": {id: [before, after]}, "status": {...}}}}
Settings already in probe.json are skipped, so a run that was cut off can be resumed.

Some settings change other presets too. So every preset is first saved to
presets_before_probe.json, and after the run every preset is compared against it; if any
changed, the command to put them back is printed.
"""

import json

from gopro import Camera, save_json

SCRATCH_PRESET = 0
MAX_OPTIONS = 8
PRESET_MODE = 239  # locked for built-in presets
WIRELESS_BAND = 178
SHORTCUT_SLOTS = {129, 130, 131, 132}  # identified from their option strings
SUSPECTED_SHUTDOWN = 256  # camera shut down while probing it (maybe auto power-off)
LOCK_FLAGS = set(range(260, 272))  # setting these reset image settings in every preset
SKIP = {PRESET_MODE, WIRELESS_BAND, SUSPECTED_SHUTDOWN} | SHORTCUT_SLOTS | LOCK_FLAGS
# Statuses that change on their own: remaining space and time, battery, temperature, SD size.
NOISY_STATUSES = {"34", "35", "54", "70", "117"}


def diff(before: dict, after: dict, ignore: set) -> dict:
    return {
        k: [before.get(k), v]
        for k, v in after.items()
        if before.get(k) != v and k not in ignore
    }


def sample(options: list[int], current: int | None) -> list[int]:
    others = [o for o in options if o != current]
    if len(others) <= MAX_OPTIONS:
        return others
    step = len(others) / MAX_OPTIONS
    return [others[int(i * step)] for i in range(MAX_OPTIONS)]


def probe_setting(
    cam: Camera, sid: int, options: list[int], noisy: set[str]
) -> dict[str, dict]:
    base = cam.state()
    base_settings = {int(k): v for k, v in base["settings"].items()}
    results = {}
    for opt in sample(options, base_settings.get(sid)):
        ok = cam.set_setting(sid, opt)
        after = cam.state()
        after_settings = {int(k): v for k, v in after["settings"].items()}
        results[str(opt)] = {
            "accepted": ok and after_settings.get(sid) == opt,
            "settings": diff(base_settings, after_settings, {sid}),
            "status": diff(base["status"], after["status"], noisy),
        }
    if stuck := cam.apply(base_settings):
        print(f"#{sid}: could not restore {stuck}")
    return results


def main() -> None:
    cam = Camera()
    data = cam.data_dir()
    out, snapshot_file = data / "probe.json", data / "presets_before_probe.json"
    gp = cam.get("/gp/gpControl")
    decoded = json.loads((data / "decoded.json").read_text())
    named = {s["id"] for s in decoded["settings"] if s["name_source"] == "spec"}
    options = {s["id"]: [o["id"] for o in s["options"]] for s in gp["settings"]}
    results: dict[str, dict] = json.loads(out.read_text()) if out.exists() else {}
    targets = [
        sid
        for sid, opts in options.items()
        if sid not in named | SKIP and len(opts) > 1 and str(sid) not in results
    ]

    with cam.usb_control():
        snapshot = cam.capture_presets()
        save_json(snapshot_file, snapshot)
        cam.load_preset(SCRATCH_PRESET)
        s1, s2 = cam.state()["status"], cam.state()["status"]
        noisy = {k for k in s1 if s1[k] != s2.get(k)} | NOISY_STATUSES
        for sid in targets:
            results[str(sid)] = r = probe_setting(cam, sid, options[sid], noisy)
            print(f"#{sid}: {sum(x['accepted'] for x in r.values())}/{len(r)} accepted")
            save_json(out, results)
        after = cam.capture_presets()

    changed = {
        pid: {
            k: [v, after[pid].get(k)]
            for k, v in before.items()
            if after[pid].get(k) != v
        }
        for pid, before in snapshot.items()
    }
    if changed := {pid: d for pid, d in changed.items() if d}:
        print("WARNING, presets changed:", changed)
        print(f"To put them back: ./restore_presets.py {snapshot_file}")
    else:
        print("All presets match their starting values.")
    print(f"Wrote {out}")


if __name__ == "__main__":
    main()
