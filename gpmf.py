"""Read the capture settings a GoPro writes into each clip's MP4 header (GPMF in moov/udta)."""

import struct
from collections.abc import Iterator

# Per-clip or identifying values, not settings: serial, preset name, time zone, dates, ids, debug.
NOT_SETTINGS = {
    "CASN",
    "PRCN",
    "TZON",
    "CDAT",
    "CDTM",
    "CPID",
    "CINF",
    "DBGM",
    "DVID",
    "DVNM",
}
# Highlight markers etc. are per-clip data, not settings.
SKIP_DEVICES = {"Highlights", "User Metadata"}

NUMERIC = {
    "b": "b",
    "B": "B",
    "s": "h",
    "S": "H",
    "l": "i",
    "L": "I",
    "f": "f",
    "j": "q",
    "J": "Q",
    "d": "d",
}


def boxes(
    data: bytes, start: int = 0, end: int | None = None
) -> Iterator[tuple[str, int, int]]:
    """MP4 boxes in data[start:end] as (type, payload start, box end)."""
    end = len(data) if end is None else end
    p = start
    while p + 8 <= end:
        size, kind = struct.unpack(">I4s", data[p : p + 8])
        header = 8
        if size == 1:
            size, header = struct.unpack(">Q", data[p + 8 : p + 16])[0], 16
        if size < header:
            return
        yield kind.decode("latin1"), p + header, p + size
        p += size


def find_box(data: bytes, path: list[str]) -> bytes | None:
    start, end = 0, len(data)
    for name in path:
        found = next(
            ((s, e) for kind, s, e in boxes(data, start, end) if kind == name), None
        )
        if found is None:
            return None
        start, end = found
    return data[start:end]


def klv(data: bytes) -> Iterator[tuple[str, str, bytes]]:
    """GPMF key-length-value entries as (key, type, payload)."""
    p = 0
    while p + 8 <= len(data):
        key = data[p : p + 4]
        if not key.strip(b"\0"):
            return
        kind, size, repeat = (
            chr(data[p + 4]),
            data[p + 5],
            int.from_bytes(data[p + 6 : p + 8], "big"),
        )
        n = size * repeat
        yield key.decode("latin1"), kind, data[p + 8 : p + 8 + n]
        p += 8 + ((n + 3) & ~3)


def value(kind: str, payload: bytes) -> object:
    if kind == "c":
        return (
            payload.split(b"\0", 1)[0].decode("latin1").strip()
        )  # may be padded with junk
    if kind == "F":
        return payload.decode("latin1")
    if kind in NUMERIC:
        fmt = ">" + NUMERIC[kind]
        width = struct.calcsize(fmt)
        vals = [
            struct.unpack(fmt, payload[i : i + width])[0]
            for i in range(0, len(payload), width)
        ]
        vals = [round(v, 4) if isinstance(v, float) else v for v in vals]
        return vals[0] if len(vals) == 1 else vals
    return payload.hex()


def settings(moov: bytes) -> dict[str, object]:
    """Setting keys from a clip's moov box; identifying and per-clip keys are left out."""
    gpmf = find_box(moov, ["udta", "GPMF"])
    out: dict[str, object] = {}
    for key, kind, payload in klv(gpmf or b""):
        if key != "DEVC" or kind != "\0":
            continue
        entries = list(klv(payload))
        name = next((value(k, p) for key2, k, p in entries if key2 == "DVNM"), "")
        if name in SKIP_DEVICES:
            continue
        for key2, k, p in entries:
            if key2 not in NOT_SETTINGS and k != "\0":
                out[key2] = value(k, p)
    return out
