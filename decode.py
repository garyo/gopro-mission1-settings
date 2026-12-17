#!/usr/bin/env python3
"""Dump a GoPro's settings, statuses and presets over Open GoPro (USB/HTTP) and decode them.

Setting and value names come from, in order of trust:
  spec      the Open GoPro SDK enums (third_party/opengopro/settings.py)
  camera    the camera's own schema (/gp/gpControl): a setting or option whose string id matches
            one the spec names, or a value that is a camera mode id
  inferred  data/<model>/inferred_names.json: names deduced from preset comparisons and probe.py
Anything else is shown by numeric id. Status names all come from the camera.

Usage: decode.py             dump the connected camera into data/<model>/<firmware>/ and decode it
       decode.py DATA_DIR    decode a dump already saved there
Writes decoded.json, decoded.txt and settings.md into the data directory.
"""

import ast
import json
import sys
from pathlib import Path

from gopro import REPO, Camera, save_json

ENUMS_FILE = REPO / "third_party" / "opengopro" / "settings.py"
ENDPOINTS = {
    "state": "/gopro/camera/state",
    "presets": "/gopro/camera/presets/get",
    "info": "/gopro/camera/info",
    "gpControl": "/gp/gpControl",
}
MODE_SETTING = 239  # its values are the ids in gpControl's "modes" list


def dump(cam: Camera) -> Path:
    """Save the camera's responses to its data directory and return that directory."""
    data_dir = cam.data_dir()
    for name, path in ENDPOINTS.items():
        save_json(data_dir / f"{name}.json", cam.get(path))
    return data_dir


def load(data_dir: Path) -> dict[str, dict]:
    return {
        name: json.loads((data_dir / f"{name}.json").read_text()) for name in ENDPOINTS
    }


def inferred_names(data_dir: Path) -> dict[str, dict]:
    """Names inferred for this model: data/<model>/inferred_names.json."""
    file = data_dir.parent / "inferred_names.json"
    return json.loads(file.read_text()) if file.exists() else {}


def norm(s: str) -> str:
    return s.replace("_", "").lower().removeprefix("num")


def load_sdk_enums() -> tuple[dict[int, str], dict[int, dict[int, str]]]:
    """Parse the SDK enum module without importing it: setting id -> name, setting id -> {value: name}."""
    tree = ast.parse(ENUMS_FILE.read_text())
    classes: dict[str, dict[str, int]] = {
        c.name: {
            n.targets[0].id: n.value.value
            for n in c.body
            if isinstance(n, ast.Assign)
            and isinstance(n.targets[0], ast.Name)
            and isinstance(n.value, ast.Constant)
            and isinstance(n.value.value, int)
        }
        for c in tree.body
        if isinstance(c, ast.ClassDef)
    }
    setting_ids = classes.pop("SettingId")
    by_norm = {norm(cls): members for cls, members in classes.items()}
    names = {sid: name.lower() for name, sid in setting_ids.items()}
    values = {
        sid: {v: k for k, v in by_norm[norm(name)].items()}
        for name, sid in setting_ids.items()
        if norm(name) in by_norm
    }
    return names, values


class Names:
    """Setting and value names for one camera, each tagged with its source."""

    def __init__(self, gp: dict, inferred: dict[str, dict]) -> None:
        spec_names, spec_values = load_sdk_enums()
        str_ids = {s["id"]: s["str_id"] for s in gp["settings"]}
        opt_str_ids = {
            s["id"]: {o["id"]: o["str_id"] for o in s["options"]}
            for s in gp["settings"]
        }

        # A string id the spec names unambiguously names anything else that uses it.
        candidates: dict[int, set[str]] = {}
        for sid, name in spec_names.items():
            if sid in str_ids:
                candidates.setdefault(str_ids[sid], set()).add(name)
            for opt, value_name in spec_values.get(sid, {}).items():
                if opt in opt_str_ids.get(sid, {}):
                    candidates.setdefault(opt_str_ids[sid][opt], set()).add(value_name)
        strings = {k: v.pop() for k, v in candidates.items() if len(v) == 1}

        self.settings: dict[int, tuple[str, str]] = {}
        self.values: dict[int, dict[int, tuple[str, str]]] = {}
        for sid, opts in opt_str_ids.items():
            if sid in spec_names:
                self.settings[sid] = (spec_names[sid], "spec")
            elif str_ids[sid] in strings:
                self.settings[sid] = (strings[str_ids[sid]], "camera")
            spec = spec_values.get(sid, {})
            self.values[sid] = {
                opt: (spec[opt], "spec") if opt in spec else (strings[s], "camera")
                for opt, s in opts.items()
                if opt in spec or s in strings
            }
        modes = {m["id"]: m["display_name"] for m in gp["modes"]}
        self.values[MODE_SETTING] = {v: (n, "camera") for v, n in modes.items()}

        for key, entry in inferred.items():
            sid = int(key)
            self.settings.setdefault(sid, (entry["name"], "inferred"))
            for opt, value_name in entry.get("values", {}).items():
                self.values.setdefault(sid, {}).setdefault(
                    int(opt), (value_name, "inferred")
                )

    def setting(self, sid: int) -> tuple[str | None, str | None]:
        return self.settings.get(sid, (None, None))

    def value(self, sid: int, value: int) -> tuple[str | None, str | None]:
        return self.values.get(sid, {}).get(value, (None, None))


class Decoder:
    def __init__(self, gp: dict, inferred: dict[str, dict]) -> None:
        self.names = Names(gp, inferred)
        self.options = {
            s["id"]: [o["id"] for o in s["options"]] for s in gp["settings"]
        }
        self.groups: dict[int, list[str]] = {}
        for hint in gp["display_hints"]:
            for s in hint.get("settings", []):
                self.groups.setdefault(s["setting_id"], []).append(hint["display_name"])
        self.status_names = {
            f["id"]: f["name"] for g in gp["status"]["groups"] for f in g["fields"]
        }

    def setting(self, sid: int, value: int, with_options: bool = True) -> dict:
        name, source = self.names.setting(sid)
        value_name, value_source = self.names.value(sid, value)
        d = {
            "id": sid,
            "name": name,
            "name_source": source,
            "value": value,
            "value_name": value_name,
            "value_source": value_source,
        }
        if with_options:
            d["menu_groups"] = sorted(set(self.groups.get(sid, [])))
            d["options"] = [
                {"value": o, "name": self.names.value(sid, o)[0]}
                for o in self.options.get(sid, [])
            ]
        return d


def decode(data_dir: Path) -> dict:
    data = load(data_dir)
    dec = Decoder(data["gpControl"], inferred_names(data_dir))
    full_file = data_dir / "presets_full.json"  # written by capture_presets.py
    full = json.loads(full_file.read_text()) if full_file.exists() else {}
    state = data["state"]
    settings = [dec.setting(int(k), v) for k, v in state["settings"].items()]
    statuses = [
        {"id": int(k), "name": dec.status_names.get(int(k)), "value": v}
        for k, v in state["status"].items()
    ]
    presets = []
    for group in data["presets"]["presetGroupArray"]:
        for p in group.get("presetArray", []):
            values = full.get(str(p["id"])) or {
                s["id"]: s["value"] for s in p["settingArray"]
            }
            presets.append(
                {
                    "group": group["id"].removeprefix("PRESET_GROUP_ID_"),
                    "id": p["id"],
                    "title": p["customName"]
                    or p["titleId"].removeprefix("PRESET_TITLE_"),
                    "mode": p["mode"].removeprefix("FLAT_MODE_"),
                    "user_defined": p["userDefined"],
                    "modified": p["isModified"],
                    "visible": p["isVisible"],
                    "caption_settings": [s["id"] for s in p["settingArray"]],
                    "settings": [
                        dec.setting(int(k), v, with_options=False)
                        for k, v in values.items()
                    ],
                }
            )
    return {
        "camera": data["info"],
        "settings": settings,
        "statuses": statuses,
        "presets": presets,
    }


SOURCE_MARK = {"spec": "", "camera": "", "inferred": "~", None: ""}


def label(name: str | None, num: int | str, source: str | None = None) -> str:
    return f"{SOURCE_MARK[source]}{name} ({num})" if name else f"#{num}"


def setting_label(s: dict) -> str:
    return label(s["name"], s["id"], s["name_source"])


def value_label(s: dict) -> str:
    return label(s["value_name"], s["value"], s["value_source"])


def preset_lines(presets: list[dict]) -> list[str]:
    """Each preset's settings that differ between presets; the rest are camera-wide."""
    per_preset = [{s["id"]: s["value"] for s in p["settings"]} for p in presets]
    varying = {
        sid
        for v in per_preset
        for sid in v
        if len({p.get(sid) for p in per_preset}) > 1
    }
    out = []
    for p in presets:
        flags = ", ".join(f for f in ("user_defined", "modified") if p[f])
        out.append(
            f"[{p['group']}] {p['title']}  mode={p['mode']}  id={p['id']}"
            + (f"  ({flags})" if flags else "")
        )
        shown = [
            s
            for s in p["settings"]
            if s["id"] in varying or s["id"] in p["caption_settings"]
        ]
        out += [
            f"    {'*' if s['id'] in p['caption_settings'] else ' '} {setting_label(s):38} = {value_label(s)}"
            for s in sorted(
                shown, key=lambda s: (s["id"] not in p["caption_settings"], s["id"])
            )
        ]
    return out


def to_text(d: dict) -> str:
    cam = d["camera"]
    out = [
        f"{cam['model_name']}  firmware {cam['firmware_version']}",
        "Names: plain = Open GoPro spec or camera strings; ~ = inferred (see inferred_names.json);",
        "       #N = unknown.",
        "",
        "== PRESETS ==  (settings that differ between presets; * = shown on the preset tile)",
    ]
    out += preset_lines(d["presets"])
    out += ["", "== CURRENT SETTINGS =="]
    for s in sorted(
        d["settings"], key=lambda s: (s["name"] is None, s["menu_groups"], s["id"])
    ):
        groups = "/".join(s["menu_groups"]) or "-"
        opts = ", ".join(str(o["name"] or o["value"]) for o in s["options"])
        out.append(
            f"{setting_label(s):40} = {value_label(s):28} [{groups}]  options: {opts}"
        )
    out += ["", "== STATUS =="]
    out += [f"{label(s['name'], s['id']):40} = {s['value']}" for s in d["statuses"]]
    return "\n".join(out) + "\n"


def md_cell(text: object) -> str:
    return str(text).replace("|", "\\|")


def to_markdown(d: dict, inferred: dict[str, dict]) -> str:
    """Reference table of every setting the camera reports."""
    cam = d["camera"]
    out = [
        f"# {cam['model_name']} settings (firmware {cam['firmware_version']})",
        "",
        "Generated by `decode.py`. Name sources: **spec** = Open GoPro SDK; **camera** = the camera's",
        "own label strings or mode list; **inferred** = deduced here (a `?` marks a weaker guess);",
        "blank = unknown. Options are shown by name where known, otherwise by number.",
        "",
        "| ID | Name | Source | Menu | Options | Evidence |",
        "|---:|---|---|---|---|---|",
    ]
    for s in sorted(d["settings"], key=lambda s: s["id"]):
        opts = ", ".join(str(o["name"] or o["value"]) for o in s["options"])
        evidence = inferred.get(str(s["id"]), {}).get("evidence", "")
        cells = [
            s["id"],
            s["name"] or "",
            s["name_source"] or "",
            ", ".join(s["menu_groups"]),
            opts,
            evidence,
        ]
        out.append("| " + " | ".join(md_cell(c) for c in cells) + " |")
    return "\n".join(out) + "\n"


def main() -> None:
    data_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else dump(Camera())
    decoded = decode(data_dir)
    save_json(data_dir / "decoded.json", decoded)
    (data_dir / "decoded.txt").write_text(to_text(decoded))
    (data_dir / "settings.md").write_text(
        to_markdown(decoded, inferred_names(data_dir))
    )
    print(f"Wrote decoded.json, decoded.txt and settings.md in {data_dir}")


if __name__ == "__main__":
    main()
