"""Minimal Open GoPro HTTP client for a camera on the USB network, plus where and how dumps are saved."""

import json
import os
import re
import struct
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

REPO = Path(__file__).resolve().parent
DATA_ROOT = REPO / "data"
LOCAL_REDACTIONS = (
    REPO / "redact.local.json"
)  # {"private text": "replacement"}, git-ignored

SETTLE_SECONDS = 1.0
KEEP_ALIVE_SECONDS = (
    3.0  # the camera auto-powers-down if a controlling client goes quiet
)

# Values that identify one camera or its owner; never written to disk.
IDENTIFYING_KEYS = {"serial_number", "ap_mac", "ap_mac_addr", "ap_ssid"}
IDENTIFYING_STATUSES = {"29", "30", "122"}  # wlan_ssid, ap_ssid, camera_name
REDACTED = "<redacted>"


def find_camera_ip() -> str:
    """$GOPRO_IP, or the camera end (.51) of the 172.2X.1YZ.0/24 network a USB-connected GoPro creates."""
    if ip := os.environ.get("GOPRO_IP"):
        return ip
    for cmd in (["ifconfig"], ["ip", "-4", "addr"]):
        try:
            out = subprocess.run(
                cmd, check=False, capture_output=True, text=True
            ).stdout
        except FileNotFoundError:
            continue
        if m := re.search(r"inet (172\.2\d\.1\d\d)\.\d+", out):
            return f"{m[1]}.51"
    sys.exit("No GoPro USB network found: plug in the camera, or set GOPRO_IP.")


def redact(obj):
    """Copy of a camera response with identifying values replaced."""
    if isinstance(obj, dict):
        out = {
            k: REDACTED if k in IDENTIFYING_KEYS else redact(v) for k, v in obj.items()
        }
        if isinstance(status := out.get("status"), dict):
            out["status"] = {
                k: REDACTED if k in IDENTIFYING_STATUSES else v
                for k, v in status.items()
            }
        return out
    if isinstance(obj, list):
        return [redact(v) for v in obj]
    return obj


def save_json(path: Path, obj: object) -> None:
    """Write obj redacted, with any local replacements (such as personal preset names) applied."""
    text = json.dumps(redact(obj), indent=1) + "\n"
    if LOCAL_REDACTIONS.exists():
        for private, public in json.loads(LOCAL_REDACTIONS.read_text()).items():
            text = text.replace(private, public)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def load_presets(path: Path) -> dict[int, dict[int, int]]:
    """Read a preset snapshot written by Camera.capture_presets() and save_json()."""
    saved = json.loads(path.read_text())
    return {int(p): {int(k): v for k, v in s.items()} for p, s in saved.items()}


def preset_title(preset: dict) -> str:
    """A preset's name as /gopro/camera/presets/get gives it: custom, else built-in."""
    return preset["customName"] or preset["titleId"].removeprefix("PRESET_TITLE_")


def data_dir(info: dict) -> Path:
    """data/<model>/<firmware>/ for a camera, from /gopro/camera/info."""
    model = re.sub(r"[^a-z0-9]+", "-", info["model_name"].lower()).strip("-")
    return DATA_ROOT / model / info["firmware_version"]


class Camera:
    def __init__(self, ip: str | None = None) -> None:
        self.base = f"http://{ip or find_camera_ip()}:8080"

    def get_raw(self, endpoint: str, /, **params: int | str) -> bytes:
        # The camera wants media paths like 100GOPRO/GX010650.MP4 with the slash unencoded.
        query = "?" + urllib.parse.urlencode(params, safe="/") if params else ""
        with urllib.request.urlopen(f"{self.base}{endpoint}{query}", timeout=10) as r:
            return r.read()

    def get(self, endpoint: str, /, **params: int | str) -> dict:
        return json.loads(self.get_raw(endpoint, **params))

    def info(self) -> dict:
        return self.get("/gopro/camera/info")

    def data_dir(self) -> Path:
        return data_dir(self.info())

    def state(self) -> dict:
        return self.get("/gopro/camera/state")

    def settings(self) -> dict[int, int]:
        return {int(k): v for k, v in self.state()["settings"].items()}

    def load_preset(self, preset_id: int) -> None:
        self.get("/gopro/camera/presets/load", id=preset_id)
        time.sleep(SETTLE_SECONDS)

    def set_setting(self, setting_id: int, option: int) -> bool:
        """Return True if the camera accepted the value."""
        try:
            self.get("/gopro/camera/setting", setting=setting_id, option=option)
        except urllib.error.HTTPError:
            return False
        time.sleep(SETTLE_SECONDS)
        return True

    def shutter(self, on: bool, attempts: int = 5) -> None:
        """Start or stop recording, retrying while the camera reports it isn't ready (HTTP 500)."""
        for attempt in range(attempts):
            try:
                self.get(f"/gopro/camera/shutter/{'start' if on else 'stop'}")
                return
            except urllib.error.HTTPError as e:
                if e.code != 500 or attempt == attempts - 1:
                    raise
                time.sleep(1)

    def wait_until_idle(self, timeout: float = 60.0) -> None:
        """Wait until the camera is neither busy (status 8) nor encoding (status 10)."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            status = self.state()["status"]
            if not status["8"] and not status["10"]:
                return
            time.sleep(0.5)
        raise TimeoutError("camera still busy")

    def media_files(self) -> set[str]:
        """Every file on the card, as folder/name."""
        media = self.get("/gopro/media/list")["media"]
        return {f"{d['d']}/{f['n']}" for d in media for f in d["fs"]}

    def last_captured(self) -> str:
        m = self.get("/gopro/media/last_captured")
        return f"{m['folder']}/{m['file']}"

    def delete_file(self, media_path: str) -> None:
        self.get("/gopro/media/delete/file", path=media_path)

    def read_range(self, media_path: str, start: int, length: int) -> tuple[bytes, int]:
        """Bytes [start, start+length) of a file on the card, and the file's total size."""
        req = urllib.request.Request(
            f"{self.base}/videos/DCIM/{media_path}",
            headers={"Range": f"bytes={start}-{start + length - 1}"},
        )
        with urllib.request.urlopen(req, timeout=30) as r:
            total = int(r.headers["Content-Range"].rsplit("/", 1)[1])
            return r.read(), total

    def read_moov(self, media_path: str) -> bytes:
        """The payload of an MP4's top-level moov box, read without downloading the video."""
        p, total = 0, None
        while total is None or p < total:
            head, total = self.read_range(media_path, p, 16)
            size, kind = struct.unpack(">I4s", head[:8])
            header = 8
            if size == 1:
                size, header = struct.unpack(">Q", head[8:16])[0], 16
            if kind == b"moov":
                return self.read_range(media_path, p + header, size - header)[0]
            p += size
        raise ValueError(f"no moov box in {media_path}")

    def preset_titles(self) -> dict[int, str]:
        presets = self.get("/gopro/camera/presets/get")
        return {
            p["id"]: preset_title(p)
            for g in presets["presetGroupArray"]
            for p in g.get("presetArray", [])
        }

    def preset_ids(self) -> list[int]:
        return list(self.preset_titles())

    def capture_presets(self) -> dict[int, dict[int, int]]:
        """Every preset's full settings. Switches presets, so call within usb_control()."""
        full = {}
        for pid in self.preset_ids():
            self.load_preset(pid)
            if (active := self.state()["status"]["97"]) != pid:
                raise RuntimeError(f"Preset {pid} did not load (active is {active})")
            full[pid] = self.settings()
        return full

    def apply(self, target: dict[int, int], passes: int = 3) -> list[int]:
        """Set every setting that differs from target; return the ids that still differ.

        Several passes, because some settings only accept a value once another has changed.
        """

        def drifted() -> dict[int, int]:
            now = self.settings()
            return {k: v for k, v in target.items() if now.get(k) != v}

        for _ in range(passes):
            if not (todo := drifted()):
                return []
            for k, v in todo.items():
                self.set_setting(k, v)
        return list(drifted())

    @contextmanager
    def usb_control(self) -> Generator["Camera"]:
        """Enable wired control, keeping the camera awake; restore the active preset and control flag afterwards."""
        status = self.state()["status"]
        was_enabled, preset = status["116"], status["97"]
        self.get("/gopro/camera/control/wired_usb", p=1)
        done = threading.Event()

        def keep_alive() -> None:
            while not done.wait(KEEP_ALIVE_SECONDS):
                try:
                    self.get_raw("/gopro/camera/keep_alive")
                except OSError:
                    pass

        threading.Thread(target=keep_alive, daemon=True).start()
        try:
            yield self
        finally:
            done.set()
            self.load_preset(preset)
            if not was_enabled:
                self.get("/gopro/camera/control/wired_usb", p=0)
