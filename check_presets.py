#!/usr/bin/env python3
"""Check that the camera's presets still match a snapshot written by capture_presets.py.

Usage: check_presets.py SNAPSHOT.json [PRESET_ID ...]   (default: every preset in the snapshot)
Lists every setting that differs from the snapshot, by name, and any preset added or removed
since. Changes no settings; it switches presets to read them and switches back. Exits with
status 1 if anything differs. restore_presets.py puts presets back to the snapshot.
"""

import sys
from pathlib import Path

from decode import Decoder, inferred_names, setting_label, value_label
from gopro import Camera, load_presets

IGNORED = {111}  # lapse speed?: the camera sets it itself when presets switch


def main() -> None:
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    snapshot = load_presets(Path(sys.argv[1]))
    ids = [int(a) for a in sys.argv[2:]] or list(snapshot)
    cam = Camera()
    decoder = Decoder(cam.get("/gp/gpControl"), inferred_names(cam.data_dir()))
    titles = cam.preset_titles()
    with cam.usb_control():
        current = cam.capture_presets()

    def describe(sid: int, value: int | None) -> str:
        return (
            "unset"
            if value is None
            else value_label(decoder.setting(sid, value, False))
        )

    differs = False
    for pid in ids:
        name = f"{titles.get(pid, 'preset')} ({pid})"
        if pid not in current:
            print(f"{name}: no longer on the camera")
            differs = True
            continue
        changes = [
            f"  {setting_label(decoder.setting(sid, value, False))}: "
            f"{describe(sid, value)} -> {describe(sid, current[pid].get(sid))}"
            for sid, value in sorted(snapshot[pid].items())
            if sid not in IGNORED and current[pid].get(sid) != value
        ]
        print(f"{name}: " + ("changed" if changes else "matches"))
        for line in changes:
            print(line)
        differs |= bool(changes)
    for pid in current.keys() - snapshot.keys():
        print(f"{titles[pid]} ({pid}): new since the snapshot")
        differs = True
    sys.exit(1 if differs else 0)


if __name__ == "__main__":
    main()
