# GoPro Mission 1 Pro: notes on its Open GoPro settings

Unofficial notes and tools for controlling a **GoPro Mission 1 Pro** over USB with the
[Open GoPro](https://gopro.github.io/OpenGoPro/) HTTP API, and for working out what its
settings are. GoPro's published spec and SDK name only 28 of the 110 settings this camera
reports; this repository names 46 more, most with every value, and records the evidence
for each.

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
| 13, 115–118, 198, 199, 218, 256, 258, 259 | The Image (Protune) menu: ISO, white balance, color profile, sharpness, EV, noise reduction?, HDR video, motion blur, image tuning, exposure mode, ISO mode | each value recorded in a test clip (below) |
| 139, 203, 214 | Audio: raw audio, audio tuning, audio mode | each value recorded in a test clip |
| 276–281, 288–290 | Per-audio-track settings, three of each | locked according to statuses 124–126 (`audio_track_primary/secondary/tertiary`) |

Lock flags and the setting each locks:

| Flag | 260 | 261 | 262 | 263 | 264 | 265 | 266 | 267 | 268 | 269 | 270 | 271 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Locks | 183 bit depth | 182 bit rate | 118 EV | 116 color | 115 white balance | 117 sharpness | 198 noise reduction? | 13 ISO | 218 motion blur | 199 HDR video | 214 audio mode | 203 audio tuning |

Setting any of these on one preset changed it on most presets and reset the locked
settings to their defaults.

Other structure:

- The two "Dashboard" menus mirror each other setting for setting: 86↔206, 112↔209,
  154↔210, 221↔208, 222↔212, 226↔211. Changing one changes its partner.
- #47 and #64 (Live Stream resolution) change together.
- Low Light mode blacklists every value of #198 and #266, so the camera sets them itself.
- Turning on HDR video (#199) forces the color profile to Natural; 8-bit (#183) does too,
  so Log needs 10-bit.
- The shutter (#145) can only be set when exposure mode (#258) is Manual or Range. Its
  options differ: fixed speeds in Manual, ranges such as 102 "1/120-1/7680" in Range.
- 10-bit (#183 = 2) isn't available at 1080p (#2 = 9 or 110) or at resolution #44 for any
  common frame rate, so neither is GP-Log2. #44 is 1440p 4:3 (Labs `r14`). 240 fps exists
  only at #44, so 240 fps footage is always 8-bit and never Log. 4K 4:3 (#2 = 112) refused
  240 and 200 fps but took 120 fps with 10-bit GP-Log2.
- Low Light mode accepts GP-Log2, 10-bit, the Max bit rate, Linear lens, EV and sharpness,
  but at 30 fps only 4K 16:9 (not 4:3); ISO is always Auto and noise reduction is fixed.
- GoPro Labs QR codes that create a preset (`$PRES="icon,name"`) should repeat the mode
  command after the name, as in `mV$PRES="14,DIVE"mVr4T...`. A Low Light code without the
  repeat (`mVN$PRES="..."r4T...`) created the preset but left its settings at the defaults.

### What a recorded clip says

A clip's MP4 header holds a GPMF "Global Settings" block with the capture settings as
plain-text values (`gpmf.py` reads it). `clip_probe.py` set each value of each Image and
Audio setting in turn, recorded a 1.5-second clip, and compared its header with a
baseline clip ([clip_probe.json](data/mission-1-pro/H26.01.04.10.70/clip_probe.json)):

| Setting | Clip key | Values |
|---|---|---|
| #116 color profile | `PTCL` | 1 Flat, 2 Natural, 100 Vibrant, 101 GP-Log2, 102 Cinematic |
| #118 EV compensation | `PTEV` | 0 +2.0 ... 4 0.0 ... 8 −2.0, in half stops |
| #115 white balance | `PTWB` | 2 5500K, 3 6500K, 4 Native, 5 4000K, 7 6000K, 9 2800K, 10 3200K, 11 4500K, 12 5000K |
| #13 ISO | `PIMX`, `PIMN` | maximum in Range mode: 101 6400, 103 1600, 104 800, 106 200; a fixed ISO in Manual mode (8 = 100) |
| #259 ISO mode | `PIMD` | 0 Auto, 1 Manual, 2 Range |
| #258 exposure mode | `EXMD`, `EXMN`, `EXMX` | 0 Auto, 1 Manual, 2 Range (with shutter limits) |
| #117 sharpness | `PTSH` | 0 High, 1 Medium, 2 Low |
| #198 noise reduction? | `DNSC` | 0 Low, 1 Medium, 2 High |
| #218 motion blur | `MBLR` | 0 Adaptive, 1 High, 101 Reduction, 102 Low, 103 Medium |
| #199 HDR video | `HDRT` | 1 records DCG HLG |
| #256 image tuning | `IMGT` | 0 Underwater, 1 Face, 2 Sport, 3 Balanced |
| #182 video bit rate | `BITR` | 0 Standard, 1 High, 2 Max |
| #135 HyperSmooth | `EISE`, `EISA` | 0 off, 1 on, 4 AutoBoost (which also narrows the field of view) |
| #257 ? | `GFRE` | 1 sets GFRE and narrows the field of view from about 100° to 80° |
| #139 raw audio | `AUPT`, `APTO` | 3 Off, 4 32-bit float, 5 24-bit PCM |
| #214 audio mode | `AUDO` | 0 Stereo, 2 Auto, 4 Wind |
| #203 audio tuning | `AUDT` | 0 Standard, 1 Voice |

Also in the header: lens (`VFOV`, plus the lens's field of view and distortion polynomial),
resolution and frame rate, duration limit (`DUST`), and keys not yet tied to a setting
(`PWPR`, `HSGT`, `LMOD`, `MMOD`, `AUBT`).

`clip_probe.py` lessons: #105 at value 2 delays the start of recording (capture delay?), so
a stop sent right after starting is ignored and the camera keeps recording; the script now
repeats the stop. Some text values are padded with stray bytes after their terminating null.

**Log footage is tagged as Rec.709.** In the clip above, recorded in GP-Log2, the HEVC
stream's own color metadata (VUI) says BT.709 primaries, transfer and matrix, full range;
the MP4 has no `colr` box. Editors that trust the tags treat the footage as Rec.709:
DaVinci Resolve 21 set the clip's input color space to "Rec.709 (Scene)". Resolve 21 has a
"GoPro GP-Log2" input color space; set it by hand (or as the project default for an
all-Log project).

Still unknown: 36 settings, mostly in the Dashboard, Displays and photo modes. If you know
what one is, please open an issue or a pull request against `inferred_names.json`.

## Tools

Python 3.10+, standard library only. Plug the camera in by USB first; the scripts find it
on their own, or set `GOPRO_IP`.

| Script | What it does |
|---|---|
| `decode.py` | Dumps the camera into `data/<model>/<firmware>/` and writes `decoded.txt`, `decoded.json` and `settings.md` there. `decode.py DATA_DIR` decodes a saved dump. |
| `capture_presets.py [OUT.json]` | Saves every preset's full settings (default: `presets_full.json` in the data directory). Switches presets, then switches back. |
| `restore_presets.py SNAPSHOT.json [PRESET_ID ...]` | Puts presets back to a snapshot. |
| `check_presets.py SNAPSHOT.json [PRESET_ID ...]` | Lists, by name, every setting that differs from a snapshot, and presets added or removed. Changes nothing. |
| `probe.py` | Tries the options of settings the spec doesn't name, on the built-in VIDEO preset. Snapshots every preset first and reports any preset that changed. |
| `clip_probe.py PRESET_ID` | For each Image and Audio setting value, records a short clip on the given preset, reads the settings in its header, and deletes it (only clips it recorded). Restores every preset afterwards. |
| `gpmf.py` | Reads the settings block from a clip's MP4 header. |
| `gopro.py` | The small HTTP client they share. |

A change made on the camera while a preset is active is saved into that preset, and GoPro
Labs has no way to lock one. To catch that, snapshot your presets once they're right
(`capture_presets.py known_good.json`) and run `check_presets.py known_good.json` before a
shoot.

`probe.py` and `clip_probe.py` change camera settings. Some changes are camera-wide or can't be undone through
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
