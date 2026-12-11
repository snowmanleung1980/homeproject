"""Find-duplicates Phase B/C: dry-run / quarantine commit / undo / audit.

Modes: same_share_quarantine | local_quarantine | script_only (permanent gated).
Never trusts os.access for SMB write probes — create→replace→delete temp files.
Phase C: GET audit filters, undo with undo_days + path-conflict rename.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import shutil
import sqlite3
import sys
import time
import uuid
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import cache
from . import db as dbm
from . import duplicates as dupm
from .config import (
    CONFIRM_TOKEN_TTL_SEC,
    DELETE_MODES,
    ROOT,
    _DELETE_DEFAULTS,
)

FREE_SPACE_ABS_EXTRA = 500 * 1024 * 1024  # 500 MiB
HMAC_SETTING_KEY = "delete_hmac_secret"


class DeleteError(ValueError):
    """Invalid delete request (HTTP 400)."""


# ---------- config helpers ----------

def _coerce_bool(v, default: bool = False) -> bool:
    if v is None:
        return default
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in ("1", "true", "yes", "on")


def _coerce_float(v, default: float) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def effective_delete_cfg(conn: sqlite3.Connection | None, cfg: dict) -> dict:
    """Merge config.yaml delete: with optional settings overrides (delete.* keys)."""
    base = dict(_DELETE_DEFAULTS)
    yaml_d = cfg.get("delete") if isinstance(cfg.get("delete"), dict) else {}
    base.update({k: v for k, v in yaml_d.items() if v is not None})
    if conn is not None:
        for key in _DELETE_DEFAULTS:
            raw = dbm.get_setting(conn, f"delete.{key}", None)
            if raw is None:
                continue
            if key in ("allow_permanent", "allow_near_dup_delete", "require_keep_one", "verify_full_hash"):
                base[key] = _coerce_bool(raw, bool(base[key]))
            elif key in ("free_space_buffer_ratio",):
                base[key] = _coerce_float(raw, float(base[key]))
            elif key in ("undo_days",):
                try:
                    base[key] = int(raw)
                except (TypeError, ValueError):
                    pass
            else:
                base[key] = raw
    mode = str(base.get("mode") or "same_share_quarantine")
    if mode not in DELETE_MODES:
        raise DeleteError(f"invalid delete.mode: {mode}")
    base["mode"] = mode
    base["allow_permanent"] = _coerce_bool(base.get("allow_permanent"), False)
    base["allow_near_dup_delete"] = _coerce_bool(base.get("allow_near_dup_delete"), False)
    base["require_keep_one"] = _coerce_bool(base.get("require_keep_one"), True)
    base["verify_full_hash"] = _coerce_bool(base.get("verify_full_hash"), True)
    base["free_space_buffer_ratio"] = _coerce_float(base.get("free_space_buffer_ratio"), 1.1)
    try:
        base["undo_days"] = int(base.get("undo_days") or 14)
    except (TypeError, ValueError):
        base["undo_days"] = 14
    base["quarantine_dir"] = str(base.get("quarantine_dir") or "")
    return base


def get_hmac_secret(conn: sqlite3.Connection, cfg: dict) -> bytes:
    """Stable local HMAC secret (settings table; create once)."""
    existing = dbm.get_setting(conn, HMAC_SETTING_KEY, None)
    if existing:
        return existing.encode("utf-8")
    secret = secrets.token_hex(32)
    dbm.set_setting(conn, HMAC_SETTING_KEY, secret)
    return secret.encode("utf-8")


# ---------- hashing / paths ----------

def full_file_hash(path: str, algo: str = "blake2b") -> str:
    """Full-file digest; returns '{algo}:{hex}'."""
    h = hashlib.blake2b(digest_size=32) if algo == "blake2b" else hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return f"{algo}:{h.hexdigest()}"


def expand_sidecar_paths(main_path: str, sidecar: str | None) -> list[str]:
    """Expand main + sidecar + sibling XMP paths that exist."""
    paths: list[str] = []
    seen: set[str] = set()

    def add(p: str | None) -> None:
        if not p:
            return
        ap = os.path.normpath(p)
        key = ap.lower()
        if key in seen:
            return
        if os.path.isfile(ap):
            seen.add(key)
            paths.append(ap)

    add(main_path)
    add(sidecar)
    stem_main = os.path.splitext(main_path)[0]
    for cand in (
        stem_main + ".xmp",
        stem_main + ".XMP",
        main_path + ".xmp",
        main_path + ".XMP",
    ):
        add(cand)
    if sidecar:
        stem_side = os.path.splitext(sidecar)[0]
        for cand in (
            stem_side + ".xmp",
            stem_side + ".XMP",
            sidecar + ".xmp",
            sidecar + ".XMP",
        ):
            add(cand)
    return paths


def _volumes_equal(src: str, dest_dir: str) -> bool:
    """True when os.replace can move without cross-device copy."""
    try:
        os.makedirs(dest_dir, exist_ok=True)
        sdev = os.stat(src).st_dev
        ddev = os.stat(dest_dir).st_dev
        return sdev == ddev
    except OSError:
        # Fall back to drive letter / UNC share comparison
        sa, sb = os.path.abspath(src), os.path.abspath(dest_dir)
        if sa.startswith("\\\\") or sb.startswith("\\\\"):
            def unc_root(p: str) -> str:
                parts = p.replace("/", "\\").split("\\")
                # ['', '', host, share, ...]
                if len(parts) >= 4 and parts[0] == "" and parts[1] == "":
                    return "\\\\" + parts[2] + "\\" + parts[3]
                return os.path.splitdrive(p)[0]
            return unc_root(sa).lower() == unc_root(sb).lower()
        return os.path.splitdrive(sa)[0].lower() == os.path.splitdrive(sb)[0].lower()


def free_space_bytes(path: str) -> int:
    usage = shutil.disk_usage(path if os.path.exists(path) else os.path.dirname(path) or path)
    return int(usage.free)


def free_space_ok(dest_dir: str, estimated: int, ratio: float) -> tuple[bool, int, int]:
    """Require free >= max(estimated*ratio, estimated+500MB). Returns (ok, free, need)."""
    need = max(int(estimated * ratio), int(estimated) + FREE_SPACE_ABS_EXTRA)
    try:
        os.makedirs(dest_dir, exist_ok=True)
        free = free_space_bytes(dest_dir)
    except OSError:
        return False, 0, need
    return free >= need, free, need


def write_probe(quarantine_dir: str) -> dict[str, Any]:
    """Real create → os.replace → delete in quarantine dir (not os.access)."""
    result = {"ok": False, "path": quarantine_dir, "error": None}
    try:
        os.makedirs(quarantine_dir, exist_ok=True)
        name = f".pp_probe_{uuid.uuid4().hex}"
        src = os.path.join(quarantine_dir, name + ".tmp")
        dst = os.path.join(quarantine_dir, name + ".moved")
        with open(src, "wb") as f:
            f.write(b"photo-picker-write-probe")
        os.replace(src, dst)
        os.remove(dst)
        result["ok"] = True
    except OSError as e:
        result["error"] = f"{type(e).__name__}: {e}"
    return result


def resolve_quarantine_dir(
    mode: str,
    configured: str,
    cfg: dict,
    batch_folders: list[str],
    sample_src: str | None = None,
) -> str:
    """Resolve effective quarantine directory for mode."""
    if mode == "script_only":
        # Scripts land under cache; no media quarantine dir required
        d = configured or os.path.join(cfg["cache_dir"], "delete_scripts")
        return d
    if mode == "local_quarantine":
        if configured:
            return configured
        return str(ROOT / "data" / "quarantine")
    if mode == "same_share_quarantine":
        if configured:
            return configured
        # Prefer batch folder that prefixes sample_src; else first folder
        folders = [os.path.normpath(f) for f in (batch_folders or []) if f]
        if sample_src:
            src_n = os.path.normpath(sample_src)
            matches = [f for f in folders if src_n.lower().startswith(f.lower().rstrip("\\/") + os.sep)
                       or src_n.lower().startswith(f.lower())]
            if matches:
                root = max(matches, key=len)
                return os.path.join(root, ".photo_picker_quarantine")
        if folders:
            return os.path.join(folders[0], ".photo_picker_quarantine")
        if sample_src:
            drive = os.path.splitdrive(os.path.abspath(sample_src))[0]
            if drive:
                return os.path.join(drive + os.sep, ".photo_picker_quarantine")
        raise DeleteError("same_share_quarantine: cannot resolve share root; set delete.quarantine_dir")
    if mode == "permanent":
        return configured or ""
    raise DeleteError(f"unsupported mode: {mode}")


def quarantine_file_path(quarantine_dir: str, batch_id: int, audit_id: int, orig_filename: str) -> str:
    safe = os.path.basename(orig_filename) or "file"
    safe = safe.replace("\x00", "_")
    return os.path.join(quarantine_dir, str(batch_id), f"{audit_id}_{safe}")


# ---------- confirm_token ----------

def mint_confirm_token(
    secret: bytes,
    bid: int,
    version: int,
    mode: str,
    quarantine_dir: str,
    ttl_sec: int = CONFIRM_TOKEN_TTL_SEC,
) -> tuple[str, int]:
    exp = int(time.time()) + int(ttl_sec)
    payload = f"{bid}|{version}|{mode}|{quarantine_dir}|{exp}"
    sig = hmac.new(secret, payload.encode("utf-8"), hashlib.sha256).hexdigest()
    token = f"{payload}|{sig}"
    return token, exp


def verify_confirm_token(
    secret: bytes,
    token: str,
    bid: int,
    version: int,
    mode: str,
    quarantine_dir: str,
) -> None:
    if not token or "|" not in token:
        raise DeleteError("invalid confirm_token")
    parts = token.rsplit("|", 1)
    if len(parts) != 2:
        raise DeleteError("invalid confirm_token")
    payload, sig = parts
    expect = hmac.new(secret, payload.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expect, sig):
        raise DeleteError("confirm_token signature mismatch")
    try:
        t_bid, t_ver, t_mode, t_qdir, t_exp = payload.split("|", 4)
        t_bid_i, t_ver_i, t_exp_i = int(t_bid), int(t_ver), int(t_exp)
    except (ValueError, TypeError) as e:
        raise DeleteError("confirm_token payload invalid") from e
    if t_bid_i != bid:
        raise DeleteError("confirm_token batch mismatch")
    if t_ver_i != version:
        raise DeleteError("confirm_token stale: dup_selection_version mismatch")
    if t_mode != mode:
        raise DeleteError("confirm_token mode mismatch — re-run dry-run")
    if t_qdir != quarantine_dir:
        raise DeleteError("confirm_token quarantine_dir mismatch — re-run dry-run")
    if int(time.time()) > t_exp_i:
        raise DeleteError("confirm_token expired — re-run dry-run")


# ---------- selection planning ----------

def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _batch_folders(conn: sqlite3.Connection, bid: int) -> list[str]:
    row = conn.execute("SELECT folders FROM batches WHERE id=?", (bid,)).fetchone()
    if not row:
        raise DeleteError(f"batch {bid} not found")
    try:
        folders = json.loads(row["folders"] or "[]")
    except json.JSONDecodeError:
        folders = []
    return [str(f) for f in folders]


def _group_kind_for_members(members: list[dict]) -> str:
    kinds = dupm._group_kinds(members)
    if "exact" in kinds and "near" not in kinds:
        return "exact"
    if "near" in kinds and "exact" not in kinds:
        return "near"
    if "exact" in kinds:
        return "exact"  # prefer exact hash path when mixed cluster has exact members
    return "near"


def plan_deletes(
    conn: sqlite3.Connection,
    bid: int,
    cfg: dict,
    dcfg: dict,
) -> dict[str, Any]:
    """Build delete plan from DB dup_action. Raises DeleteError on policy violations."""
    if not conn.execute("SELECT 1 FROM batches WHERE id=?", (bid,)).fetchone():
        raise DeleteError(f"batch {bid} not found")

    mode = dcfg["mode"]
    if mode == "permanent" and not dcfg["allow_permanent"]:
        raise DeleteError("permanent delete disabled (allow_permanent=false)")

    cols = ", ".join(dupm.MEMBER_COLS)
    photos = [dict(r) for r in conn.execute(
        f"SELECT {cols} FROM photos WHERE batch_id=? AND quarantined_at IS NULL", (bid,)
    )]
    by_id = {p["id"]: p for p in photos}
    groups = dupm._build_groups(photos, cfg, include_quarantined=False)

    # Collect delete-marked photos and map to groups
    delete_ids = [p["id"] for p in photos if p.get("dup_action") == "delete"]
    if not delete_ids:
        raise DeleteError("no photos marked dup_action=delete")

    # Per-group validation
    warnings: list[dict] = []
    planned_groups: list[dict] = []

    id_to_gid: dict[int, int] = {}
    for gid, members in groups.items():
        for m in members:
            id_to_gid[m["id"]] = gid

    affected_gids = sorted({id_to_gid[i] for i in delete_ids if i in id_to_gid})
    # Orphans marked delete but not in a dup group ≥2
    orphan_deletes = [i for i in delete_ids if i not in id_to_gid]
    if orphan_deletes:
        raise DeleteError(f"delete marks outside duplicate groups: {orphan_deletes}")

    for gid in affected_gids:
        members = groups[gid]
        actions = {m["id"]: m.get("dup_action") for m in members}
        deletes = [m for m in members if actions.get(m["id"]) == "delete"]
        if not deletes:
            continue
        keeps = [m for m in members if actions.get(m["id"]) == "keep"]
        implicit = [m for m in members if actions.get(m["id"]) != "delete"]
        if dcfg["require_keep_one"] and not keeps and not implicit:
            raise DeleteError(f"require_keep_one: group {gid} would have zero keep")
        if dcfg["require_keep_one"] and len(deletes) >= len(members):
            raise DeleteError(f"require_keep_one: cannot delete entire group {gid}")

        gkind = _group_kind_for_members(members)
        # Near gate: near groups (and near-kind members) only when allow_near_dup_delete
        if not dcfg["allow_near_dup_delete"]:
            if gkind == "near":
                raise DeleteError("near-dup delete blocked (allow_near_dup_delete=false)")
            near_marked = [
                m for m in deletes
                if m.get("status") != "exact_dup"
                and m.get("dup_of") is not None
                and gkind != "exact"
            ]
            if near_marked:
                raise DeleteError("near-dup delete blocked (allow_near_dup_delete=false)")

        # Hash verify for exact groups
        hash_status = "skipped"
        hash_details: list[dict] = []
        abort_group = False
        if gkind == "exact" and dcfg["verify_full_hash"]:
            keep_pool = keeps or implicit
            # Reference: prefer explicit keep, else any non-delete
            refs = keep_pool
            # Same-size candidates among deletes vs keep sizes
            ref_by_size: dict[int, list[dict]] = defaultdict(list)
            for r in refs:
                sz = int(r.get("size") or 0)
                ref_by_size[sz].append(r)
            hash_status = "ok"
            for m in deletes:
                sz = int(m.get("size") or 0)
                refs_sz = ref_by_size.get(sz) or refs
                ref = refs_sz[0] if refs_sz else None
                entry = {"photo_id": m["id"], "path": m["path"], "status": "pending", "hash": None, "ref_id": None}
                if not ref:
                    entry["status"] = "no_ref"
                    hash_details.append(entry)
                    continue
                entry["ref_id"] = ref["id"]
                try:
                    if not os.path.isfile(m["path"]) or not os.path.isfile(ref["path"]):
                        entry["status"] = "missing"
                        hash_status = "mismatch"
                        abort_group = True
                    else:
                        h_del = full_file_hash(m["path"])
                        h_ref = full_file_hash(ref["path"])
                        entry["hash"] = h_del
                        entry["ref_hash"] = h_ref
                        if h_del != h_ref:
                            entry["status"] = "mismatch"
                            hash_status = "mismatch"
                            abort_group = True
                            warnings.append({
                                "code": "hash_mismatch_demote_near",
                                "grp": gid,
                                "photo_id": m["id"],
                                "message": "exact group full-hash mismatch — demote to near warning; abort this group",
                            })
                        else:
                            entry["status"] = "ok"
                except OSError as e:
                    entry["status"] = "error"
                    entry["error"] = str(e)
                    hash_status = "mismatch"
                    abort_group = True
                hash_details.append(entry)

        if abort_group:
            planned_groups.append({
                "grp": gid,
                "kind": gkind,
                "aborted": True,
                "hash_status": hash_status,
                "hash_details": hash_details,
                "members_delete": [m["id"] for m in deletes],
                "paths": [],
                "bytes": 0,
            })
            continue

        # Expand paths (sidecar cascade)
        path_items: list[dict] = []
        total_bytes = 0
        for m in deletes:
            expanded = expand_sidecar_paths(m["path"], m.get("sidecar"))
            if not expanded:
                expanded = [m["path"]]
            for p in expanded:
                try:
                    sz = os.path.getsize(p) if os.path.isfile(p) else int(m.get("size") or 0)
                except OSError:
                    sz = int(m.get("size") or 0)
                total_bytes += sz
                role = "main" if os.path.normcase(p) == os.path.normcase(m["path"]) else (
                    "sidecar" if m.get("sidecar") and os.path.normcase(p) == os.path.normcase(m["sidecar"])
                    else "xmp"
                )
                path_items.append({
                    "photo_id": m["id"],
                    "src_path": p,
                    "file_size": sz,
                    "role": role,
                    "dup_kind": gkind,
                })

        # Leader promote preview
        leaders_deleted = [m for m in deletes if m.get("dup_of") is None]
        promote = None
        if leaders_deleted:
            keep_candidates = keeps or [m for m in implicit if m["id"] not in {d["id"] for d in deletes}]
            if keep_candidates:
                # Prefer explicit keep; else highest local_score / L0 key
                promote = min(
                    keep_candidates,
                    key=lambda x: (
                        0 if x.get("dup_action") == "keep" else 1,
                        -(x.get("local_score") or 0),
                        len(x.get("path") or ""),
                        x.get("mtime") or 0,
                        x["id"],
                    ),
                )
                promote = {"new_leader_id": promote["id"], "old_leader_ids": [m["id"] for m in leaders_deleted]}

        planned_groups.append({
            "grp": gid,
            "kind": gkind,
            "aborted": False,
            "hash_status": hash_status,
            "hash_details": hash_details,
            "members_delete": [m["id"] for m in deletes],
            "paths": path_items,
            "bytes": total_bytes,
            "promote": promote,
        })

    active = [g for g in planned_groups if not g["aborted"]]
    all_paths = [p for g in active for p in g["paths"]]
    total_bytes = sum(p["file_size"] for p in all_paths)
    photo_ids = sorted({p["photo_id"] for p in all_paths})

    return {
        "batch_id": bid,
        "dup_selection_version": dupm.selection_version(conn, bid),
        "groups": planned_groups,
        "paths": all_paths,
        "photo_ids": photo_ids,
        "file_count": len(all_paths),
        "total_bytes": total_bytes,
        "warnings": warnings,
        "by_id": by_id,
        "groups_index": groups,
    }


# ---------- move helpers ----------

def _move_one(src: str, dest: str) -> None:
    """Same volume: os.replace; cross-volume: copy → verify size+hash → delete source."""
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    if _volumes_equal(src, os.path.dirname(dest) or dest):
        os.replace(src, dest)
        return
    shutil.copy2(src, dest)
    if os.path.getsize(src) != os.path.getsize(dest):
        try:
            os.remove(dest)
        except OSError:
            pass
        raise OSError(f"cross-volume size mismatch: {src}")
    if full_file_hash(src) != full_file_hash(dest):
        try:
            os.remove(dest)
        except OSError:
            pass
        raise OSError(f"cross-volume hash mismatch: {src}")
    os.remove(src)


def _rollback_moves(moved: list[tuple[str, str]]) -> list[str]:
    """Best-effort restore src from dest. Returns list of failures."""
    errors = []
    for src, dest in reversed(moved):
        try:
            if os.path.exists(dest) and not os.path.exists(src):
                os.makedirs(os.path.dirname(src) or ".", exist_ok=True)
                if _volumes_equal(dest, os.path.dirname(src) or src):
                    os.replace(dest, src)
                else:
                    shutil.copy2(dest, src)
                    os.remove(dest)
            elif os.path.exists(dest) and os.path.exists(src):
                # Both exist — leave dest; report
                errors.append(f"both exist: {src}")
        except OSError as e:
            errors.append(f"{src}: {e}")
    return errors


def _promote_leader(
    conn: sqlite3.Connection,
    cfg: dict,
    bid: int,
    old_leader_id: int,
    new_leader_id: int,
    member_ids: list[int],
) -> None:
    """Promote keep Follower; re-point remaining dup_of; thumb copy/hardlink if id-keyed."""
    old = conn.execute("SELECT * FROM photos WHERE id=?", (old_leader_id,)).fetchone()
    new = conn.execute("SELECT * FROM photos WHERE id=?", (new_leader_id,)).fetchone()
    if not old or not new:
        return
    # New leader clears dup_of; inherit sensible status
    new_status = new["status"]
    if new_status == "exact_dup":
        new_status = "scanned" if new["fp"] else "scanned"
        # If it has analysis cols, prefer prepped
        if new["local_score"] is not None or new["tech_score"] is not None:
            new_status = "prepped"
    conn.execute(
        "UPDATE photos SET dup_of=NULL, status=?, grp=? WHERE id=?",
        (new_status, new_leader_id, new_leader_id),
    )
    for mid in member_ids:
        if mid in (old_leader_id, new_leader_id):
            continue
        row = conn.execute("SELECT dup_of, status FROM photos WHERE id=?", (mid,)).fetchone()
        if not row:
            continue
        if row["dup_of"] == old_leader_id or row["dup_of"] is None:
            conn.execute(
                "UPDATE photos SET dup_of=?, grp=? WHERE id=?",
                (new_leader_id, new_leader_id, mid),
            )
    # Thumb: only when keyed by photo.id (no fp on old leader thumb path)
    old_fp = old["fp"]
    # Id-keyed thumbs exist when fp was NULL at thumb creation
    id_thumb = cache.thumb_path(cfg, None, old_leader_id)
    new_id_thumb = cache.thumb_path(cfg, None, new_leader_id)
    if os.path.isfile(id_thumb) and not old_fp:
        try:
            os.makedirs(os.path.dirname(new_id_thumb), exist_ok=True)
            if not os.path.exists(new_id_thumb):
                try:
                    os.link(id_thumb, new_id_thumb)
                except OSError:
                    shutil.copy2(id_thumb, new_id_thumb)
        except OSError:
            pass
    # fp-keyed thumbs need no move


def _invalidate_files(conn: sqlite3.Connection, paths: list[str]) -> None:
    for p in paths:
        conn.execute("DELETE FROM files WHERE path=?", (p,))


# ---------- dry-run / commit ----------

def dry_run(
    conn: sqlite3.Connection,
    bid: int,
    cfg: dict,
    *,
    mode_override: str | None = None,
    quarantine_dir_override: str | None = None,
) -> dict[str, Any]:
    dcfg = effective_delete_cfg(conn, cfg)
    if mode_override:
        if mode_override not in DELETE_MODES:
            raise DeleteError(f"invalid mode: {mode_override}")
        dcfg = {**dcfg, "mode": mode_override}
    if quarantine_dir_override is not None:
        dcfg = {**dcfg, "quarantine_dir": quarantine_dir_override}

    plan = plan_deletes(conn, bid, cfg, dcfg)
    folders = _batch_folders(conn, bid)
    sample = plan["paths"][0]["src_path"] if plan["paths"] else (folders[0] if folders else None)
    qdir = resolve_quarantine_dir(dcfg["mode"], dcfg["quarantine_dir"], cfg, folders, sample)

    probe = {"ok": True, "path": qdir, "error": None, "skipped": False}
    free_info = {"ok": True, "free": None, "need": None, "skipped": False}

    if dcfg["mode"] in ("same_share_quarantine", "local_quarantine"):
        probe = write_probe(qdir)
        if not probe["ok"]:
            plan["warnings"].append({
                "code": "write_probe_failed",
                "message": "quarantine write probe failed — switch to local_quarantine or script_only",
                "error": probe.get("error"),
            })
        # Cross-volume free space for any path not same volume
        cross_bytes = 0
        for p in plan["paths"]:
            if not _volumes_equal(p["src_path"], qdir):
                cross_bytes += p["file_size"]
        if cross_bytes > 0:
            ok, free, need = free_space_ok(qdir, cross_bytes, float(dcfg["free_space_buffer_ratio"]))
            free_info = {"ok": ok, "free": free, "need": need, "cross_bytes": cross_bytes, "skipped": False}
            if not ok:
                plan["warnings"].append({
                    "code": "insufficient_free_space",
                    "message": f"need {need} bytes free for cross-volume copy, have {free}",
                })
        else:
            free_info["skipped"] = True
    else:
        probe["skipped"] = True
        free_info["skipped"] = True

    secret = get_hmac_secret(conn, cfg)
    token, exp = mint_confirm_token(
        secret, bid, plan["dup_selection_version"], dcfg["mode"], qdir,
    )

    aborted = [g for g in plan["groups"] if g.get("aborted")]
    return {
        "ok": True,
        "batch_id": bid,
        "dup_selection_version": plan["dup_selection_version"],
        "mode": dcfg["mode"],
        "quarantine_dir": qdir,
        "file_count": plan["file_count"],
        "total_bytes": plan["total_bytes"],
        "photo_ids": plan["photo_ids"],
        "paths": [
            {k: p[k] for k in ("photo_id", "src_path", "file_size", "role", "dup_kind")}
            for p in plan["paths"]
        ],
        "groups": [
            {
                "grp": g["grp"],
                "kind": g["kind"],
                "aborted": g["aborted"],
                "hash_status": g["hash_status"],
                "hash_details": g.get("hash_details") or [],
                "members_delete": g["members_delete"],
                "file_count": len(g["paths"]),
                "bytes": g["bytes"],
                "promote": g.get("promote"),
            }
            for g in plan["groups"]
        ],
        "warnings": plan["warnings"],
        "write_probe": probe,
        "free_space": free_info,
        "confirm_token": token,
        "confirm_expires_at": exp,
        "aborted_groups": len(aborted),
        "can_commit": bool(
            plan["file_count"] > 0
            and probe.get("ok", True)
            and free_info.get("ok", True)
            and (dcfg["mode"] != "permanent" or dcfg["allow_permanent"])
        ),
    }


def _generate_script(
    paths: list[dict],
    quarantine_dir: str,
    batch_id: int,
    audit_rows: list[dict],
) -> str:
    """PowerShell on Windows, POSIX sh otherwise. Returns script text."""
    lines = []
    if sys.platform == "win32":
        lines.append("# photo-picker script_only quarantine moves")
        lines.append("$ErrorActionPreference = 'Stop'")
        q = quarantine_dir.replace("'", "''")
        lines.append(f"New-Item -ItemType Directory -Force -Path '{q}\\{batch_id}' | Out-Null")
        for row in audit_rows:
            src = row["src_path"].replace("'", "''")
            dest = (row["quarantine_path"] or "").replace("'", "''")
            lines.append(f"New-Item -ItemType Directory -Force -Path (Split-Path -Parent '{dest}') | Out-Null")
            lines.append(f"Move-Item -LiteralPath '{src}' -Destination '{dest}'")
    else:
        lines.append("#!/bin/sh")
        lines.append("set -e")
        lines.append(f'mkdir -p "{quarantine_dir}/{batch_id}"')
        for row in audit_rows:
            src = row["src_path"].replace('"', '\\"')
            dest = (row["quarantine_path"] or "").replace('"', '\\"')
            lines.append(f'mkdir -p "$(dirname "{dest}")"')
            lines.append(f'mv "{src}" "{dest}"')
    return "\n".join(lines) + "\n"


def commit_delete(
    conn: sqlite3.Connection,
    bid: int,
    cfg: dict,
    confirm_token: str,
    *,
    job=None,
    runner=None,
    mode_override: str | None = None,
    quarantine_dir_override: str | None = None,
) -> dict[str, Any]:
    """Validate token and execute quarantine / script_only. Holds conceptual Job mutex via caller."""
    if job is not None and job.is_active():
        raise DeleteError("Job busy — refuse delete commit")
    if runner is not None and runner.is_active() and getattr(runner, "batch_id", None) == bid:
        raise DeleteError("batch Runner active — refuse delete commit")

    dcfg = effective_delete_cfg(conn, cfg)
    if mode_override:
        dcfg = {**dcfg, "mode": mode_override}
    if quarantine_dir_override is not None:
        dcfg = {**dcfg, "quarantine_dir": quarantine_dir_override}

    plan = plan_deletes(conn, bid, cfg, dcfg)
    folders = _batch_folders(conn, bid)
    sample = plan["paths"][0]["src_path"] if plan["paths"] else (folders[0] if folders else None)
    qdir = resolve_quarantine_dir(dcfg["mode"], dcfg["quarantine_dir"], cfg, folders, sample)

    secret = get_hmac_secret(conn, cfg)
    verify_confirm_token(
        secret, confirm_token, bid, plan["dup_selection_version"], dcfg["mode"], qdir,
    )

    if dcfg["mode"] == "permanent" and not dcfg["allow_permanent"]:
        raise DeleteError("permanent delete disabled")

    if not plan["paths"]:
        raise DeleteError("nothing to delete (all groups aborted or empty)")

    if dcfg["mode"] in ("same_share_quarantine", "local_quarantine"):
        probe = write_probe(qdir)
        if not probe["ok"]:
            raise DeleteError(
                f"write probe failed: {probe.get('error')}; use local_quarantine or script_only"
            )
        cross_bytes = sum(
            p["file_size"] for p in plan["paths"] if not _volumes_equal(p["src_path"], qdir)
        )
        if cross_bytes > 0:
            ok, free, need = free_space_ok(qdir, cross_bytes, float(dcfg["free_space_buffer_ratio"]))
            if not ok:
                raise DeleteError(f"insufficient free space: need {need}, have {free}")

    job_id = uuid.uuid4().hex
    created = _utc_now()
    mode = dcfg["mode"]

    # Pre-insert audit rows to obtain ids for quarantine naming
    audit_meta: list[dict] = []
    with conn:
        for p in plan["paths"]:
            cur = conn.execute(
                """INSERT INTO delete_audit(
                       job_id, batch_id, photo_id, dup_kind, mode, src_path,
                       quarantine_path, file_size, full_hash, action_status, error_msg, created_at
                   ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    job_id, bid, p["photo_id"], p["dup_kind"], mode, p["src_path"],
                    None, p["file_size"], None, "pending", None, created,
                ),
            )
            aid = cur.lastrowid
            qpath = None
            if mode != "permanent":
                qpath = quarantine_file_path(qdir, bid, aid, os.path.basename(p["src_path"]))
            conn.execute(
                "UPDATE delete_audit SET quarantine_path=? WHERE id=?",
                (qpath, aid),
            )
            audit_meta.append({
                "id": aid,
                "photo_id": p["photo_id"],
                "src_path": p["src_path"],
                "quarantine_path": qpath,
                "file_size": p["file_size"],
                "dup_kind": p["dup_kind"],
                "role": p["role"],
            })

    if mode == "script_only":
        script_text = _generate_script(plan["paths"], qdir, bid, audit_meta)
        script_dir = os.path.join(cfg["cache_dir"], "delete_scripts")
        os.makedirs(script_dir, exist_ok=True)
        script_path = os.path.join(
            script_dir,
            f"batch{bid}_{job_id}.{'ps1' if sys.platform == 'win32' else 'sh'}",
        )
        with open(script_path, "w", encoding="utf-8") as f:
            f.write(script_text)
        with conn:
            for row in audit_meta:
                h = None
                try:
                    if os.path.isfile(row["src_path"]):
                        h = full_file_hash(row["src_path"])
                except OSError:
                    pass
                conn.execute(
                    """UPDATE delete_audit SET action_status='script_generated', full_hash=?,
                       error_msg=? WHERE id=?""",
                    (h, script_path, row["id"]),
                )
        return {
            "ok": True,
            "job_id": job_id,
            "mode": mode,
            "script_path": script_path,
            "audit_ids": [r["id"] for r in audit_meta],
            "file_count": len(audit_meta),
            "action_status": "script_generated",
        }

    # Group moves by photo_id for cascade atomicity
    by_photo: dict[int, list[dict]] = defaultdict(list)
    for row in audit_meta:
        by_photo[row["photo_id"]].append(row)

    results: list[dict] = []
    success_photo_ids: set[int] = set()
    success_paths: list[str] = []
    partial_failed = False

    for photo_id, rows in by_photo.items():
        moved: list[tuple[str, str]] = []
        hashes: dict[int, str] = {}
        err = None
        try:
            for row in rows:
                src, dest = row["src_path"], row["quarantine_path"]
                if not dest:
                    raise OSError("missing quarantine_path")
                h = None
                if os.path.isfile(src):
                    h = full_file_hash(src)
                hashes[row["id"]] = h
                _move_one(src, dest)
                moved.append((src, dest))
        except OSError as e:
            err = f"{type(e).__name__}: {e}"
            rb_errs = _rollback_moves(moved)
            status = "failed"
            if moved and rb_errs:
                status = "partial_failed"
                partial_failed = True
                err = f"{err}; rollback incomplete: {'; '.join(rb_errs)}"
            elif moved and not rb_errs:
                status = "failed"  # rolled back cleanly
            with conn:
                for row in rows:
                    conn.execute(
                        """UPDATE delete_audit SET action_status=?, full_hash=?, error_msg=?
                           WHERE id=?""",
                        (status, hashes.get(row["id"]), err, row["id"]),
                    )
            results.append({"photo_id": photo_id, "status": status, "error": err})
            continue

        # Success for this photo's cascade
        success_photo_ids.add(photo_id)
        success_paths.extend(r["src_path"] for r in rows)
        with conn:
            for row in rows:
                conn.execute(
                    """UPDATE delete_audit SET action_status='quarantined', full_hash=?, error_msg=NULL
                       WHERE id=?""",
                    (hashes.get(row["id"]), row["id"]),
                )
        results.append({"photo_id": photo_id, "status": "quarantined", "error": None})

    # DB sync for successful photos: quarantined_at + files + promote
    if success_photo_ids:
        with conn:  # BEGIN IMMEDIATE
            now = _utc_now()
            for pid in success_photo_ids:
                conn.execute(
                    "UPDATE photos SET quarantined_at=?, dup_action=NULL WHERE id=?",
                    (now, pid),
                )
            _invalidate_files(conn, success_paths)

            # Leader promote for groups that deleted a leader
            for g in plan["groups"]:
                if g.get("aborted") or not g.get("promote"):
                    continue
                promo = g["promote"]
                new_id = promo["new_leader_id"]
                if new_id in success_photo_ids:
                    continue  # accidentally quarantined keep — skip
                for old_id in promo["old_leader_ids"]:
                    if old_id not in success_photo_ids:
                        continue
                    member_ids = []
                    for m in plan["groups_index"].get(g["grp"], []):
                        member_ids.append(m["id"])
                    _promote_leader(conn, cfg, bid, old_id, new_id, member_ids)

    return {
        "ok": True,
        "job_id": job_id,
        "mode": mode,
        "quarantine_dir": qdir,
        "audit_ids": [r["id"] for r in audit_meta],
        "file_count": len(audit_meta),
        "quarantined_photos": sorted(success_photo_ids),
        "results": results,
        "partial_failed": partial_failed,
        "action_status": (
            "partial_failed" if partial_failed
            else ("quarantined" if success_photo_ids else "failed")
        ),
    }


# ---------- Phase C: audit list / undo ----------

UNDOABLE_STATUSES = frozenset({"quarantined", "partial_failed"})


def _parse_audit_created_at(raw: str | None) -> datetime | None:
    if not raw:
        return None
    s = str(raw).strip()
    try:
        if s.endswith("Z"):
            return datetime.fromisoformat(s.replace("Z", "+00:00"))
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


def _undo_expired(created_at: str | None, undo_days: int, now: datetime | None = None) -> bool:
    """True when created_at is older than undo_days (UTC). Missing/unparseable → not expired."""
    if undo_days <= 0:
        return False
    created = _parse_audit_created_at(created_at)
    if created is None:
        return False
    now = now or datetime.now(timezone.utc)
    return (now - created).total_seconds() > float(undo_days) * 86400.0


def _conflict_restore_path(src: str, audit_id: int) -> str:
    """Occupied src_path → unique sibling with _restored + audit id + timestamp."""
    base, ext = os.path.splitext(src)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    candidate = f"{base}_restored_{audit_id}_{stamp}{ext}"
    n = 0
    while os.path.exists(candidate):
        n += 1
        candidate = f"{base}_restored_{audit_id}_{stamp}_{n}{ext}"
    return candidate


def list_audit(
    conn: sqlite3.Connection,
    *,
    batch_id: int | None = None,
    limit: int = 100,
    action_status: str | None = None,
) -> dict[str, Any]:
    """Recent delete_audit rows; optional batch_id and action_status filter."""
    limit = max(1, min(int(limit or 100), 500))
    clauses: list[str] = []
    args: list[Any] = []
    if batch_id is not None:
        clauses.append("batch_id=?")
        args.append(int(batch_id))
    statuses: list[str] = []
    if action_status:
        statuses = [s.strip() for s in str(action_status).split(",") if s.strip()]
        if len(statuses) == 1:
            clauses.append("action_status=?")
            args.append(statuses[0])
        elif statuses:
            placeholders = ",".join("?" * len(statuses))
            clauses.append(f"action_status IN ({placeholders})")
            args.extend(statuses)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    rows = conn.execute(
        f"SELECT * FROM delete_audit{where} ORDER BY id DESC LIMIT ?",
        (*args, limit),
    ).fetchall()
    return {
        "items": [dict(r) for r in rows],
        "count": len(rows),
        "limit": limit,
        "batch_id": batch_id,
        "action_status": statuses if statuses else None,
    }


def _resolve_undo_ids(
    conn: sqlite3.Connection,
    audit_ids: list[int] | None,
    job_id: str | None,
) -> list[int]:
    ids: list[int] = []
    seen: set[int] = set()
    if audit_ids:
        for raw in audit_ids:
            try:
                aid = int(raw)
            except (TypeError, ValueError):
                continue
            if aid in seen:
                continue
            seen.add(aid)
            ids.append(aid)
    if job_id:
        jid = str(job_id).strip()
        if jid:
            for r in conn.execute(
                "SELECT id FROM delete_audit WHERE job_id=? ORDER BY id",
                (jid,),
            ):
                aid = int(r["id"])
                if aid not in seen:
                    seen.add(aid)
                    ids.append(aid)
    if not ids:
        raise DeleteError("audit_ids[] and/or job_id required")
    return ids


def _sync_photo_after_restore(
    conn: sqlite3.Connection,
    photo_id: int,
    original_src: str,
    restored_to: str,
) -> None:
    """Clear quarantined_at when no undoable audit remains; retarget path/sidecar on conflict."""
    left = conn.execute(
        """SELECT COUNT(*) AS n FROM delete_audit
           WHERE photo_id=? AND action_status IN ('quarantined','partial_failed')""",
        (photo_id,),
    ).fetchone()["n"]
    if int(left) == 0:
        conn.execute(
            "UPDATE photos SET quarantined_at=NULL WHERE id=?",
            (photo_id,),
        )
    if restored_to == original_src:
        return
    photo = conn.execute(
        "SELECT path, sidecar FROM photos WHERE id=?", (photo_id,)
    ).fetchone()
    if not photo:
        return
    if photo["path"] and os.path.normcase(photo["path"]) == os.path.normcase(original_src):
        conn.execute("UPDATE photos SET path=? WHERE id=?", (restored_to, photo_id))
    elif photo["sidecar"] and os.path.normcase(photo["sidecar"]) == os.path.normcase(original_src):
        conn.execute("UPDATE photos SET sidecar=? WHERE id=?", (restored_to, photo_id))


def _reinsert_files_row(conn: sqlite3.Connection, path: str, root: str | None = None) -> None:
    if not os.path.isfile(path):
        return
    st = os.stat(path)
    fp = cache.safe_fingerprint(path)
    conn.execute(
        """INSERT INTO files(path, root, size, mtime, fp, last_seen, missing_since)
           VALUES (?,?,?,?,?,?,NULL)
           ON CONFLICT(path) DO UPDATE SET
             size=excluded.size, mtime=excluded.mtime, fp=excluded.fp,
             last_seen=excluded.last_seen, missing_since=NULL""",
        (path, root, st.st_size, st.st_mtime, fp, time.time()),
    )


def undo_deletes(
    conn: sqlite3.Connection,
    cfg: dict,
    *,
    audit_ids: list[int] | None = None,
    job_id: str | None = None,
    job=None,
    runner=None,
) -> dict[str, Any]:
    """Restore quarantine → src_path (or conflict rename); clear quarantined_at; reinsert files."""
    if job is not None and job.is_active():
        raise DeleteError("Job busy — refuse undo (same mutex as delete/commit)")

    dcfg = effective_delete_cfg(conn, cfg)
    undo_days = int(dcfg.get("undo_days") or 14)
    ids = _resolve_undo_ids(conn, audit_ids, job_id)

    # Preflight: runner mutex + undo_days (refuse entire request if any expired target)
    rows_by_id: dict[int, sqlite3.Row] = {}
    for aid in ids:
        row = conn.execute("SELECT * FROM delete_audit WHERE id=?", (aid,)).fetchone()
        if not row:
            continue
        rows_by_id[aid] = row
        if row["action_status"] not in UNDOABLE_STATUSES:
            continue
        if runner is not None and runner.is_active() and getattr(runner, "batch_id", None) == row["batch_id"]:
            raise DeleteError(
                f"batch Runner active for batch_id={row['batch_id']} — refuse undo"
            )
        if _undo_expired(row["created_at"], undo_days):
            raise DeleteError(
                f"undo window expired for audit_id={aid} "
                f"(undo_days={undo_days}, created_at={row['created_at']}); "
                "quarantine not auto-purged — restore refused"
            )

    restored: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    now = _utc_now()

    with conn:  # BEGIN IMMEDIATE
        for aid in ids:
            row = rows_by_id.get(aid)
            if not row:
                errors.append({"id": aid, "error": "not found"})
                continue
            status = row["action_status"]
            if status not in UNDOABLE_STATUSES:
                errors.append({"id": aid, "error": f"status={status}"})
                continue
            if _undo_expired(row["created_at"], undo_days):
                errors.append({
                    "id": aid,
                    "error": f"undo window expired (undo_days={undo_days})",
                })
                continue

            src_orig = row["src_path"]
            qpath = row["quarantine_path"]
            restored_to = src_orig
            conflict = False
            note = None
            try:
                if qpath and os.path.isfile(qpath):
                    os.makedirs(os.path.dirname(src_orig) or ".", exist_ok=True)
                    if os.path.exists(src_orig):
                        restored_to = _conflict_restore_path(src_orig, aid)
                        conflict = True
                        note = (
                            f"src_path occupied; restored to {restored_to}"
                        )
                        _move_one(qpath, restored_to)
                    else:
                        _move_one(qpath, src_orig)
                        restored_to = src_orig
                elif qpath and not os.path.isfile(qpath):
                    # Quarantine missing — still mark restored if src already present
                    if os.path.isfile(src_orig):
                        note = "quarantine_path missing; src_path already present"
                        restored_to = src_orig
                    else:
                        raise OSError(f"quarantine file missing: {qpath}")

                err_msg = note
                conn.execute(
                    """UPDATE delete_audit
                       SET action_status='restored', restored_at=?, error_msg=?
                       WHERE id=?""",
                    (now, err_msg, aid),
                )
                _sync_photo_after_restore(conn, int(row["photo_id"]), src_orig, restored_to)
                _reinsert_files_row(conn, restored_to)
                restored.append({
                    "id": aid,
                    "photo_id": row["photo_id"],
                    "src_path": src_orig,
                    "restored_to": restored_to,
                    "conflict": conflict,
                })
            except OSError as e:
                errors.append({"id": aid, "error": f"{type(e).__name__}: {e}"})

    return {
        "ok": True,
        "restored": restored,
        "errors": errors,
        "success_count": len(restored),
        "fail_count": len(errors),
        "undo_days": undo_days,
    }


def undo_audit_rows(
    conn: sqlite3.Connection,
    cfg: dict,
    audit_ids: list[int],
    *,
    job=None,
    runner=None,
) -> dict[str, Any]:
    """Compatibility wrapper (Phase B smoke + callers) → undo_deletes."""
    result = undo_deletes(
        conn, cfg, audit_ids=audit_ids, job=job, runner=runner,
    )
    # Legacy shape: restored as id list
    return {
        "ok": result["ok"],
        "restored": [r["id"] if isinstance(r, dict) else r for r in result["restored"]],
        "errors": result["errors"],
        "success_count": result["success_count"],
        "fail_count": result["fail_count"],
    }
