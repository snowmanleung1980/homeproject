"""Find-duplicates aggregator (Phase A): list/detail/selection over existing grp/exact_dup/dup_of.

No file moves, hash verify, or delete_audit — those are Phase B+.
"""
from __future__ import annotations

import os
import sqlite3
from collections import defaultdict
from typing import Any

from .imgio import is_raw, is_video, media_kind
from .runner import _leader_key

LIVE_PAIR_SEC = 3.0
MEMBER_COLS = (
    "id", "path", "size", "mtime", "sidecar", "status", "fp", "ts",
    "width", "height", "local_score", "vlm_score", "aesthetic", "tech_score",
    "dup_of", "grp", "dup_action", "quarantined_at", "cand",
)


class SelectionError(ValueError):
    """Invalid keep/delete selection (HTTP 400)."""


def _row_dict(r: sqlite3.Row | dict) -> dict:
    return dict(r) if not isinstance(r, dict) else r


def _fp_short(fp: str | None, n: int = 12) -> str | None:
    if not fp:
        return None
    return fp if len(fp) <= n else fp[:n]


def _pair_key(path: str) -> tuple[str, str]:
    d = os.path.dirname(path) or ""
    stem = os.path.splitext(os.path.basename(path))[0]
    return (d.lower(), stem.lower())


def _media_badge(path: str, sidecar: str | None) -> str:
    if sidecar and is_raw(sidecar):
        return "RAW+JPG"
    if is_raw(path):
        return "RAW"
    ext = os.path.splitext(path)[1].lower()
    if ext in {".jpg", ".jpeg"}:
        return "JPG"
    if ext in {".heic", ".heif"}:
        return "HEIC"
    if is_video(path):
        return ext.lstrip(".").upper() or "VIDEO"
    return ext.lstrip(".").upper() or "FILE"


def _member_kind(row: dict) -> str:
    if row.get("status") == "exact_dup":
        return "exact"
    if row.get("dup_of") is not None:
        return "near"
    return "keep"


def _suggested_keep_id(members: list[dict], group_kind: str) -> int:
    """Exact → L0 Leader rule; near → highest local_score then L0 tie-break."""
    if group_kind == "exact" or all(m.get("status") == "exact_dup" or m.get("dup_of") is None for m in members):
        # Prefer pipeline leader (dup_of IS NULL) when present among exact cluster
        leaders = [m for m in members if m.get("dup_of") is None]
        pool = leaders or members
        if group_kind == "exact" or any(m.get("status") == "exact_dup" for m in members):
            return min(pool, key=_leader_key)["id"]
    # Near: highest local_score (pipeline keep), tie-break L0
    def near_key(m):
        score = m.get("local_score")
        if score is None:
            score = m.get("tech_score")
        if score is None:
            score = -1.0
        lk = _leader_key(m)
        return (-float(score), lk)

    return min(members, key=near_key)["id"]


def _group_kinds(members: list[dict]) -> set[str]:
    kinds: set[str] = set()
    fps = {m.get("fp") for m in members if m.get("fp")}
    if any(m.get("status") == "exact_dup" for m in members) or (len(members) >= 2 and len(fps) == 1 and fps):
        kinds.add("exact")
    if any(m.get("status") != "exact_dup" and m.get("dup_of") is not None for m in members):
        kinds.add("near")
    # Multiple prepped in same grp with different fp → near even if no dup_of yet
    prepped = [m for m in members if m.get("status") == "prepped"]
    if len(prepped) >= 2 and len({m.get("fp") for m in prepped}) > 1:
        kinds.add("near")
    if not kinds and len(members) >= 2:
        kinds.add("near" if len(fps) != 1 else "exact")
    return kinds


def _build_groups(
    photos: list[dict],
    cfg: dict | None,
    include_quarantined: bool,
) -> dict[int, list[dict]]:
    by_id = {p["id"]: p for p in photos}
    groups: dict[int, list[dict]] = defaultdict(list)
    seen: dict[int, set[int]] = defaultdict(set)

    def add(gid: int, p: dict) -> None:
        if not include_quarantined and p.get("quarantined_at"):
            return
        if p["id"] in seen[gid]:
            return
        seen[gid].add(p["id"])
        groups[gid].append(p)

    for p in photos:
        if not include_quarantined and p.get("quarantined_at"):
            continue
        if p.get("grp") is not None:
            add(int(p["grp"]), p)
        elif p.get("status") == "exact_dup" and p.get("dup_of") is not None:
            add(int(p["dup_of"]), p)

    # Attach leaders referenced as group keys / dup_of targets
    for gid in list(groups.keys()):
        leader = by_id.get(gid)
        if leader:
            add(gid, leader)
        for m in list(groups[gid]):
            if m.get("dup_of") and m["dup_of"] in by_id:
                add(gid, by_id[m["dup_of"]])

    # Exact same-fp clusters where leader has no grp yet
    by_fp: dict[str, list[dict]] = defaultdict(list)
    for p in photos:
        if not include_quarantined and p.get("quarantined_at"):
            continue
        if p.get("fp"):
            by_fp[p["fp"]].append(p)
    for fp, members in by_fp.items():
        if len(members) < 2:
            continue
        if not any(m.get("status") == "exact_dup" for m in members):
            continue
        leader = min(members, key=_leader_key)
        gid = leader["id"]
        # Skip if already covered under another grp key with same membership
        if gid in groups and len(groups[gid]) >= len(members):
            continue
        for m in members:
            add(gid, m)

    return {gid: ms for gid, ms in groups.items() if len(ms) >= 2}


def _live_pair_flags(photos: list[dict], cfg: dict | None) -> dict[int, bool]:
    """True when another media-pool file shares dir+stem and |ts| within LIVE_PAIR_SEC."""
    by_pair: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for p in photos:
        by_pair[_pair_key(p["path"])].append(p)
    out: dict[int, bool] = {p["id"]: False for p in photos}
    for _key, members in by_pair.items():
        if len(members) < 2:
            continue
        for a in members:
            ka = media_kind(a["path"], cfg)
            ta = a.get("ts") if a.get("ts") is not None else a.get("mtime")
            if ta is None:
                continue
            for b in members:
                if a["id"] == b["id"]:
                    continue
                if media_kind(b["path"], cfg) == ka:
                    continue
                tb = b.get("ts") if b.get("ts") is not None else b.get("mtime")
                if tb is None:
                    continue
                if abs(float(ta) - float(tb)) <= LIVE_PAIR_SEC:
                    out[a["id"]] = True
                    break
    return out


def _serialize_member(m: dict, suggested_keep_id: int, live: bool) -> dict[str, Any]:
    action = m.get("dup_action")
    if action not in ("keep", "delete", None):
        action = None
    return {
        "id": m["id"],
        "path": m["path"],
        "size": m.get("size"),
        "mtime": m.get("mtime"),
        "ts": m.get("ts"),
        "width": m.get("width"),
        "height": m.get("height"),
        "local_score": m.get("local_score"),
        "vlm_score": m.get("vlm_score"),
        "aesthetic": m.get("aesthetic"),
        "tech_score": m.get("tech_score"),
        "status": m.get("status"),
        "fp": m.get("fp"),
        "fp_short": _fp_short(m.get("fp")),
        "dup_of": m.get("dup_of"),
        "grp": m.get("grp"),
        "dup_action": action,
        "sidecar": m.get("sidecar"),
        "badge": _media_badge(m["path"], m.get("sidecar")),
        "member_kind": _member_kind(m),
        "media": media_kind(m["path"]),
        "suggested_keep": m["id"] == suggested_keep_id,
        "has_live_pair": live,
        "quarantined_at": m.get("quarantined_at"),
    }


def _group_media(members: list[dict], cfg: dict | None) -> str:
    kinds = {media_kind(m["path"], cfg) for m in members}
    if kinds == {"photo"}:
        return "photo"
    if kinds == {"video"}:
        return "video"
    return "mixed"


def _primary_kind(kinds: set[str]) -> str:
    if kinds == {"exact"}:
        return "exact"
    if kinds == {"near"}:
        return "near"
    if "exact" in kinds and "near" in kinds:
        return "mixed"
    return next(iter(kinds), "near")


def selection_version(conn: sqlite3.Connection, bid: int) -> int:
    row = conn.execute("SELECT dup_selection_version FROM batches WHERE id=?", (bid,)).fetchone()
    if not row:
        raise SelectionError(f"batch {bid} not found")
    return int(row["dup_selection_version"] or 0)


def bump_selection_version(conn: sqlite3.Connection, bid: int) -> int:
    conn.execute(
        "UPDATE batches SET dup_selection_version=COALESCE(dup_selection_version,0)+1 WHERE id=?",
        (bid,),
    )
    return selection_version(conn, bid)


def list_duplicate_groups(
    conn: sqlite3.Connection,
    bid: int,
    *,
    kind: str = "all",
    media: str = "all",
    min_size: int = 2,
    include_quarantined: bool = False,
    cfg: dict | None = None,
    limit: int = 500,
) -> dict[str, Any]:
    kind = (kind or "all").lower()
    media = (media or "all").lower()
    min_size = max(2, int(min_size or 2))
    if kind not in ("exact", "near", "all"):
        raise SelectionError("kind must be exact|near|all")
    if media not in ("photo", "video", "all"):
        raise SelectionError("media must be photo|video|all")

    cols = ", ".join(MEMBER_COLS)
    photos = [_row_dict(r) for r in conn.execute(
        f"SELECT {cols} FROM photos WHERE batch_id=?", (bid,)
    )]
    live = _live_pair_flags(photos, cfg)
    raw_groups = _build_groups(photos, cfg, include_quarantined)

    out = []
    for gid, members in raw_groups.items():
        if len(members) < min_size:
            continue
        g_kinds = _group_kinds(members)
        if kind != "all" and kind not in g_kinds:
            continue
        g_media = _group_media(members, cfg)
        if media != "all":
            if g_media == "mixed":
                # Keep if any member matches requested pool
                if not any(media_kind(m["path"], cfg) == media for m in members):
                    continue
                # Filter members to requested pool for display size? Plan: media filter separates
                # photo/video — list groups belonging to that pool. Mixed rare; require majority.
                members = [m for m in members if media_kind(m["path"], cfg) == media]
                if len(members) < min_size:
                    continue
                g_media = media
            elif g_media != media:
                continue
        primary = _primary_kind(g_kinds)
        suggested = _suggested_keep_id(members, "exact" if primary == "exact" else "near")
        total_size = sum(int(m.get("size") or 0) for m in members)
        delete_n = sum(1 for m in members if m.get("dup_action") == "delete")
        keep_n = sum(1 for m in members if m.get("dup_action") == "keep")
        ser = [_serialize_member(m, suggested, live.get(m["id"], False)) for m in members]
        ser.sort(key=lambda x: (0 if x["suggested_keep"] else 1, x["path"] or ""))
        out.append({
            "grp": gid,
            "kind": primary,
            "kinds": sorted(g_kinds),
            "media": g_media,
            "size": len(members),
            "total_bytes": total_size,
            "suggested_keep_id": suggested,
            "delete_marked": delete_n,
            "keep_marked": keep_n,
            "has_live_pair": any(live.get(m["id"], False) for m in members),
            "members": ser,  # list endpoint includes members for UI grid; capped via limit on groups
        })

    # Sort: larger groups first, then total bytes
    out.sort(key=lambda g: (-g["size"], -g["total_bytes"], g["grp"]))
    truncated = len(out) > limit
    out = out[:limit]
    return {
        "batch_id": bid,
        "dup_selection_version": selection_version(conn, bid) if conn.execute(
            "SELECT 1 FROM batches WHERE id=?", (bid,)
        ).fetchone() else 0,
        "count": len(out),
        "truncated": truncated,
        "groups": out,
    }


def get_duplicate_group(
    conn: sqlite3.Connection,
    bid: int,
    grp: int,
    *,
    include_quarantined: bool = False,
    cfg: dict | None = None,
) -> dict[str, Any]:
    data = list_duplicate_groups(
        conn, bid, kind="all", media="all", min_size=2,
        include_quarantined=include_quarantined, cfg=cfg, limit=10000,
    )
    for g in data["groups"]:
        if g["grp"] == grp:
            return {
                "batch_id": bid,
                "dup_selection_version": data["dup_selection_version"],
                "group": g,
            }
    raise SelectionError(f"duplicate group {grp} not found in batch {bid}")


def _groups_index(conn, bid, cfg, include_quarantined=False) -> dict[int, list[dict]]:
    cols = ", ".join(MEMBER_COLS)
    photos = [_row_dict(r) for r in conn.execute(
        f"SELECT {cols} FROM photos WHERE batch_id=?", (bid,)
    )]
    return _build_groups(photos, cfg, include_quarantined)


def _validate_keep_one(
    members: list[dict],
    actions: dict[int, str | None],
) -> None:
    """Refuse a group with zero keep when any member is delete."""
    resolved = {}
    for m in members:
        a = actions.get(m["id"], m.get("dup_action"))
        resolved[m["id"]] = a
    deletes = [i for i, a in resolved.items() if a == "delete"]
    if not deletes:
        return
    keeps = [i for i, a in resolved.items() if a == "keep"]
    # Implicit keep: members without delete and without explicit keep still count as keep
    implicit = [m["id"] for m in members if resolved.get(m["id"]) not in ("delete",)]
    if not keeps and not implicit:
        raise SelectionError("require_keep_one: group would have zero keep")
    if keeps:
        return
    # Only deletes + nulls: nulls count as keep
    if not implicit:
        raise SelectionError("require_keep_one: cannot mark all members delete")


def set_selection(
    conn: sqlite3.Connection,
    bid: int,
    items: list[dict],
    *,
    cfg: dict | None = None,
) -> dict[str, Any]:
    if not conn.execute("SELECT 1 FROM batches WHERE id=?", (bid,)).fetchone():
        raise SelectionError(f"batch {bid} not found")
    actions: dict[int, str | None] = {}
    for it in items:
        pid = int(it["id"])
        action = it.get("action")
        if action not in ("keep", "delete", None, ""):
            raise SelectionError("action must be keep|delete|null")
        if action == "":
            action = None
        row = conn.execute(
            "SELECT id, batch_id FROM photos WHERE id=?", (pid,)
        ).fetchone()
        if not row or row["batch_id"] != bid:
            raise SelectionError(f"photo {pid} not in batch {bid}")
        actions[pid] = action

    groups = _groups_index(conn, bid, cfg)
    # Validate per affected group using merged current+new actions
    by_id_group: dict[int, int] = {}
    for gid, members in groups.items():
        for m in members:
            by_id_group[m["id"]] = gid

    affected: dict[int, list[dict]] = defaultdict(list)
    for pid in actions:
        gid = by_id_group.get(pid)
        if gid is not None:
            affected[gid] = groups[gid]

    for gid, members in affected.items():
        # Merge DB state with pending
        merged = {m["id"]: m.get("dup_action") for m in members}
        merged.update(actions)
        _validate_keep_one(members, merged)

    with conn:
        for pid, action in actions.items():
            conn.execute("UPDATE photos SET dup_action=? WHERE id=?", (action, pid))
        ver = bump_selection_version(conn, bid)
    return {"ok": True, "dup_selection_version": ver, "updated": len(actions)}


def apply_l0_defaults(
    conn: sqlite3.Connection,
    bid: int,
    *,
    cfg: dict | None = None,
) -> dict[str, Any]:
    """Exact groups: keep L0 Leader (shortest path → earliest mtime → smallest id); mark others delete."""
    if not conn.execute("SELECT 1 FROM batches WHERE id=?", (bid,)).fetchone():
        raise SelectionError(f"batch {bid} not found")
    groups = _groups_index(conn, bid, cfg)
    updates: list[tuple[str, int]] = []
    n_groups = 0
    for _gid, members in groups.items():
        g_kinds = _group_kinds(members)
        if "exact" not in g_kinds:
            continue
        # Only apply to pure exact (same fp) members; leave near-only members untouched
        fps = {m.get("fp") for m in members if m.get("fp")}
        if len(fps) != 1:
            # Mixed: apply L0 only within same-fp exact subgroup
            by_fp: dict[str, list] = defaultdict(list)
            for m in members:
                if m.get("status") == "exact_dup" or (
                    m.get("fp") and any(
                        x.get("status") == "exact_dup" and x.get("fp") == m.get("fp") for x in members
                    )
                ):
                    if m.get("fp"):
                        by_fp[m["fp"]].append(m)
            for _fp, sub in by_fp.items():
                if len(sub) < 2:
                    continue
                leader = min(sub, key=_leader_key)
                n_groups += 1
                for m in sub:
                    updates.append(("keep" if m["id"] == leader["id"] else "delete", m["id"]))
            continue
        leader = min(members, key=_leader_key)
        n_groups += 1
        for m in members:
            # Skip near-only drops in mixed groups already handled; pure exact:
            if m.get("status") == "exact_dup" or m.get("dup_of") is None or m.get("fp") == leader.get("fp"):
                updates.append(("keep" if m["id"] == leader["id"] else "delete", m["id"]))

    with conn:
        for action, pid in updates:
            conn.execute("UPDATE photos SET dup_action=? WHERE id=?", (action, pid))
        ver = bump_selection_version(conn, bid) if updates else selection_version(conn, bid)
        if not updates:
            # Still bump so UI can detect apply was attempted? Plan: bump version on selection endpoints.
            ver = bump_selection_version(conn, bid)
    return {
        "ok": True,
        "dup_selection_version": ver,
        "groups_updated": n_groups,
        "rows_updated": len(updates),
    }


def clear_selection(
    conn: sqlite3.Connection,
    bid: int,
    *,
    clear_all: bool = False,
) -> dict[str, Any]:
    """Clear delete marks (default) or all dup_action. Enforces keep≥1 is N/A after clear."""
    if not conn.execute("SELECT 1 FROM batches WHERE id=?", (bid,)).fetchone():
        raise SelectionError(f"batch {bid} not found")
    with conn:
        if clear_all:
            cur = conn.execute(
                "UPDATE photos SET dup_action=NULL WHERE batch_id=? AND dup_action IS NOT NULL",
                (bid,),
            )
        else:
            cur = conn.execute(
                "UPDATE photos SET dup_action=NULL WHERE batch_id=? AND dup_action='delete'",
                (bid,),
            )
        n = cur.rowcount
        ver = bump_selection_version(conn, bid)
    return {"ok": True, "dup_selection_version": ver, "cleared": n}
