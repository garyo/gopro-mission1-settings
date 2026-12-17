#!/usr/bin/env python3
"""Save every preset's full settings, then restore the active preset.

Usage: capture_presets.py [OUT.json]   (default: data/<model>/<firmware>/presets_full.json)
restore_presets.py can put the presets back from the file.
"""

import sys
from pathlib import Path

from gopro import Camera, save_json


def main() -> None:
    cam = Camera()
    out = (
        Path(sys.argv[1]) if len(sys.argv) > 1 else cam.data_dir() / "presets_full.json"
    )
    with cam.usb_control():
        save_json(out, cam.capture_presets())
    print(f"Wrote {out}")


if __name__ == "__main__":
    main()
