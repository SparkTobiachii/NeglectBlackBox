"""vrcn_host.ui.nav_layout - the grouping of the sidebar (host 1.2.0): which page sits in which group, in which order, which groups are folded.

`NavEntry.group` (Personal / Neglect / Tools) is part of the FROZEN contract and stays what the package says; the host maps entry KEYS onto its own
groups instead. `DEFAULT_LAYOUT` is the grouping the owner gets out of the box; the user can change it (sidebar editor: right click on the sidebar ->
"Edit sidebar", or Settings > Sidebar): move / sort pages, create / rename / delete groups, reset. The result is stored as the settings key
`nav.layout` = [{"name": "Social", "keys": ["feed", ...]}, ...]; folded groups in `nav.collapsed` = ["Groups", ...].

Rules of `resolve()`:
  * keys the layout names but the program does not have (rights, an older package) are skipped - and KEPT in the stored layout;
  * a key the layout does not name goes to its default group (DEFAULT_MAP); if that group is not in a user layout, to "Other"; a key unknown to the
    default map goes to a group named like its old `NavEntry.group` (default layout) / "Other" (user layout);
  * nothing is ever lost: deleting a group moves its pages to "Other".

Pure functions on plain lists / dicts (no Qt) so tests can check every rule; `vrcn_host.ui.sidebar_editor` is the Qt editor on top."""

from __future__ import annotations

import copy
from typing import Any

OTHER = "Other"
# the default grouping of the 29 pages of package 1.1.x / 1.2.0 (inventory of ctx.visible_nav() with every right, 2026-12-01)
DEFAULT_LAYOUT: list[dict[str, Any]] = [
    {"name": "Social", "keys": ["feed", "friends_locations", "friend_list", "friend_log", "notifications", "search", "favorites", "moderation", "charts"]},
    {"name": "Instance", "keys": ["monitor", "player_list", "gamelog", "recorder.log"]},
    {"name": "Groups", "keys": ["groups.manager", "groups.analytics", "groups.bans", "groups.invitations", "groups.events"]},
    {"name": "Media", "keys": ["photos", "my_avatars"]},
    {"name": "In-game", "keys": ["overlay", "chatbox", "osc"]},
    {"name": "Tools", "keys": ["tools.recovery", "tools.shield", "tools.launch", "tools.registry"]},
    {"name": "System", "keys": ["tools.logs", "tools.appearance"]},
]
DEFAULT_MAP: dict[str, str] = {k: g["name"] for g in DEFAULT_LAYOUT for k in g["keys"]}
HOVER_DELAYS: dict[str, tuple[int, int]] = {"fast": (120, 130), "calm": (300, 220)}  # settings nav.hover_delay -> (delay ms, animation ms)
# host 2.0.2 (owner): the sidebar starts as the icon rail that opens on hover; expanded / compact stay selectable (Settings > Sidebar, Appearance)
DEFAULT_MODE = "icon"
MODE_RESET_KEY = "nav.mode_reset"  # set once the 2.0.2 reset below ran: 1.3.0 - 2.0.1 stored "expanded" as the default


def nav_mode(settings: Any) -> str:
    """The stored sidebar mode, DEFAULT_MODE when none is stored."""
    try:
        return str(settings.get("nav.mode", DEFAULT_MODE) or DEFAULT_MODE)
    except Exception:
        return DEFAULT_MODE


def reset_mode_once(settings: Any) -> bool:
    """Host 2.0.2: put every install on the icon rail ONCE (hosts 1.3.0 - 2.0.1 defaulted to, and the Appearance page stored, "expanded"). A mode
    the user picks afterwards stays. True when it reset."""
    try:
        if settings.get(MODE_RESET_KEY):
            return False
        settings.set("nav.mode", DEFAULT_MODE)
        settings.set(MODE_RESET_KEY, 1)
        return True
    except Exception:
        return False


def default_layout() -> list[dict[str, Any]]:
    return copy.deepcopy(DEFAULT_LAYOUT)


def clean(layout: Any) -> list[dict[str, Any]] | None:
    """A stored `nav.layout` checked: a list of {"name": non-empty str, "keys": [str, ...]}, names unique, a key in one group only. None when it is
    not a usable layout (the default applies)."""
    if not isinstance(layout, list):
        return None
    out: list[dict[str, Any]] = []
    names: set[str] = set()
    seen: set[str] = set()
    for g in layout:
        if not isinstance(g, dict):
            continue
        name = str(g.get("name") or "").strip()[:40]
        if not name or name in names:
            continue
        keys: list[str] = []
        for k in g.get("keys") or []:
            if isinstance(k, str) and k and k not in seen:
                seen.add(k)
                keys.append(k)
        names.add(name)
        out.append({"name": name, "keys": keys})
    return out or None


def resolve(entries: list[tuple[str, str]], layout: Any = None) -> list[tuple[str, list[str]]]:
    """`entries` = [(key, old_group), ...] of the visible pages in their package order; `layout` = the stored `nav.layout` or None. Returns
    [(group, [key, ...]), ...] in display order, EMPTY groups included (the rail skips them, the editor shows them)."""
    user = clean(layout)
    groups = copy.deepcopy(user) if user is not None else default_layout()
    present = [k for k, _g in entries]
    known = set(present)
    old_group = dict(entries)
    out: list[tuple[str, list[str]]] = []
    placed: set[str] = set()
    for g in groups:
        keys = [k for k in g["keys"] if k in known and k not in placed]
        placed.update(keys)
        out.append((g["name"], keys))
    index = {name: i for i, (name, _k) in enumerate(out)}
    for key in present:
        if key in placed:
            continue
        target = DEFAULT_MAP.get(key) or (old_group.get(key) if user is None else "") or OTHER
        if target not in index:
            target = target if user is None else OTHER
        if target not in index:
            index[target] = len(out)
            out.append((target, []))
        out[index[target]][1].append(key)
        placed.add(key)
    return out


def to_layout(groups: list[tuple[str, list[str]]], previous: Any = None, visible: set[str] | None = None) -> list[dict[str, Any]]:
    """The editor's result (every group with its VISIBLE keys) as a storable layout. Keys of `previous` that the editor did not show (`visible`
    = the keys it showed) stay in their old group - or go to "Other" when that group is gone - so a page hidden by a right keeps its place."""
    out = [{"name": name, "keys": list(keys)} for name, keys in groups]
    prev = clean(previous) or default_layout()
    if visible is None:
        return out
    by_name = {g["name"]: g for g in out}
    for g in prev:
        for key in g["keys"]:
            if key in visible or any(key in x["keys"] for x in out):
                continue
            target = by_name.get(g["name"])
            if target is None:
                target = by_name.get(OTHER)
                if target is None:
                    target = {"name": OTHER, "keys": []}
                    out.append(target)
                    by_name[OTHER] = target
            target["keys"].append(key)
    return out


# ---------------------------------------------------------------- editor operations (each returns a NEW layout)
def move_key(layout: list[dict[str, Any]], key: str, group: str, index: int = -1) -> list[dict[str, Any]]:
    """`key` into `group` at `index` (-1 = at the end); the group is created at the end when it does not exist."""
    out = copy.deepcopy(layout)
    for g in out:
        if key in g["keys"]:
            g["keys"].remove(key)
    target = next((g for g in out if g["name"] == group), None)
    if target is None:
        target = {"name": group, "keys": []}
        out.append(target)
    if index < 0 or index > len(target["keys"]):
        target["keys"].append(key)
    else:
        target["keys"].insert(index, key)
    return out


def create_group(layout: list[dict[str, Any]], name: str) -> list[dict[str, Any]]:
    name = unique_name(layout, name or "New group")
    return [*copy.deepcopy(layout), {"name": name, "keys": []}]


def rename_group(layout: list[dict[str, Any]], old: str, new: str) -> list[dict[str, Any]]:
    new = (new or "").strip()[:40]
    if not new or new == old:
        return copy.deepcopy(layout)
    new = unique_name([g for g in layout if g["name"] != old], new)
    return [{"name": new if g["name"] == old else g["name"], "keys": list(g["keys"])} for g in layout]


def delete_group(layout: list[dict[str, Any]], name: str) -> list[dict[str, Any]]:
    """The group goes; its pages move to "Other" (created when needed). Deleting "Other" itself with pages in it keeps it."""
    gone = next((g for g in layout if g["name"] == name), None)
    if gone is None:
        return copy.deepcopy(layout)
    if name == OTHER and gone["keys"]:
        return copy.deepcopy(layout)
    out = [copy.deepcopy(g) for g in layout if g["name"] != name]
    if gone["keys"]:
        other = next((g for g in out if g["name"] == OTHER), None)
        if other is None:
            other = {"name": OTHER, "keys": []}
            out.append(other)
        other["keys"].extend(gone["keys"])
    return out


def move_group(layout: list[dict[str, Any]], name: str, index: int) -> list[dict[str, Any]]:
    out = copy.deepcopy(layout)
    g = next((x for x in out if x["name"] == name), None)
    if g is None:
        return out
    out.remove(g)
    out.insert(max(0, min(index, len(out))), g)
    return out


def unique_name(layout: list[dict[str, Any]], name: str) -> str:
    names = {g["name"] for g in layout}
    if name not in names:
        return name
    n = 2
    while f"{name} {n}" in names:
        n += 1
    return f"{name} {n}"


__all__ = [
    "DEFAULT_LAYOUT", "DEFAULT_MAP", "HOVER_DELAYS", "OTHER", "clean", "create_group", "default_layout", "delete_group", "move_group", "move_key",
    "rename_group", "resolve", "to_layout", "unique_name",
]
