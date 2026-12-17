"""Which units go together. A unit is a dict: name, mac, signal, layout, modules, head, tilted."""
from __future__ import annotations

SCAN_SECONDS = 6.0


def is_head(name: str) -> bool:
    return name.startswith(("Head", "Pan", "Gimbal"))


def is_head_one(unit: dict) -> bool:
    return unit["name"].startswith("HeadONE")


def is_grouped(unit: dict) -> bool:
    return unit["layout"] not in ("", "none")


def scan(sdk) -> list[dict]:
    """Units in range. With the real SDK this also says whether a HeadONE lies on its side."""
    try:
        seen, tilted = _scan_detailed()
    except ImportError:                       # another SDK version: scan without the tilt flag
        seen, tilted = sdk.discover(seconds=SCAN_SECONDS), {}
    units = []
    for u in seen:
        layout = getattr(u.layout, "name", None)
        units.append({"name": u.name, "mac": u.mac, "signal": u.signal,
                      "layout": "" if layout is None else layout.lower(),
                      "modules": list(u.modules), "head": is_head(u.name), "tilted": tilted.get(u.mac)})
    return units


def _scan_detailed():
    # SDK 0.1.5 reads each unit's orientation but `discover()` does not pass it on.
    from edelkrone.api.connect import _radio, _scan, _seen
    from edelkrone.api.info import mac_text

    radio = _radio()
    try:
        rigs = _scan(radio, until=lambda _rigs: False, timeout=SCAN_SECONDS)
        tilted = {mac_text(d.adv_data.mac): d.is_tilted for rig in rigs for d in rig.devices}
        return [_seen(rig) for rig in rigs], tilted
    finally:
        radio.dispose()


def head_one_pair(units: list[dict]) -> tuple[dict, dict] | None:
    """(pan, tilt) when exactly one free HeadONE stands upright and one lies on its side."""
    free = [u for u in units if is_head_one(u) and not is_grouped(u)]
    upright = [u for u in free if u.get("tilted") is False]
    side = [u for u in free if u.get("tilted") is True]
    return (upright[0], side[0]) if len(upright) == 1 and len(side) == 1 else None


def suggested(units: list[dict], remembered: set[str]) -> set[str]:
    """Addresses to tick after a scan."""
    ticked = {u["mac"] for u in units if u["mac"] in remembered}
    pair = head_one_pair(units)
    other_head = any(u["head"] and not is_head_one(u) and u["mac"] in ticked for u in units)
    if pair and not other_head:
        ticked |= {pair[0]["mac"], pair[1]["mac"]}
    return ticked


def split(chosen: list[dict]) -> tuple[dict, list[dict]]:
    """(the unit to connect to, the units to join to it)."""
    main = min(chosen, key=lambda u: (not is_grouped(u), not u["head"],
                                      not u["name"].startswith("HeadPLUS"), bool(u.get("tilted"))))
    return main, [u for u in chosen if u is not main]


def problem(chosen: list[dict]) -> str:
    """Why these cannot be joined, when that is known before asking the device."""
    if not chosen:
        return "Tick at least one device."
    ones = [u for u in chosen if is_head_one(u) and not is_grouped(u)]
    if len(ones) == 2 and ones[0].get("tilted") is not None and ones[0]["tilted"] == ones[1].get("tilted"):
        how = "on their side" if ones[0]["tilted"] else "upright"
        return (f"Both HeadONE are {how}. One must stand upright (pan) and one lie on its side (tilt). "
                "Fix the mounting and press Scan.")
    return ""


def role(unit: dict) -> str:
    if is_head_one(unit) and not is_grouped(unit) and unit.get("tilted") is not None:
        return "on its side: tilt" if unit["tilted"] else "upright: pan"
    return "Head" if unit["head"] else "Module"


def advice(units: list[dict]) -> str:
    """One line under the list after a scan."""
    if head_one_pair(units):
        return "Two HeadONE found: pan and tilt. Both are ticked, press Connect."
    ones = [u for u in units if is_head_one(u) and not is_grouped(u)]
    if len(ones) == 2:
        return problem(ones) or "Two HeadONE found. Tick both and press Connect."
    return ""
