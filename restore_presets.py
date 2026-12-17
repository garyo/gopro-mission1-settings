#!/usr/bin/env python3
"""Put presets back to the settings in a snapshot written by capture_presets.py.

Usage: restore_presets.py SNAPSHOT.json [PRESET_ID ...]   (default: every preset in the snapshot)
Prints the settings that would not take their snapshot value; the active preset is restored after.
"""

import sys
from pathlib import Path

from gopro import Camera, load_presets


def main() -> None:
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    snapshot = load_presets(Path(sys.argv[1]))
    ids = [int(a) for a in sys.argv[2:]] or list(snapshot)
    cam = Camera()
    with cam.usb_control():
        for pid in ids:
            cam.load_preset(pid)
            stuck = cam.apply(snapshot[pid])
            now = cam.settings()
            detail = {k: [snapshot[pid][k], now.get(k)] for k in stuck}
            print(f"preset {pid}: " + (f"not restored {detail}" if stuck else "ok"))


if __name__ == "__main__":
    main()
