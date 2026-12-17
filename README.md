# GoPro Mission 1 Pro: notes on its Open GoPro settings

Unofficial notes and tools for controlling a **GoPro Mission 1 Pro** over USB with the
[Open GoPro](https://gopro.github.io/OpenGoPro/) HTTP API, and for working out what its
settings are. GoPro's published spec and SDK name only 28 of the 110 settings this camera
reports; this repository names 36 more and records the evidence for each.

Tested with firmware `H26.01.04.10.70` (GoPro Labs). Other firmware or models may differ:
dumps from other cameras are welcome (see [Contributing](#contributing)).

**Reference table of every setting:**
[data/mission-1-pro/H26.01.04.10.70/settings.md](data/mission-1-pro/H26.01.04.10.70/settings.md)

> [!WARNING]
> Changing any of settings #260–#271 reset the image settings of **every** preset on the
> camera, including custom ones. Snapshot your presets
> with `capture_presets.py` before experimenting; `restore_presets.py` puts them back.

## Findings

### Connecting over USB

- Plugged in by USB-C, the camera appears as a network adapter (on macOS, a hardware port
  named after the camera). The computer gets an address on `172.2X.1YZ.0/24` and the camera
  is always `.51` on that network, port 8080. `/gopro/version` reports Open GoPro 2.0.
- Reading needs no setup. Changing presets or settings first needs wired control enabled:
  `GET /gopro/camera/control/wired_usb?p=1` (status 116 shows whether it is on).
- **Keep-alive is required.** With wired control on, the camera still auto-powers-off
  after its auto-power-down time (5 minutes here) unless the client sends
  `GET /gopro/camera/keep_alive` every few seconds. The tools here do that in a background
  thread.
- A refused setting change returns HTTP 403 with the options the camera would accept
  right now, which is a quick way to see whether a setting is locked:
  `{"error": 1, "setting_id": 111, "option_id": 10, "available_options": []}`.

### The camera describes itself

`GET /gp/gpControl` (the older GoPro API, still served) returns the camera's full schema:

- every setting with its valid options (114 settings),
- the camera modes (18), the status names (all 84 statuses get names),
- `display_hints`: which settings appear in which on-camera menu, and in what order,
- `filters` (170): which settings or statuses lock or blacklist the options of others.

Settings and options carry a numeric `str_id` (a label in the camera's string table)
instead of a display name, and the string table itself isn't served, at least at any path
tried here. But one string table holds both setting and option labels, which turns out to
be useful (below).

### Presets

`GET /gopro/camera/presets/get` lists presets with only the four settings shown on each
preset's tile. To get a preset's full settings, load it
(`/gopro/camera/presets/load?id=...`) and read `/gopro/camera/state`;
`capture_presets.py` does this for every preset and puts the active one back.

### Naming the unnamed settings

Three sources, kept separate in the output:

1. **spec**: the Open GoPro SDK's setting enums.
2. **camera**: a setting or option whose `str_id` matches one the spec names gets that
   name. For example #84 shares its label with `setup_language`, and its menu (Regional)
   says it is the menu language, where #223 is the voice-control language.
3. **inferred**, in [inferred_names.json](data/mission-1-pro/inferred_names.json), each
   with its evidence. A trailing `?` marks a weaker guess. The evidence comes from:
   - comparing the full settings of every preset (for example #116 is 101 in exactly the
     presets set up for Log color),
   - the schema's `filters` (for example #145's allowed values change with the anti-flicker
     setting, as a shutter speed's would),
   - `probe.py`, which sets each option of an unknown setting on a scratch preset and records
     what else changes.

Notable results:

| Settings | What they are | Evidence |
|---|---|---|
| 239 | Preset mode | values are the schema's mode ids (12 Standard, 27 Slo-Mo, 36 Low Light, 24 Motion, 29 Star Trails, ...) |
| 129–132 | The four on-screen shortcut slots | in the Shortcuts menu; their options are the label strings of other settings |
| 260–271 | Lock flags, one per image/audio setting | `filters`: each, when 1, locks one setting (below) |
| 112 | Exposure region | changing it moves the `exposure_select_x/y` statuses |
| 111 | Lapse speed | every value is blacklisted in all modes except Motion |
| 13, 115–118, 198 | Image settings: ISO max?, white balance?, color profile, sharpness, EV, noise reduction? | values match the settings a recorded clip reports (below) |
| 276–281, 288–290 | Per-audio-track settings, three of each | locked according to statuses 124–126 (`audio_track_primary/secondary/tertiary`) |

Lock flags and the setting each locks:

| Flag | 260 | 261 | 262 | 263 | 264 | 265 | 266 | 267 | 268 | 269 | 270 | 271 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Locks | 183 bit depth | 182 bit rate | 118 EV | 116 color | 115 white balance? | 117 sharpness | 198 noise reduction? | 13 ISO max? | 218 | 199 | 214 | 203 |

Setting any of these on one preset changed it on most presets and reset the locked
settings to their defaults.

Other structure:

- The two "Dashboard" menus mirror each other setting for setting: 86↔206, 112↔209,
  154↔210, 221↔208, 222↔212, 226↔211. Changing one changes its partner.
- #47 and #64 (Live Stream resolution) change together.
- Low Light mode blacklists every value of #198 and #266, so the camera sets them itself.
- The camera shut down while #256 (first item in the Image menu) was being changed. This
  may have been the auto power-off (see keep-alive above) rather than #256; `probe.py`
  skips it either way.

### What a recorded clip says

A clip's MP4 header holds a GPMF "Global Settings" block with the capture settings as
plain-text values. Recording one clip in a known preset and matching these against the
preset's settings named several Image-menu settings:

| Clip key | Value in the test clip | Setting and its value in the preset |
|---|---|---|
| `PTCL` | `GPLOG2` | #116 color profile = 101 |
| `PTWB` | `5500K` | #115 white balance? = 2 |
| `PTSH` | `LOW` | #117 sharpness = 2 (camera string "LOW") |
| `PTEV` | `0.0` | #118 EV compensation = 4 (middle of 9 steps) |
| `PIMX`, `PIMN`, `PIMD` | `1600`, `25`, `RANGE` | #13 ISO max? = 103 |
| `DNSC` | `LOW` | #198 noise reduction? = 0 (camera string "LOW") |
| `BITR` | `MAX` | #182 video bit rate = MAX |
| `VFOV` | `L` | #121 video lens = LINEAR |
| `EISE`, `EISA` | `Y`, `HS EIS` | #135 HyperSmooth = LOW |
| `DUST` | `NO_LIMIT` | #156 video duration = NO_LIMIT |

Other keys whose settings aren't identified yet: `IMGT` (`BALANCED`), `MBLR` (`ADAPTIVE`),
`EXMD` (`AUTO`), `PWPR` (`PERFORMANCE`), `HDRT`, `HSGT`, `LMOD`, `MMOD`, `AUDO`, `AUDT`,
`AUPT`, `APTO`, `AUBT`. Each test clip recorded with a different value of an unknown
setting can pin down one more.

**Log footage is tagged as Rec.709.** In the clip above, recorded in GP-Log2, the HEVC
stream's own color metadata (VUI) says BT.709 primaries, transfer and matrix, full range;
the MP4 has no `colr` box. Editors that trust the tags treat the footage as Rec.709:
DaVinci Resolve 21 set the clip's input color space to "Rec.709 (Scene)". Resolve 21 has a
"GoPro GP-Log2" input color space; set it by hand (or as the project default for an
all-Log project).

Still unknown: 46 settings, including several in the Image menu (#199, #218, #256, #258,
#259). If you know what one is, please open an issue or a pull request against
`inferred_names.json`.

## Tools

Python 3.10+, standard library only. Plug the camera in by USB first; the scripts find it
on their own, or set `GOPRO_IP`.

| Script | What it does |
|---|---|
| `decode.py` | Dumps the camera into `data/<model>/<firmware>/` and writes `decoded.txt`, `decoded.json` and `settings.md` there. `decode.py DATA_DIR` decodes a saved dump. |
| `capture_presets.py [OUT.json]` | Saves every preset's full settings (default: `presets_full.json` in the data directory). Switches presets, then switches back. |
| `restore_presets.py SNAPSHOT.json [PRESET_ID ...]` | Puts presets back to a snapshot. |
| `probe.py` | Tries the options of settings the spec doesn't name, on the built-in VIDEO preset. Snapshots every preset first and reports any preset that changed. |
| `gopro.py` | The small HTTP client they share. |

`probe.py` changes camera settings. Some changes are camera-wide or can't be undone through
the API (values the current mode blacklists), so only run it on a camera whose presets you
can recreate, for example from GoPro Labs QR codes.

### Privacy

Every file the tools write has the camera's serial number, Wi-Fi MAC address, network
names and camera name replaced by `<redacted>`. To scrub other text, such as personal
preset names, put replacements in `redact.local.json` (git-ignored):

```json
{"My Initials ": "Custom "}
```

Recorded clips are another matter: their metadata includes the camera's serial number,
the name of the preset they were recorded in, and the time zone. Don't publish raw clips
if that matters to you.

## Contributing

Dumps from other firmware versions or GoPro models are useful: run `capture_presets.py` and
`decode.py`, check the new `data/` directory for anything personal, and open a pull request.

## License

MIT (see [LICENSE](LICENSE)), except `third_party/opengopro/settings.py`, which is GoPro's
Open GoPro SDK file under its own MIT license (see [third_party/opengopro](third_party/opengopro)).
The files under `data/` are responses recorded from the camera.

Not affiliated with or endorsed by GoPro, Inc. GoPro is a trademark of GoPro, Inc.; product
names are used here only to identify the hardware.
