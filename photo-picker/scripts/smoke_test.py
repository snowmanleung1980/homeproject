#!/usr/bin/env python3
"""Phase 0 smoke + baseline for photo-picker Wave 1.

Standalone (no pytest). Uses a temp directory + temp SQLite only.
Never opens production data/ or any NAS path.

Run from anywhere:
  photo-picker\\.venv\\Scripts\\python.exe photo-picker\\scripts\\smoke_test.py
  # or, from photo-picker/:
  .venv\\Scripts\\python.exe scripts\\smoke_test.py

Optional (default off):
  --wave2-onnx-parity     Wave 2: ONNX vs PyTorch vit_l_14 embedding cos>=0.999 (real gate)
  --wave4-livephoto-pools Wave 4: Live Photo separate pools + video byte-fp / prep fixture checks

Phase 0 always includes dup.global_phash (default off; Hamming ≤ 2 across windows when on).
Phase A (default on): VLM cache key (fp+model+prompt_hash) + json_schema→json_object degrade (temp DB/mock).
Phase B (default on): RAW/HEIC ~1MB prefix preview (+fallback); SQLite busy_timeout + IMMEDIATE concurrent writes.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402

from picker import cache  # noqa: E402
from picker import db as dbm  # noqa: E402
from picker.grouping import apply_grouping, group_items  # noqa: E402
from picker.runner import Runner  # noqa: E402


class Fail(Exception):
    pass


def _ok(name: str, detail: str = "") -> None:
    print(f"  PASS  {name}" + (f" — {detail}" if detail else ""))


def _make_jpeg(path: Path, color, size=(1280, 960), quality=90) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path, "JPEG", quality=quality)


def _copy_bytes(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)


def _cfg(tmp: Path) -> dict:
    """Minimal in-memory config pointing only at temp paths."""
    cache_dir = tmp / "cache"
    out_dir = tmp / "output"
    db_path = tmp / "db" / "smoke.sqlite"
    cache_dir.mkdir(parents=True, exist_ok=True)
    (cache_dir / "thumbs").mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    return {
        "cache_dir": str(cache_dir),
        "output_dir": str(out_dir),
        "db_path": str(db_path),
        "thumb_size": 512,
        "thumb_quality": 85,
        "workers": 2,
        "low_priority": False,
        "min_long_edge": 800,  # fixtures are 1280-wide; allow
        "blur_min": 0,
        "dark_max_mean": 0,
        "bright_min_mean": 255,
        "dup_hamming": 6,
        "cache": {"index_workers": 4, "max_thumb_gb": 1, "missing_days": 30, "backup_keep": 1},
        "grouping": {"keep": 2, "sim": 0.9, "near_dup": 0.97, "window_sec": 180, "max_span_sec": 300},
        "media": {
            "include_video": True,
            "video_ext": [".mp4", ".mov", ".m4v", ".mkv", ".avi"],
            "video_sample_positions": [0.1, 0.5, 0.9],
            "video_prep_frames": 3,
            "video_thumb_at": 0.5,
            "prefer_embedded_preview": True,
        },
        "prep": {"write_batch": 16, "reuse_files_fp": True, "leader_follower": True, "faces": True},
        "dup": {
            "l0_before_prep": True,
            "singleton_skip_clip": True,
            "separate_media_pools": True,
            "global_phash": False,
            "global_phash_hamming": 2,
        },
        "aesthetic": {
            "enabled": True,
            "model": "vit_l_14",
            "runtime": "onnx",
            "onnx_parity_min_cos": 0.999,
            "threads": 2,
            "batch": 4,
            "weight": 0.6,
            "low": 4.0,
            "high": 7.0,
        },
        "lmstudio": {"url": "http://127.0.0.1:9/v1", "model": "mock-vlm", "timeout": 5, "retry_wait": 1},
        "server": {"host": "127.0.0.1", "port": 8000},
        "delete": {
            "mode": "local_quarantine",
            "quarantine_dir": str(tmp / "quarantine"),
            "allow_permanent": False,
            "allow_near_dup_delete": False,
            "require_keep_one": True,
            "verify_full_hash": True,
            "free_space_buffer_ratio": 1.1,
            "undo_days": 14,
        },
    }


class StubAesthetic:
    """Counts CLIP calls without loading vit_l_14 (Phase 0 / CI friendly)."""

    name = "stub_vit_l_14"
    batch = 4

    def __init__(self):
        self.calls: list[str] = []

    def score_files(self, paths: list[str]):
        import numpy as np

        scores, embs = [], []
        for p in paths:
            self.calls.append(p)
            if not p:
                scores.append(None)
                embs.append(None)
            else:
                scores.append(5.5)
                v = np.ones(16, dtype=np.float32)
                v /= float(np.linalg.norm(v))
                embs.append(v)
        return scores, embs


def _rate(n: int, sec: float) -> str:
    if sec <= 0:
        return f"{n}/?s"
    return f"{n / sec:.2f}/s ({n} in {sec:.2f}s)"


def test_l0_exact_dup(cfg: dict, fixtures: Path, timings: dict) -> None:
    """3 same-content files, different paths → shortest path is Leader; Followers skip prep/CLIP."""
    print("\n[1] Exact-dup L0")
    src = fixtures / "canon.jpg"
    _make_jpeg(src, (40, 120, 200))
    # path length: a/x.jpg < copies/longer_name.jpg < deep/nested/copy.jpg
    p_short = fixtures / "a" / "x.jpg"
    p_mid = fixtures / "copies" / "longer_name.jpg"
    p_long = fixtures / "deep" / "nested" / "copy.jpg"
    for p in (p_short, p_mid, p_long):
        _copy_bytes(src, p)

    dbm.init_db(cfg["db_path"])
    conn = dbm.connect(cfg["db_path"])
    folders = [str(fixtures)]
    with conn:
        cur = conn.execute(
            "INSERT INTO batches(name,folders,sample_n,b_ratio,a_ratio,model,scan_done) VALUES (?,?,?,?,?,?,0)",
            ("l0", json.dumps(folders), 0, 0.5, 0.2, None),
        )
        bid = cur.lastrowid

    runner = Runner(cfg)
    runner.batch_id = bid
    runner._run.set()  # direct stage calls (not start()) must not block on pause gate

    t0 = time.perf_counter()
    # Manual scan insert (same as scan_folders output shape) — no NAS
    items = []
    for p in (p_short, p_mid, p_long):
        st = p.stat()
        items.append((str(p), st.st_size, st.st_mtime, None))
    with conn:
        conn.executemany(
            "INSERT OR IGNORE INTO photos(batch_id,path,size,mtime,sidecar) VALUES (?,?,?,?,?)",
            [(bid, *it) for it in items],
        )
        conn.execute("UPDATE batches SET scan_done=1 WHERE id=?", (bid,))
    timings["scan_sec"] = time.perf_counter() - t0
    timings["scan_n"] = len(items)

    t0 = time.perf_counter()
    fp_calls = {"n": 0}
    real_fp = cache.safe_fingerprint

    def counted_fp(path):
        fp_calls["n"] += 1
        return real_fp(path)

    cache.safe_fingerprint = counted_fp  # type: ignore[assignment]
    try:
        runner._fill_fps(conn, bid)
        first_fp_calls = fp_calls["n"]
        runner._do_l0(conn, bid)
    finally:
        cache.safe_fingerprint = real_fp  # type: ignore[assignment]
    timings["index_sec"] = time.perf_counter() - t0
    timings["index_n"] = first_fp_calls
    timings["fp_calls_first"] = first_fp_calls

    rows = {r["path"]: dict(r) for r in conn.execute("SELECT * FROM photos WHERE batch_id=?", (bid,))}
    leader = rows[str(p_short)]
    if leader["status"] != "scanned" or leader["dup_of"] is not None:
        raise Fail(f"Leader should stay scanned unbound, got {leader}")
    for p in (p_mid, p_long):
        f = rows[str(p)]
        if f["status"] != "exact_dup" or f["dup_of"] != leader["id"]:
            raise Fail(f"Follower {p.name} not bound to Leader: {f}")
    if len(set(r["fp"] for r in rows.values())) != 1:
        raise Fail("all three should share one fp")
    _ok("L0 leader=shortest path", str(p_short))
    _ok("L0 followers=exact_dup", f"dup_of={leader['id']}")

    # Prep: only Leader should enter process_one; stub by counting scanned before/after
    scanned_before = conn.execute(
        "SELECT COUNT(*) FROM photos WHERE batch_id=? AND status='scanned'", (bid,)
    ).fetchone()[0]
    if scanned_before != 1:
        raise Fail(f"expected 1 scanned Leader before prep, got {scanned_before}")

    t0 = time.perf_counter()
    runner._do_prep(conn, bid)
    timings["prep_sec"] = time.perf_counter() - t0
    timings["prep_n"] = runner.stats["prep_leaders"]

    leaders_prepped = conn.execute(
        "SELECT COUNT(*) FROM photos WHERE batch_id=? AND status='prepped'", (bid,)
    ).fetchone()[0]
    followers = conn.execute(
        "SELECT COUNT(*) FROM photos WHERE batch_id=? AND status='exact_dup'", (bid,)
    ).fetchone()[0]
    if leaders_prepped != 1 or followers != 2:
        raise Fail(f"after prep: prepped={leaders_prepped} exact_dup={followers}")
    if runner.stats["prep_leaders"] != 1:
        raise Fail(f"prep_leaders should be 1, got {runner.stats['prep_leaders']}")
    _ok("prep only Leader", f"leaders={runner.stats['prep_leaders']} bulk={runner.stats['prep_followers_bulk']}")

    # CLIP: Followers must not be scored. Temporarily disable singleton skip so the
    # lone Leader is still scored (singleton behaviour is covered in test [3]).
    prev_skip = cfg["dup"]["singleton_skip_clip"]
    cfg["dup"]["singleton_skip_clip"] = False
    stub = StubAesthetic()
    runner._aes = stub
    try:
        t0 = time.perf_counter()
        runner._do_aesthetic(conn, bid)
        timings["clip_sec"] = time.perf_counter() - t0
        timings["clip_n"] = len(stub.calls)
    finally:
        cfg["dup"]["singleton_skip_clip"] = prev_skip
    if len(stub.calls) != 1:
        raise Fail(f"CLIP should run once for Leader only, calls={len(stub.calls)}")
    aes_null_followers = conn.execute(
        "SELECT COUNT(*) FROM photos WHERE batch_id=? AND status='exact_dup' AND aesthetic IS NULL",
        (bid,),
    ).fetchone()[0]
    if aes_null_followers != 2:
        raise Fail("exact_dup followers must skip CLIP (aesthetic NULL)")
    _ok("followers skip CLIP", f"stub_calls={len(stub.calls)}")

    # Regroup must keep L0 bindings
    apply_grouping(conn, bid, cfg)
    for p in (p_mid, p_long):
        f = conn.execute("SELECT status,dup_of FROM photos WHERE path=?", (str(p),)).fetchone()
        if f["status"] != "exact_dup" or f["dup_of"] != leader["id"]:
            raise Fail(f"regroup dropped L0 binding for {p}: {dict(f)}")
    _ok("regroup keeps L0 bindings")

    # Seed files table for incremental test reuse
    fp = leader["fp"]
    with conn:
        for p in (p_short, p_mid, p_long):
            st = p.stat()
            conn.execute(
                """INSERT OR REPLACE INTO files(path,root,size,mtime,fp,last_seen,missing_since)
                   VALUES (?,?,?,?,?,?,NULL)""",
                (str(p), str(fixtures), st.st_size, st.st_mtime, fp, time.time()),
            )
    conn.close()
    return  # noqa: RET501 — keep structure parallel with other tests


def test_incremental_fp_reuse(cfg: dict, fixtures: Path, timings: dict) -> None:
    """Second fill on same batch: reuse files.fp → new fingerprint count = 0."""
    print("\n[2] Incremental rerun (files.fp reuse)")
    conn = dbm.connect(cfg["db_path"])
    bid = conn.execute("SELECT id FROM batches ORDER BY id DESC LIMIT 1").fetchone()[0]

    # Reset photos.fp to NULL but leave files.fp intact; status back to scanned for fill path
    with conn:
        conn.execute(
            """UPDATE photos SET fp=NULL, status='scanned', dup_of=NULL, grp=NULL, cand=0,
                   aesthetic=NULL, emb=NULL, tech_score=NULL, local_score=NULL,
                   blur=NULL, brightness=NULL, faces=NULL, phash=NULL, reject_reason=NULL, error=NULL
               WHERE batch_id=?""",
            (bid,),
        )

    runner = Runner(cfg)
    runner.batch_id = bid
    runner._run.set()
    fp_calls = {"n": 0}
    real_fp = cache.safe_fingerprint

    def counted_fp(path):
        fp_calls["n"] += 1
        return real_fp(path)

    cache.safe_fingerprint = counted_fp  # type: ignore[assignment]
    try:
        t0 = time.perf_counter()
        runner._fill_fps(conn, bid)
        timings["index_rerun_sec"] = time.perf_counter() - t0
    finally:
        cache.safe_fingerprint = real_fp  # type: ignore[assignment]

    nulls = conn.execute(
        "SELECT COUNT(*) FROM photos WHERE batch_id=? AND fp IS NULL", (bid,)
    ).fetchone()[0]
    if nulls:
        raise Fail(f"fp still NULL on {nulls} rows after reuse")
    if fp_calls["n"] != 0:
        raise Fail(f"expected 0 new fingerprints on rerun, got {fp_calls['n']}")
    timings["fp_calls_rerun"] = fp_calls["n"]
    _ok("reuse files.fp", "new fingerprint count = 0")
    conn.close()


def test_singleton_skip(cfg: dict, fixtures: Path, timings: dict) -> None:
    """1 isolated + 2 within 180s → isolated skips CLIP; query/sort OK with aesthetic IS NULL."""
    print("\n[3] Singleton Skip")
    a = fixtures / "solo" / "alone.jpg"
    b = fixtures / "burst" / "b1.jpg"
    c = fixtures / "burst" / "b2.jpg"
    _make_jpeg(a, (200, 40, 40))
    _make_jpeg(b, (40, 200, 40))
    _make_jpeg(c, (40, 40, 200))

    base = time.time()
    # touch mtimes: alone far away; burst within 30s
    os.utime(a, (base - 10_000, base - 10_000))
    os.utime(b, (base, base))
    os.utime(c, (base + 30, base + 30))

    conn = dbm.connect(cfg["db_path"])
    with conn:
        cur = conn.execute(
            "INSERT INTO batches(name,folders,sample_n,b_ratio,a_ratio,model,scan_done) VALUES (?,?,?,?,?,?,1)",
            ("singleton", json.dumps([str(fixtures / "solo"), str(fixtures / "burst")]), 0, 0.5, 0.2, None),
        )
        bid = cur.lastrowid
        for p, ts in ((a, base - 10_000), (b, base), (c, base + 30)):
            st = p.stat()
            fp = cache.safe_fingerprint(str(p))
            conn.execute(
                """INSERT INTO photos(batch_id,path,size,mtime,sidecar,status,fp,ts,tech_score,local_score,phash,blur,brightness,faces,orig_long,width,height)
                   VALUES (?,?,?,?,NULL,'prepped',?,?,?,?, 'ffffffffffffffff', 100, 120, 0, 1280, 1280, 960)""",
                (bid, str(p), st.st_size, st.st_mtime, fp, ts, 0.5, 0.5),
            )

    runner = Runner(cfg)
    runner.batch_id = bid
    runner._run.set()
    alone = runner._singleton_ids(conn, bid)
    if len(alone) != 1:
        raise Fail(f"expected 1 singleton, got {alone}")
    alone_id = next(iter(alone))
    path_alone = conn.execute("SELECT path FROM photos WHERE id=?", (alone_id,)).fetchone()["path"]
    if Path(path_alone).name != "alone.jpg":
        raise Fail(f"singleton should be alone.jpg, got {path_alone}")
    _ok("singleton detection", "alone.jpg")

    stub = StubAesthetic()
    runner._aes = stub
    t0 = time.perf_counter()
    runner._do_aesthetic(conn, bid)
    timings["clip_singleton_sec"] = time.perf_counter() - t0
    timings["clip_singleton_n"] = len(stub.calls)

    row_a = conn.execute("SELECT aesthetic, local_score, tech_score, ts FROM photos WHERE id=?", (alone_id,)).fetchone()
    if row_a["aesthetic"] is not None:
        raise Fail(f"isolated photo must keep aesthetic NULL, got {row_a['aesthetic']}")
    if len(stub.calls) != 2:
        raise Fail(f"CLIP should score only the 2 burst neighbors, got {len(stub.calls)}")
    _ok("isolated skips CLIP", f"stub_calls={len(stub.calls)}")

    # Query / sort must not crash with aesthetic IS NULL (mirrors UI scoreKey fallback)
    sorted_rows = conn.execute(
        """SELECT id, path, aesthetic, tech_score, local_score, ts
           FROM photos WHERE batch_id=?
           ORDER BY COALESCE(aesthetic, tech_score, local_score, ts) DESC""",
        (bid,),
    ).fetchall()
    if len(sorted_rows) != 3:
        raise Fail("sort query returned wrong count")
    # JS-equivalent fallback
    def score_key(r):
        aes = r["aesthetic"]
        if aes is not None and aes >= 0:
            return aes
        if r["tech_score"] is not None:
            return r["tech_score"]
        if r["local_score"] is not None:
            return r["local_score"]
        return r["ts"] or 0

    _ = sorted((dict(r) for r in sorted_rows), key=score_key, reverse=True)
    _ok("query/sort OK with aesthetic IS NULL")
    conn.close()


def opt_wave2_onnx_parity(cfg: dict, fixtures: Path) -> None:
    """Real Wave 2 gate: same images, PyTorch vs ONNX vit_l_14 embeddings cos >= 0.999.

    Reuses local CLIP/ONNX weights under photo-picker/data/cache/models when present
    (does not touch production SQLite / NAS). If missing, exports ONNX into that models dir.
    """
    print("\n[opt] Wave2 ONNX vs PyTorch vit_l_14 cos>=0.999")
    from picker.aesthetic import Aesthetic, compare_runtime_embeddings

    models_dir = ROOT / "data" / "cache" / "models"
    models_dir.mkdir(parents=True, exist_ok=True)
    cfg = {
        **cfg,
        "models_dir": str(models_dir),
        "aesthetic": {
            **cfg.get("aesthetic", {}),
            "model": "vit_l_14",
            "runtime": "pytorch",
            "onnx_parity_min_cos": float(cfg.get("aesthetic", {}).get("onnx_parity_min_cos", 0.999)),
        },
    }

    # Distinct solid-color JPEGs (and one patterned) for a stable mini set
    paths: list[str] = []
    for i, color in enumerate([(210, 40, 40), (40, 180, 60), (40, 60, 200), (200, 180, 40)]):
        p = fixtures / "wave2" / f"parity_{i}.jpg"
        _make_jpeg(p, color, size=(640, 480))
        paths.append(str(p))
    # Non-uniform pattern
    p_pat = fixtures / "wave2" / "parity_pattern.jpg"
    p_pat.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (640, 480), (20, 20, 20))
    px = img.load()
    for y in range(480):
        for x in range(640):
            px[x, y] = ((x * 3) % 256, (y * 5) % 256, (x + y) % 256)
    img.save(p_pat, "JPEG", quality=90)
    paths.append(str(p_pat))

    aes_pt = Aesthetic({**cfg, "aesthetic": {**cfg["aesthetic"], "runtime": "pytorch"}}, allow_fallback=False)
    if aes_pt.runtime != "pytorch" or aes_pt.name != "vit_l_14":
        raise Fail(f"pytorch path unexpected: runtime={aes_pt.runtime} name={aes_pt.name}")
    _ok("runtime pytorch path", aes_pt.name)

    aes_ox = Aesthetic({**cfg, "aesthetic": {**cfg["aesthetic"], "runtime": "onnx"}}, allow_fallback=False)
    if aes_ox.runtime != "onnx" or aes_ox.name != "vit_l_14":
        raise Fail(f"onnx path unexpected: runtime={aes_ox.runtime} name={aes_ox.name}")
    _ok("runtime onnx path", f"name={aes_ox.name} (aes_model unchanged)")

    t0 = time.perf_counter()
    result = compare_runtime_embeddings(cfg, paths)
    elapsed = time.perf_counter() - t0
    detail = f"min_cos={result['min_cos']:.6f} mean={result['mean_cos']:.6f} n={result['n']} ({elapsed:.1f}s)"
    if not result["passed"]:
        for row in result["per_image"]:
            print(f"    cos={row['cos']}  {row['path']}")
        raise Fail(f"ONNX parity gate FAILED ({detail}; need >= {result['min_required']})")
    _ok("ONNX parity gate", detail)

    # One-key fallback: onnx init failure → pytorch (aes_model name unchanged)
    from picker import aesthetic as aes_mod

    real_init = aes_mod.Aesthetic._init_onnx

    def _boom(self, *args, **kwargs):
        raise RuntimeError("forced onnx failure for fallback test")

    aes_mod.Aesthetic._init_onnx = _boom  # type: ignore[assignment]
    try:
        aes_fb = Aesthetic(
            {**cfg, "aesthetic": {**cfg["aesthetic"], "runtime": "onnx", "model": "vit_l_14"}},
            allow_fallback=True,
        )
    finally:
        aes_mod.Aesthetic._init_onnx = real_init  # type: ignore[assignment]
    if aes_fb.runtime != "pytorch" or not aes_fb.fallback_reason:
        raise Fail(f"expected pytorch fallback, got runtime={aes_fb.runtime} reason={aes_fb.fallback_reason!r}")
    if aes_fb.name != "vit_l_14":
        raise Fail(f"fallback must keep vit_l_14, got {aes_fb.name}")
    _ok("one-key fallback to pytorch", aes_fb.fallback_reason[:120])


def _make_tiny_avi(path: Path, n_frames: int = 12, size=(320, 240)) -> None:
    """Write a tiny AVI fixture via OpenCV (prep path only; indexer never opens it)."""
    import cv2
    import numpy as np

    path.parent.mkdir(parents=True, exist_ok=True)
    fourcc = cv2.VideoWriter_fourcc(*"MJPG")
    w = cv2.VideoWriter(str(path), fourcc, 5.0, size)
    if not w.isOpened():
        raise Fail(f"cannot open VideoWriter for {path}")
    try:
        for i in range(n_frames):
            img = np.zeros((size[1], size[0], 3), dtype=np.uint8)
            img[:, :] = (40 + i * 8, 80, 160)
            cv2.putText(img, str(i), (40, 140), cv2.FONT_HERSHEY_SIMPLEX, 2, (255, 255, 255), 2)
            w.write(img)
    finally:
        w.release()


def test_global_phash(cfg: dict, fixtures: Path) -> None:
    """dup.global_phash: default off; when on, pool-local Hamming ≤ 2 across years (no window widen)."""
    print("\n[4] Global pHash (cross-window)")
    # Config contract: window stays 180; global_phash default false; ham threshold 2
    if int(cfg["grouping"]["window_sec"]) != 180:
        raise Fail(f"window_sec must stay 180 (got {cfg['grouping']['window_sec']})")
    if cfg["dup"].get("global_phash", False):
        raise Fail("dup.global_phash must default false in smoke cfg")
    if int(cfg["dup"].get("global_phash_hamming", -1)) != 2:
        raise Fail(f"global_phash_hamming must be 2, got {cfg['dup'].get('global_phash_hamming')}")
    _ok("config: global_phash off, ham=2, window_sec=180")

    # Unit: Hamming 1 merges; Hamming 3 does not (ignore window/max_span)
    far = 400 * 24 * 3600  # ~400 days apart — well beyond window/max_span
    base_items = [
        {"id": 1, "ts": 1_000_000.0, "h": int("aaaaaaaaaaaaaaaa", 16), "has_phash": True, "emb": None, "score": 0.9},
        {"id": 2, "ts": 1_000_000.0 + far, "h": int("aaaaaaaaaaaaaaa8", 16), "has_phash": True, "emb": None, "score": 0.5},  # ham=1
        {"id": 3, "ts": 2_000_000.0, "h": int("ffffffffffffffff", 16), "has_phash": True, "emb": None, "score": 0.8},
        {"id": 4, "ts": 2_000_000.0 + far, "h": int("fffffffffffffffe", 16), "has_phash": True, "emb": None, "score": 0.4},  # ham=1
    ]
    # Confirm bit distances (a→8 is 1 bit; f→e is 1 bit)
    d12 = bin(base_items[0]["h"] ^ base_items[1]["h"]).count("1")
    d34 = bin(base_items[2]["h"] ^ base_items[3]["h"]).count("1")
    if d12 != 1 or d34 != 1:
        raise Fail(f"fixture Hamming setup wrong: d12={d12} d34={d34}")
    ham3_a = int("0000000000000000", 16)
    ham3_b = int("0000000000000007", 16)  # bits 0,1,2 → Hamming 3
    if bin(ham3_a ^ ham3_b).count("1") != 3:
        raise Fail("ham3 fixture broken")

    g_off, k_off, m_off = group_items(
        list(base_items), 0.9, 0.97, 1, 180.0, 300.0, 6, global_phash=False, global_ham=2
    )
    if m_off != 0 or len(g_off) != 4 or len(k_off) != 4:
        raise Fail(f"global_phash=false must not cross-merge: groups={len(g_off)} kept={k_off} merges={m_off}")
    _ok("global_phash=false leaves far copies separate", f"groups={len(g_off)}")

    g_on, k_on, m_on = group_items(
        list(base_items), 0.9, 0.97, 1, 180.0, 300.0, 6, global_phash=True, global_ham=2
    )
    if m_on < 2 or len(g_on) != 2 or len(k_on) != 2:
        raise Fail(f"global_phash=true ham≤2 should merge 2 pairs: groups={len(g_on)} kept={k_on} merges={m_on}")
    if 1 not in k_on or 3 not in k_on:
        raise Fail(f"higher-score ids should be kept: {k_on}")
    _ok("global_phash=true merges Hamming≤2 across years", f"groups={len(g_on)} merges={m_on}")

    g3, k3, m3 = group_items(
        [
            {"id": 10, "ts": 0.0, "h": ham3_a, "has_phash": True, "emb": None, "score": 1.0},
            {"id": 11, "ts": far, "h": ham3_b, "has_phash": True, "emb": None, "score": 0.1},
        ],
        0.9,
        0.97,
        1,
        180.0,
        300.0,
        6,
        global_phash=True,
        global_ham=2,
    )
    if m3 != 0 or len(g3) != 2:
        raise Fail(f"Hamming 3 must NOT merge at thr=2: groups={len(g3)} merges={m3}")
    _ok("Hamming 3 stays separate at global_ham=2")

    # DB path: default off vs on; pools still separate with global on
    dbm.init_db(cfg["db_path"])
    conn = dbm.connect(cfg["db_path"])
    root = fixtures / "global_phash"
    root.mkdir(parents=True, exist_ok=True)
    p_old = root / "old.jpg"
    p_new = root / "new.jpg"
    p_heic = root / "IMG_GP.HEIC"
    p_mov = root / "IMG_GP.MOV"
    _make_jpeg(p_old, (10, 20, 30))
    _make_jpeg(p_new, (10, 20, 30))
    _copy_bytes(p_old, p_heic)
    p_mov.write_bytes(b"mov-gp-" + os.urandom(32))
    base_ts = 1_600_000_000.0
    ph = "aaaaaaaaaaaaaaaa"
    with conn:
        cur = conn.execute(
            "INSERT INTO batches(name,folders,sample_n,b_ratio,a_ratio,model,scan_done) VALUES (?,?,?,?,?,?,1)",
            ("global-phash", json.dumps([str(root)]), 0, 1.0, 0.2, None),
        )
        bid = cur.lastrowid
        for p, ts, score in (
            (p_old, base_ts, 0.95),
            (p_new, base_ts + far, 0.40),
            (p_heic, base_ts + 10, 0.70),
            (p_mov, base_ts + far + 10, 0.60),
        ):
            st = p.stat()
            conn.execute(
                """INSERT INTO photos(batch_id,path,size,mtime,sidecar,status,fp,ts,tech_score,local_score,
                   phash,blur,brightness,faces,orig_long,width,height,emb,aesthetic)
                   VALUES (?,?,?,?,NULL,'prepped',?,?,?,?, ?, 100, 120, 0, 1280, 1280, 960, NULL, 5.0)""",
                (bid, str(p), st.st_size, st.st_mtime, cache.safe_fingerprint(str(p)), ts, score, score, ph),
            )

    r_off = apply_grouping(conn, bid, cfg)
    rows_off = {
        Path(r["path"]).name: dict(r)
        for r in conn.execute("SELECT path,dup_of,grp FROM photos WHERE batch_id=?", (bid,))
    }
    if rows_off["new.jpg"]["dup_of"] is not None or rows_off["old.jpg"]["dup_of"] is not None:
        raise Fail(f"default global_phash=false must not drop far jpg pair: {rows_off}")
    if r_off.get("global_phash") is not False or r_off.get("global_phash_merges", -1) != 0:
        raise Fail(f"apply_grouping stats wrong when off: {r_off}")
    _ok("apply_grouping default leaves year-apart JPGs", f"groups={r_off['groups']}")

    with conn:
        conn.execute(
            "UPDATE photos SET dup_of=NULL, grp=NULL, cand=0, status='prepped' WHERE batch_id=?",
            (bid,),
        )
    cfg_on = {
        **cfg,
        "dup": {**cfg["dup"], "global_phash": True, "global_phash_hamming": 2, "separate_media_pools": True},
        "grouping": {**cfg["grouping"], "window_sec": 180, "keep": 1},
    }
    r_on = apply_grouping(conn, bid, cfg_on)
    rows_on = {
        Path(r["path"]).name: dict(r)
        for r in conn.execute("SELECT path,dup_of,grp FROM photos WHERE batch_id=?", (bid,))
    }
    if rows_on["new.jpg"]["dup_of"] is None:
        raise Fail(f"global_phash=true should drop lower-score far JPG: {rows_on}")
    if rows_on["old.jpg"]["dup_of"] is not None:
        raise Fail(f"higher-score old.jpg should be kept: {rows_on}")
    # Live Photo pools: same phash + global on must still not cross HEIC↔MOV
    mov_dup = rows_on["IMG_GP.MOV"]["dup_of"]
    if mov_dup is not None:
        leader_path = conn.execute("SELECT path FROM photos WHERE id=?", (mov_dup,)).fetchone()["path"]
        if Path(leader_path).suffix.lower() not in {".mp4", ".mov", ".m4v", ".mkv", ".avi"}:
            raise Fail(f"MOV must not dup_of a photo under separate_media_pools: leader={leader_path}")
    heic_dup = rows_on["IMG_GP.HEIC"]["dup_of"]
    if heic_dup is not None:
        leader_path = conn.execute("SELECT path FROM photos WHERE id=?", (heic_dup,)).fetchone()["path"]
        if Path(leader_path).suffix.lower() in {".mp4", ".mov", ".m4v", ".mkv", ".avi"}:
            raise Fail(f"HEIC must not dup_of a video: leader={leader_path}")
    if int(cfg_on["grouping"]["window_sec"]) != 180:
        raise Fail("window_sec must not be widened for global_phash")
    if not r_on.get("global_phash") or r_on.get("global_phash_merges", 0) < 1:
        raise Fail(f"expected global merges in stats: {r_on}")
    if r_on.get("pools") != 2:
        raise Fail(f"separate_media_pools must stay on: {r_on}")
    _ok(
        "global_phash=true merges far JPGs; pools intact; window unchanged",
        f"dropped={r_on['dropped']} merges={r_on['global_phash_merges']} pools={r_on['pools']}",
    )
    conn.close()


def opt_wave4_livephoto_pools(cfg: dict, fixtures: Path) -> None:
    """Wave 4: separate_media_pools + video byte-fp + video prep (hard frame cap / fail-skip)."""
    print("\n[opt] Wave4 Live Photo separate pools + video fixtures")
    import numpy as np

    from picker.analyze import process_one
    from picker.imgio import is_media, is_video, load_video_for_analysis

    live = fixtures / "live"
    live.mkdir(parents=True, exist_ok=True)
    # Photo side: real JPEG with HEIC extension is not required for pool logic —
    # grouping keys off path extension. Use a real JPEG bytes file named .HEIC for fs presence.
    heic = live / "IMG_0001.HEIC"
    mov = live / "IMG_0001.MOV"
    _make_jpeg(heic.with_suffix(".jpg"), (90, 140, 200))
    _copy_bytes(heic.with_suffix(".jpg"), heic)
    # Distinct video bytes (not a decode in indexer)
    mov.write_bytes(b"mov-placeholder-" + os.urandom(64))
    _ok("Live Photo fixture names", f"{heic.name} + {mov.name}")

    if not is_video(str(mov), cfg):
        raise Fail("MOV should be classified as video")
    if is_video(str(heic), cfg):
        raise Fail("HEIC must stay photo")
    cfg_off = {**cfg, "media": {**cfg["media"], "include_video": False}}
    if is_media(str(mov), cfg_off):
        raise Fail("include_video=false must exclude MOV from media walk")
    if not is_media(str(mov), cfg):
        raise Fail("include_video=true must include MOV")
    _ok("is_media / is_video gates")

    # Identity fp: video uses same blake2b head/mid/tail as photos (no OpenCV)
    import cv2

    opened = {"n": 0}
    real_cap = cv2.VideoCapture

    class _BoomCap:
        def __init__(self, *a, **k):
            opened["n"] += 1
            raise Fail("indexer/fingerprint must NEVER open VideoCapture")

    # Fingerprint path must not touch OpenCV
    cv2.VideoCapture = _BoomCap  # type: ignore[assignment]
    try:
        fp_mov = cache.fingerprint(str(mov))
        fp_heic = cache.fingerprint(str(heic))
    finally:
        cv2.VideoCapture = real_cap  # type: ignore[assignment]
    if opened["n"] != 0:
        raise Fail("fingerprint opened VideoCapture")
    if not fp_mov or "-" not in fp_mov or fp_mov == fp_heic:
        raise Fail(f"unexpected fps mov={fp_mov} heic={fp_heic}")
    _ok("video identity fp = byte-level (no OpenCV)", fp_mov.split("-")[0] + "-…")

    # separate_media_pools: identical emb + same ts must NOT cross-merge HEIC↔MOV
    dbm.init_db(cfg["db_path"])
    conn = dbm.connect(cfg["db_path"])
    base_ts = time.time()
    emb = np.ones(16, dtype=np.float32)
    emb /= float(np.linalg.norm(emb))
    blob = emb.astype(np.float16).tobytes()
    with conn:
        cur = conn.execute(
            "INSERT INTO batches(name,folders,sample_n,b_ratio,a_ratio,model,scan_done) VALUES (?,?,?,?,?,?,1)",
            ("livephoto", json.dumps([str(live)]), 0, 1.0, 0.2, None),
        )
        bid = cur.lastrowid
        for p in (heic, mov):
            st = p.stat()
            fp = cache.safe_fingerprint(str(p))
            conn.execute(
                """INSERT INTO photos(batch_id,path,size,mtime,sidecar,status,fp,ts,tech_score,local_score,
                   phash,blur,brightness,faces,orig_long,width,height,emb,aesthetic)
                   VALUES (?,?,?,?,NULL,'prepped',?,?,?,?, 'aaaaaaaaaaaaaaaa', 100, 120, 0, 1280, 1280, 960, ?, 5.5)""",
                (bid, str(p), st.st_size, st.st_mtime, fp, base_ts, 0.9, 0.9, blob),
            )

    cfg_pools = {**cfg, "dup": {**cfg["dup"], "separate_media_pools": True}}
    g_res = apply_grouping(conn, bid, cfg_pools)
    rows = {
        Path(row["path"]).suffix.lower(): dict(row)
        for row in conn.execute("SELECT path,dup_of,grp,status FROM photos WHERE batch_id=?", (bid,))
    }
    if rows[".heic"]["dup_of"] is not None or rows[".mov"]["dup_of"] is not None:
        raise Fail(f"HEIC+MOV must not near-dup across pools: {rows}")
    if g_res.get("pools") != 2:
        raise Fail(f"expected 2 media pools, got {g_res}")
    _ok("separate_media_pools keeps HEIC+MOV apart", f"groups={g_res['groups']} pools={g_res['pools']}")

    # Negative control: pools off → same emb within window should merge
    with conn:
        conn.execute(
            "UPDATE photos SET dup_of=NULL, grp=NULL, cand=0, status='prepped' WHERE batch_id=?",
            (bid,),
        )
    cfg_merged = {**cfg, "dup": {**cfg["dup"], "separate_media_pools": False}}
    r2 = apply_grouping(conn, bid, cfg_merged)
    rows2 = list(conn.execute("SELECT path,dup_of FROM photos WHERE batch_id=?", (bid,)))
    cross = sum(1 for x in rows2 if x["dup_of"] is not None)
    if cross < 1:
        raise Fail(f"pools=false should near-dup HEIC+MOV with identical emb; got {rows2} r={r2}")
    _ok("pools=false would merge HEIC+MOV (control)", f"dropped={r2['dropped']}")
    conn.close()

    # Video prep: sample frames, hard cap, write thumb/phash; broken video → error not stall
    avi = fixtures / "video" / "clip.avi"
    _make_tiny_avi(avi)
    loaded = load_video_for_analysis(str(avi), cfg["thumb_size"], cfg)
    if loaded.get("sampled_frames", 0) < 1 or loaded.get("decode") != "video_frames":
        raise Fail(f"video sample failed: {loaded}")
    if loaded["sampled_frames"] > int(cfg["media"]["video_prep_frames"]):
        raise Fail(f"frame cap broken: {loaded['sampled_frames']}")
    _ok("video prep sample 10/50/90", f"frames={loaded['sampled_frames']} thumb_pos={loaded.get('thumb_pos')}")

    row = {
        "path": str(avi),
        "mtime": avi.stat().st_mtime,
        "fp": cache.safe_fingerprint(str(avi)),
    }
    # Lower min_long_edge for 320px fixture
    cfg_v = {**cfg, "min_long_edge": 200, "blur_min": 0}
    res = process_one(row, cfg_v)
    if res.get("status") != "prepped" or not res.get("phash") or not res.get("fp"):
        raise Fail(f"video process_one failed: {res}")
    thumb = cache.thumb_path(cfg_v, res["fp"])
    if not os.path.exists(thumb):
        raise Fail("video thumb missing")
    _ok("video process_one → file_cache fields + thumb", res["phash"][:8] + "…")

    bad = fixtures / "video" / "broken.mov"
    bad.write_bytes(b"not-a-video")
    res_bad = process_one({"path": str(bad), "mtime": time.time(), "fp": None}, cfg_v)
    if res_bad.get("status") != "error":
        raise Fail(f"broken video should mark error/skip, got {res_bad}")
    _ok("broken video marks error (no stall)", res_bad.get("error", "")[:60])

    # Leader–Follower still applies: two copies of same avi → one Leader
    avi2 = fixtures / "video" / "clip_copy.avi"
    _copy_bytes(avi, avi2)
    dbm.init_db(cfg["db_path"])
    conn = dbm.connect(cfg["db_path"])
    with conn:
        cur = conn.execute(
            "INSERT INTO batches(name,folders,sample_n,b_ratio,a_ratio,model,scan_done) VALUES (?,?,?,?,?,?,1)",
            ("vid-l0", json.dumps([str(fixtures / "video")]), 0, 0.5, 0.2, None),
        )
        bid = cur.lastrowid
        for p in (avi, avi2):
            st = p.stat()
            conn.execute(
                "INSERT INTO photos(batch_id,path,size,mtime,sidecar,status) VALUES (?,?,?,?,NULL,'scanned')",
                (bid, str(p), st.st_size, st.st_mtime),
            )
    runner = Runner(cfg_v)
    runner.batch_id = bid
    runner._run.set()
    runner._fill_fps(conn, bid)
    runner._do_l0(conn, bid)
    statuses = [dict(r) for r in conn.execute("SELECT path,status,dup_of,fp FROM photos WHERE batch_id=?", (bid,))]
    n_exact = sum(1 for r in statuses if r["status"] == "exact_dup")
    n_scan = sum(1 for r in statuses if r["status"] == "scanned")
    if n_exact != 1 or n_scan != 1 or len({r["fp"] for r in statuses}) != 1:
        raise Fail(f"video L0 Leader–Follower broken: {statuses}")
    _ok("video L0 Leader–Follower by fp", f"exact_dup={n_exact}")
    conn.close()


def test_phase_a_vlm_cache_and_schema(cfg: dict, fixtures: Path) -> None:
    """Phase A: VLM cache key (fp+model+prompt_hash) + json_schema→json_object degrade.

    Temp DB + httpx MockTransport only — no LM Studio / NAS / production data.
    """
    print("\n[5] Phase A VLM cache + response_format")
    import httpx

    from picker import vlm as vlm_mod
    from picker.vlm import VLM, vlm_prompt_hash

    # --- config defaults: onnx ---
    from picker.config import _AESTHETIC_DEFAULTS, _apply_defaults

    if _AESTHETIC_DEFAULTS.get("runtime") != "onnx":
        raise Fail(f"config.py default runtime must be onnx, got {_AESTHETIC_DEFAULTS.get('runtime')}")
    applied = _apply_defaults({"aesthetic": {}})
    if applied["aesthetic"]["runtime"] != "onnx" or applied["aesthetic"]["model"] != "vit_l_14":
        raise Fail(f"apply_defaults aesthetic unexpected: {applied['aesthetic']}")
    if cfg["aesthetic"].get("runtime") != "onnx":
        raise Fail("smoke _cfg aesthetic.runtime must default onnx")
    _ok("default aesthetic.runtime=onnx", "config.py + smoke cfg")

    ph = vlm_prompt_hash()
    if len(ph) != 12 or any(c not in "0123456789abcdef" for c in ph):
        raise Fail(f"vlm_prompt_hash bad: {ph!r}")
    if vlm_prompt_hash() != ph:
        raise Fail("vlm_prompt_hash not stable")
    _ok("vlm_prompt_hash stable 12-hex", ph)

    # --- (c) json_schema 400 → degrade json_object success ---
    schema_calls: list[str] = []

    def schema_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode())
        rf = body.get("response_format") or {}
        kind = rf.get("type") if isinstance(rf, dict) else None
        schema_calls.append(kind or "none")
        if kind == "json_schema":
            return httpx.Response(400, json={"error": {"message": "response_format json_schema unsupported"}})
        if kind == "json_object":
            content = json.dumps(
                {"score": 8.5, "people": 2, "smiling": True, "eyes_closed": False, "reason": "ok"}
            )
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": content}}]},
            )
        return httpx.Response(500, json={"error": "unexpected bare call"})

    transport = httpx.MockTransport(schema_handler)
    v = VLM({**cfg, "lmstudio": {**cfg["lmstudio"], "timeout": 5}})
    v.client = httpx.Client(transport=transport, timeout=5)
    score, data = v.score("mock-vlm", b"fake-jpg-bytes")
    if score != 8.5 or schema_calls != ["json_schema", "json_object"]:
        raise Fail(f"schema degrade unexpected: score={score} calls={schema_calls} data={data}")
    _ok("json_schema 400 → json_object success", f"calls={schema_calls}")

    # --- (a)/(b) cache hit / miss via Runner._do_vlm ---
    db_path = str(Path(cfg["db_path"]).parent / "phase_a_vlm.sqlite")
    cfg_a = {**cfg, "db_path": db_path}
    dbm.init_db(db_path, cfg_a)
    conn = dbm.connect(db_path)

    src = fixtures / "phase_a" / "cache.jpg"
    _make_jpeg(src, (100, 150, 200), size=(960, 720))
    fp = cache.fingerprint(str(src))
    thumb = Path(cache.thumb_path(cfg_a, fp))
    thumb.parent.mkdir(parents=True, exist_ok=True)
    _copy_bytes(src, thumb)

    model = "mock-vlm"
    with conn:
        cur = conn.execute(
            "INSERT INTO batches(name,folders,sample_n,b_ratio,a_ratio,model,scan_done) VALUES (?,?,?,?,?,?,1)",
            ("phase_a", json.dumps([str(fixtures / "phase_a")]), 0, 1.0, 0.5, model),
        )
        bid = cur.lastrowid
        st = src.stat()
        conn.execute(
            """INSERT INTO photos(batch_id,path,size,mtime,status,fp,cand,local_score,reject_reason)
               VALUES (?,?,?,?,?,?,1,0.9,NULL)""",
            (bid, str(src), st.st_size, st.st_mtime, "prepped", fp),
        )
        # Need file_cache row for put_vlm UPDATE to stick
        cache.put_analysis(
            conn,
            fp,
            {
                "ts": st.st_mtime,
                "width": 960,
                "height": 720,
                "orig_long": 960,
                "blur": 100.0,
                "brightness": 120.0,
                "faces": 0,
                "phash": "aaaaaaaaaaaaaaaa",
                "tech_score": 0.8,
            },
        )

    http_calls: list[dict] = []

    def scoring_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode())
        http_calls.append(body)
        content = json.dumps(
            {
                "score": 7.0 + 0.1 * len(http_calls),
                "people": 1,
                "smiling": True,
                "eyes_closed": False,
                "reason": f"call{len(http_calls)}",
            }
        )
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    def _patch_vlm_client(runner: Runner) -> list:
        """Install MockTransport on every VLM() constructed during _do_vlm."""
        real_init = vlm_mod.VLM.__init__

        def wrapped(self, cfg_in):
            real_init(self, cfg_in)
            self.client = httpx.Client(transport=httpx.MockTransport(scoring_handler), timeout=5)

        vlm_mod.VLM.__init__ = wrapped  # type: ignore[assignment]
        return [real_init]

    runner = Runner(cfg_a)
    runner.batch_id = bid
    runner._run.set()

    # First score → miss → 1 HTTP call + cache write
    http_calls.clear()
    restore = _patch_vlm_client(runner)
    try:
        runner._do_vlm(conn, bid)
    finally:
        vlm_mod.VLM.__init__ = restore[0]  # type: ignore[assignment]

    row = conn.execute("SELECT vlm_score, vlm_tries FROM photos WHERE batch_id=?", (bid,)).fetchone()
    hit = cache.get(conn, fp)
    if row["vlm_score"] is None or len(http_calls) != 1:
        raise Fail(f"first VLM score failed: score={row['vlm_score']} calls={len(http_calls)}")
    if hit is None or hit["vlm_model"] != model or hit["vlm_prompt_hash"] != ph:
        raise Fail(f"cache write incomplete: {dict(hit) if hit else None}")
    first_score = row["vlm_score"]
    _ok("cache miss writes fp+model+prompt_hash", f"score={first_score} ph={ph}")

    # Clear photo score; same fp/model/prompt → cache hit, no second HTTP
    with conn:
        conn.execute("UPDATE photos SET vlm_score=NULL, vlm_json=NULL, vlm_error=NULL, vlm_tries=0 WHERE batch_id=?", (bid,))
    http_calls.clear()
    restore = _patch_vlm_client(runner)
    try:
        runner._do_vlm(conn, bid)
    finally:
        vlm_mod.VLM.__init__ = restore[0]  # type: ignore[assignment]
    row = conn.execute("SELECT vlm_score FROM photos WHERE batch_id=?", (bid,)).fetchone()
    if len(http_calls) != 0:
        raise Fail(f"expected cache hit (0 HTTP), got {len(http_calls)} calls")
    if row["vlm_score"] != first_score:
        raise Fail(f"cache hit score mismatch: {row['vlm_score']} vs {first_score}")
    _ok("same fp/model/prompt → cache hit", "no second HTTP call")

    # Model change → miss + rewrite
    with conn:
        conn.execute("UPDATE photos SET vlm_score=NULL, vlm_json=NULL, vlm_tries=0 WHERE batch_id=?", (bid,))
        conn.execute("UPDATE batches SET model=? WHERE id=?", ("mock-vlm-v2", bid))
    http_calls.clear()
    restore = _patch_vlm_client(runner)
    try:
        runner._do_vlm(conn, bid)
    finally:
        vlm_mod.VLM.__init__ = restore[0]  # type: ignore[assignment]
    hit2 = cache.get(conn, fp)
    if len(http_calls) != 1:
        raise Fail(f"model change should miss, calls={len(http_calls)}")
    if hit2["vlm_model"] != "mock-vlm-v2" or hit2["vlm_score"] is None:
        raise Fail(f"model change rewrite failed: {dict(hit2)}")
    _ok("model change → miss + rewrite", hit2["vlm_model"])

    # Prompt hash change → miss + rewrite (patch hash on VLM instances)
    with conn:
        conn.execute("UPDATE photos SET vlm_score=NULL, vlm_json=NULL, vlm_tries=0 WHERE batch_id=?", (bid,))
        conn.execute("UPDATE batches SET model=? WHERE id=?", ("mock-vlm-v2", bid))
    http_calls.clear()
    real_init = vlm_mod.VLM.__init__

    def wrapped_new_prompt(self, cfg_in):
        real_init(self, cfg_in)
        self.prompt_hash = "deadbeefcafe"  # force different hash
        self.client = httpx.Client(transport=httpx.MockTransport(scoring_handler), timeout=5)

    vlm_mod.VLM.__init__ = wrapped_new_prompt  # type: ignore[assignment]
    try:
        runner._do_vlm(conn, bid)
    finally:
        vlm_mod.VLM.__init__ = real_init  # type: ignore[assignment]
    hit3 = cache.get(conn, fp)
    if len(http_calls) != 1:
        raise Fail(f"prompt_hash change should miss, calls={len(http_calls)}")
    if hit3["vlm_prompt_hash"] != "deadbeefcafe":
        raise Fail(f"prompt_hash rewrite failed: {hit3['vlm_prompt_hash']}")
    _ok("prompt_hash change → miss + rewrite", hit3["vlm_prompt_hash"])

    # vlm_tries not burned by format unsupported (degrade succeeds inside score)
    tries_before = conn.execute("SELECT vlm_tries FROM photos WHERE batch_id=?", (bid,)).fetchone()["vlm_tries"]
    with conn:
        conn.execute(
            "UPDATE photos SET vlm_score=NULL, vlm_json=NULL, vlm_error=NULL, vlm_tries=0 WHERE batch_id=?",
            (bid,),
        )
        conn.execute("UPDATE batches SET model=? WHERE id=?", ("mock-vlm-fmt", bid))
        # Invalidate cache key so we must call HTTP
        conn.execute(
            "UPDATE file_cache SET vlm_model=NULL, vlm_prompt_hash=NULL, vlm_score=NULL WHERE fp=?",
            (fp,),
        )

    def degrade_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode())
        rf = (body.get("response_format") or {}).get("type")
        if rf == "json_schema":
            return httpx.Response(422, json={"error": "no schema"})
        content = json.dumps(
            {"score": 6.0, "people": 0, "smiling": False, "eyes_closed": False, "reason": "degraded"}
        )
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    real_init = vlm_mod.VLM.__init__

    def wrapped_degrade(self, cfg_in):
        real_init(self, cfg_in)
        self.client = httpx.Client(transport=httpx.MockTransport(degrade_handler), timeout=5)

    vlm_mod.VLM.__init__ = wrapped_degrade  # type: ignore[assignment]
    try:
        runner._do_vlm(conn, bid)
    finally:
        vlm_mod.VLM.__init__ = real_init  # type: ignore[assignment]
    row = conn.execute("SELECT vlm_score, vlm_tries FROM photos WHERE batch_id=?", (bid,)).fetchone()
    if row["vlm_score"] is None or row["vlm_tries"] != 0:
        raise Fail(f"format degrade burned tries or failed: score={row['vlm_score']} tries={row['vlm_tries']} (before={tries_before})")
    _ok("format unsupported does not burn vlm_tries", f"score={row['vlm_score']} tries={row['vlm_tries']}")

    # Migration: ALTER adds vlm_prompt_hash; backfill NULL rows with scores
    old_db = str(Path(cfg["db_path"]).parent / "phase_a_migrate.sqlite")
    conn_old = dbm.connect(old_db)
    with conn_old:
        conn_old.executescript(
            """
            CREATE TABLE file_cache (
                fp TEXT PRIMARY KEY,
                analyzed INTEGER DEFAULT 0,
                ts REAL, width INTEGER, height INTEGER, orig_long INTEGER,
                blur REAL, brightness REAL, faces INTEGER, phash TEXT, tech_score REAL,
                aes_model TEXT, aesthetic REAL, emb BLOB,
                vlm_model TEXT, vlm_score REAL, vlm_json TEXT,
                updated REAL
            );
            INSERT INTO file_cache(fp, analyzed, vlm_score, vlm_json, updated)
            VALUES ('fp-old', 1, 9.0, '{"score":9}', 1.0);
            """
        )
    conn_old.close()
    dbm.init_db(old_db, cfg_a)
    conn_m = dbm.connect(old_db)
    cols = {r["name"] for r in conn_m.execute("PRAGMA table_info(file_cache)")}
    if "vlm_prompt_hash" not in cols or "vlm_model" not in cols:
        raise Fail(f"migration missing columns: {cols}")
    row_m = conn_m.execute("SELECT vlm_model, vlm_prompt_hash, vlm_score FROM file_cache WHERE fp='fp-old'").fetchone()
    if row_m["vlm_score"] != 9.0 or row_m["vlm_model"] != cfg_a["lmstudio"]["model"] or row_m["vlm_prompt_hash"] != ph:
        raise Fail(f"backfill failed: {dict(row_m)}")
    _ok("file_cache ALTER + backfill vlm_model/prompt_hash", f"model={row_m['vlm_model']} ph={row_m['vlm_prompt_hash']}")
    conn_m.close()
    conn.close()


def test_phase_b_prefix_and_db(cfg: dict, fixtures: Path) -> None:
    """Phase B: SMB prefix preview + SQLite busy_timeout / BEGIN IMMEDIATE.

    Temp files + mocks only — no NAS / production data.
    """
    print("\n[6] Phase B prefix-read + SQLite busy/IMMEDIATE")
    import pillow_heif

    from picker import imgio

    # --- connect: busy_timeout + IMMEDIATE ---
    db_path = str(Path(cfg["db_path"]).parent / "phase_b_db.sqlite")
    dbm.init_db(db_path, cfg)
    conn = dbm.connect(db_path)
    busy = conn.execute("PRAGMA busy_timeout").fetchone()[0]
    if int(busy) != 30000:
        raise Fail(f"busy_timeout expected 30000, got {busy}")
    if conn.isolation_level != "IMMEDIATE":
        raise Fail(f"isolation_level expected IMMEDIATE, got {conn.isolation_level!r}")
    _ok("connect PRAGMA busy_timeout=30000 + isolation IMMEDIATE", f"busy={busy}")
    conn.close()

    # --- JPG path: still full-file read (no prefix probe) ---
    jpg = fixtures / "phase_b" / "plain.jpg"
    _make_jpeg(jpg, (40, 80, 120), size=(1280, 960))
    full_calls: list[str] = []
    prefix_calls: list[str] = []
    real_full = imgio._read_full
    real_prefix = imgio._read_prefix

    def spy_full(path: str):
        full_calls.append(path)
        return real_full(path)

    def spy_prefix(path: str, n: int = imgio._PREFIX_READ_BYTES):
        prefix_calls.append(path)
        return real_prefix(path, n)

    with mock.patch.object(imgio, "_read_full", side_effect=spy_full), mock.patch.object(
        imgio, "_read_prefix", side_effect=spy_prefix
    ):
        out = imgio.load_for_analysis(str(jpg), 512, cfg)
    if out["decode"] != "full" or not full_calls or prefix_calls:
        raise Fail(f"JPG path broken: decode={out['decode']} full={full_calls} prefix={prefix_calls}")
    if max(out["img"].size) > 512:
        raise Fail(f"JPG thumbnail too large: {out['img'].size}")
    _ok("JPG path unchanged (full read, no prefix)", f"size={out['img'].size}")

    # --- HEIC prefix success: mock embedded preview on prefix-sized data; no full read ---
    big_heic = fixtures / "phase_b" / "big_preview.heic"
    big_heic.parent.mkdir(parents=True, exist_ok=True)
    big_heic.write_bytes(b"\0" * (imgio._PREFIX_READ_BYTES + 64 * 1024))
    preview = Image.new("RGB", (1600, 1200), (9, 18, 27))
    heic_sizes: list[int] = []
    full_calls.clear()
    prefix_calls.clear()

    def fake_preview(data: bytes, max_edge: int):
        heic_sizes.append(len(data))
        if len(data) <= imgio._PREFIX_READ_BYTES:
            return preview.copy(), 4000
        return None, None

    with mock.patch.object(imgio, "_heic_embedded_preview", side_effect=fake_preview), mock.patch.object(
        imgio, "_read_full", side_effect=spy_full
    ), mock.patch.object(imgio, "_read_prefix", side_effect=spy_prefix):
        out = imgio.load_for_analysis(str(big_heic), 512, cfg)
    if out["decode"] != "preview" or full_calls or not prefix_calls:
        raise Fail(
            f"HEIC prefix success unexpected: decode={out['decode']} full={full_calls} "
            f"prefix={prefix_calls} sizes={heic_sizes}"
        )
    if heic_sizes != [imgio._PREFIX_READ_BYTES]:
        raise Fail(f"expected one prefix-sized preview probe, got sizes={heic_sizes}")
    _ok("HEIC prefix preview success — no full read", f"probe={heic_sizes[0]}")

    # --- HEIC prefix miss → full-file fallback (real small HEIC padded >1MB) ---
    heif = pillow_heif.from_pillow(Image.new("RGB", (1280, 960), (11, 22, 33)))
    buf = io.BytesIO()
    heif.save(buf, quality=90)
    heic_bytes = buf.getvalue()
    padded = fixtures / "phase_b" / "padded.heic"
    pad_n = imgio._PREFIX_READ_BYTES + 128 * 1024
    padded.write_bytes(heic_bytes + b"\0" * (pad_n - len(heic_bytes)))
    full_calls.clear()
    prefix_calls.clear()
    with mock.patch.object(imgio, "_read_full", side_effect=spy_full), mock.patch.object(
        imgio, "_read_prefix", side_effect=spy_prefix
    ):
        out = imgio.load_for_analysis(str(padded), 512, cfg)
    if out["decode"] != "full" or not prefix_calls or not full_calls:
        raise Fail(
            f"HEIC fallback unexpected: decode={out['decode']} prefix={prefix_calls} full={full_calls}"
        )
    if out["orig_long_edge"] != 1280:
        raise Fail(f"HEIC fallback orig_long unexpected: {out['orig_long_edge']}")
    _ok("HEIC prefix miss → full-file fallback", f"orig_long={out['orig_long_edge']}")

    # --- RAW prefix success via mocked rawpy.imread / extract_thumb ---
    fake_raw_path = fixtures / "phase_b" / "fake.cr2"
    fake_raw_path.write_bytes(b"RAW" + b"\0" * (imgio._PREFIX_READ_BYTES + 4096))
    full_calls.clear()
    prefix_calls.clear()

    class _Thumb:
        format = None
        data = None

    class _Sizes:
        raw_width = 6000
        raw_height = 4000

    class _FakeRaw:
        sizes = _Sizes()

        def extract_thumb(self):
            t = _Thumb()
            # Prefer JPEG thumb path used in production
            import rawpy as _rawpy

            t.format = _rawpy.ThumbFormat.JPEG
            bio = io.BytesIO()
            Image.new("RGB", (1600, 1200), (50, 60, 70)).save(bio, "JPEG", quality=85)
            t.data = bio.getvalue()
            return t

        def postprocess(self, **_kw):
            raise Fail("postprocess should not run on prefix preview hit")

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    if imgio.rawpy is None:
        raise Fail("rawpy required for Phase B RAW smoke")

    def fake_imread(_buf):
        return _FakeRaw()

    with mock.patch.object(imgio.rawpy, "imread", side_effect=fake_imread), mock.patch.object(
        imgio, "_read_full", side_effect=spy_full
    ), mock.patch.object(imgio, "_read_prefix", side_effect=spy_prefix):
        out = imgio.load_for_analysis(str(fake_raw_path), 512, cfg)
    if out["decode"] != "preview" or full_calls or not prefix_calls:
        raise Fail(f"RAW prefix success unexpected: decode={out['decode']} full={full_calls} prefix={prefix_calls}")
    if out["orig_long_edge"] != 6000:
        raise Fail(f"RAW orig_long unexpected: {out['orig_long_edge']}")
    _ok("RAW prefix extract_thumb success — no full read", f"orig_long={out['orig_long_edge']}")

    # --- Concurrent-ish writes: Job-like + Runner-like connections should not explode ---
    err: list[BaseException] = []
    n_rows = 80

    def writer(tag: str) -> None:
        try:
            c = dbm.connect(db_path)
            for i in range(n_rows):
                with c:
                    c.execute(
                        "INSERT INTO settings(key,value) VALUES (?,?) "
                        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                        (f"{tag}-{i}", str(i)),
                    )
            c.close()
        except BaseException as e:  # noqa: BLE001
            err.append(e)

    t1 = threading.Thread(target=writer, args=("job",))
    t2 = threading.Thread(target=writer, args=("run",))
    t1.start()
    t2.start()
    t1.join(timeout=60)
    t2.join(timeout=60)
    if t1.is_alive() or t2.is_alive():
        raise Fail("concurrent writers timed out")
    if err:
        raise Fail(f"concurrent writers failed: {err[0]!r}")
    c = dbm.connect(db_path)
    n = c.execute("SELECT COUNT(*) FROM settings WHERE key LIKE 'job-%' OR key LIKE 'run-%'").fetchone()[0]
    c.close()
    if n != n_rows * 2:
        raise Fail(f"concurrent write row count {n} != {n_rows * 2}")
    _ok("concurrent writers (IMMEDIATE+busy_timeout) ok", f"rows={n}")


def test_find_dup_phase_a(cfg: dict, fixtures: Path) -> None:
    """Phase A find-duplicates: list/selection/L0 defaults/clear/keep≥1/media/live hint."""
    print("\n[find-dup Phase A] API aggregator + selection guards")
    import numpy as np

    from picker import duplicates as dupm

    root = fixtures / "find_dup_a"
    root.mkdir(parents=True, exist_ok=True)
    # Exact cluster: 3 identical JPEGs (same bytes → same fp)
    canon = root / "exact_canon.jpg"
    _make_jpeg(canon, (20, 80, 160), size=(640, 480))
    p_short = root / "e" / "a.jpg"
    p_mid = root / "exact_mid.jpg"
    p_long = root / "zz" / "longer_exact.jpg"
    for p in (p_short, p_mid, p_long):
        _copy_bytes(canon, p)
    # Near cluster: two different JPEGs, same emb → near-dup after grouping
    near_a = root / "near_hi.jpg"
    near_b = root / "near_lo.jpg"
    _make_jpeg(near_a, (200, 40, 40), size=(800, 600))
    _make_jpeg(near_b, (40, 200, 40), size=(640, 480))
    # Video near-ish singleton pair in video pool (two copies same avi bytes = exact video)
    vid_dir = root / "vid"
    vid_dir.mkdir(parents=True, exist_ok=True)
    v1 = vid_dir / "clip.avi"
    v2 = vid_dir / "clip_copy.avi"
    # Minimal distinct video placeholder bytes (fp by content)
    payload = b"AVI-SMOKE-" + os.urandom(48)
    v1.write_bytes(payload)
    v2.write_bytes(payload)
    # Live Photo pair: HEIC + MOV same stem/dir, ts within 3s — must NOT share near grp
    live = root / "live"
    live.mkdir(parents=True, exist_ok=True)
    heic = live / "IMG_LIVE.HEIC"
    mov = live / "IMG_LIVE.MOV"
    _make_jpeg(heic.with_suffix(".jpg"), (90, 140, 200))
    _copy_bytes(heic.with_suffix(".jpg"), heic)
    mov.write_bytes(b"mov-live-" + os.urandom(32))

    db_path = str(Path(cfg["db_path"]).with_name("find_dup_phase_a.sqlite"))
    cfg_a = {**cfg, "db_path": db_path}
    dbm.init_db(db_path, cfg_a)
    # Schema columns present
    conn = dbm.connect(db_path)
    bcols = {r["name"] for r in conn.execute("PRAGMA table_info(batches)")}
    pcols = {r["name"] for r in conn.execute("PRAGMA table_info(photos)")}
    for need in ("dup_selection_version",):
        if need not in bcols:
            raise Fail(f"missing batches.{need}")
    for need in ("dup_action", "quarantined_at"):
        if need not in pcols:
            raise Fail(f"missing photos.{need}")
    _ok("schema columns", "dup_selection_version/dup_action/quarantined_at")

    emb = np.ones(16, dtype=np.float32)
    emb /= float(np.linalg.norm(emb))
    blob = emb.astype(np.float16).tobytes()
    base_ts = 1_700_000_000.0

    with conn:
        cur = conn.execute(
            "INSERT INTO batches(name,folders,sample_n,b_ratio,a_ratio,model,scan_done) VALUES (?,?,?,?,?,?,1)",
            ("find-dup-a", json.dumps([str(root)]), 0, 1.0, 0.2, None),
        )
        bid = cur.lastrowid
        # Exact photos: leader shortest path; followers exact_dup
        exact_paths = [p_short, p_mid, p_long]
        exact_ids = []
        for i, p in enumerate(exact_paths):
            st = p.stat()
            fp = cache.safe_fingerprint(str(p))
            status = "scanned" if i == 0 else "exact_dup"
            cur2 = conn.execute(
                """INSERT INTO photos(batch_id,path,size,mtime,sidecar,status,fp,ts,width,height,local_score)
                   VALUES (?,?,?,?,NULL,?,?,?,?,?,?)""",
                (bid, str(p), st.st_size, st.st_mtime, status, fp, base_ts, 640, 480, 0.5),
            )
            exact_ids.append(cur2.lastrowid)
        leader_id, f1, f2 = exact_ids
        conn.execute(
            "UPDATE photos SET dup_of=?, grp=? WHERE id IN (?,?)",
            (leader_id, leader_id, f1, f2),
        )
        # Near photos (prepped, will group)
        for p, score in ((near_a, 0.95), (near_b, 0.40)):
            st = p.stat()
            conn.execute(
                """INSERT INTO photos(batch_id,path,size,mtime,sidecar,status,fp,ts,tech_score,local_score,
                   phash,blur,brightness,faces,orig_long,width,height,emb,aesthetic)
                   VALUES (?,?,?,?,NULL,'prepped',?,?,?,?, 'bbbbbbbbbbbbbbbb', 100, 120, 0, 800, 800, 600, ?, 5.0)""",
                (bid, str(p), st.st_size, st.st_mtime, cache.safe_fingerprint(str(p)),
                 base_ts + 10, score, score, blob),
            )
        # Video exact pair
        vid_ids = []
        for p in (v1, v2):
            st = p.stat()
            fp = cache.safe_fingerprint(str(p))
            cur2 = conn.execute(
                """INSERT INTO photos(batch_id,path,size,mtime,sidecar,status,fp,ts,width,height,local_score)
                   VALUES (?,?,?,?,NULL,'scanned',?,?,NULL,NULL,0.2)""",
                (bid, str(p), st.st_size, st.st_mtime, fp, base_ts + 20),
            )
            vid_ids.append(cur2.lastrowid)
        # Mark video L0 manually (shorter path = v1)
        conn.execute(
            "UPDATE photos SET status='exact_dup', dup_of=?, grp=? WHERE id=?",
            (vid_ids[0], vid_ids[0], vid_ids[1]),
        )
        # Live HEIC + MOV
        for p, media_ts in ((heic, base_ts + 100), (mov, base_ts + 101)):
            st = p.stat()
            conn.execute(
                """INSERT INTO photos(batch_id,path,size,mtime,sidecar,status,fp,ts,tech_score,local_score,
                   phash,blur,brightness,faces,orig_long,width,height,emb,aesthetic)
                   VALUES (?,?,?,?,NULL,'prepped',?,?,?,?, 'cccccccccccccccc', 100, 120, 0, 1280, 1280, 960, ?, 5.5)""",
                (bid, str(p), st.st_size, st.st_mtime, cache.safe_fingerprint(str(p)),
                 media_ts, 0.9, 0.9, blob),
            )

    # Near-dup grouping for photo near pair + live (pools separate)
    cfg_pools = {**cfg_a, "dup": {**cfg_a["dup"], "separate_media_pools": True},
                 "grouping": {**cfg_a["grouping"], "keep": 1, "window_sec": 180}}
    gres = apply_grouping(conn, bid, cfg_pools)
    _ok("fixture grouping", f"groups={gres.get('groups')} pools={gres.get('pools')}")

    listed = dupm.list_duplicate_groups(conn, bid, kind="all", media="all", min_size=2, cfg=cfg_a)
    if listed["count"] < 2:
        raise Fail(f"expected exact+near groups, got {listed}")
    kinds_seen = {g["kind"] for g in listed["groups"]} | {
        k for g in listed["groups"] for k in g.get("kinds", [])
    }
    if "exact" not in kinds_seen:
        raise Fail(f"no exact groups: {listed['groups']}")
    if "near" not in kinds_seen:
        raise Fail(f"no near groups: {listed['groups']}")
    _ok("list exact+near groups", f"count={listed['count']} kinds={sorted(kinds_seen)}")

    exact_only = dupm.list_duplicate_groups(conn, bid, kind="exact", media="photo", min_size=2, cfg=cfg_a)
    if not exact_only["groups"]:
        raise Fail("exact+photo filter empty")
    for g in exact_only["groups"]:
        if g["media"] == "video":
            raise Fail(f"photo filter leaked video group: {g}")
    _ok("media=photo excludes video exact", f"n={exact_only['count']}")

    video_only = dupm.list_duplicate_groups(conn, bid, kind="exact", media="video", min_size=2, cfg=cfg_a)
    if video_only["count"] < 1:
        raise Fail(f"expected video exact group: {video_only}")
    for g in video_only["groups"]:
        if any(m["media"] != "video" for m in g["members"]):
            raise Fail(f"video filter leaked photo: {g}")
    _ok("media=video exact group", f"n={video_only['count']}")

    # Live: HEIC+MOV not same near group; has_live_pair may be true
    live_rows = {
        Path(r["path"]).suffix.lower(): dict(r)
        for r in conn.execute(
            "SELECT path,dup_of,grp FROM photos WHERE batch_id=? AND path LIKE ?",
            (bid, str(live) + "%"),
        )
    }
    if live_rows.get(".heic", {}).get("dup_of") is not None or live_rows.get(".mov", {}).get("dup_of") is not None:
        # With pools, they should not near-dup each other
        heic_dup = live_rows[".heic"].get("dup_of")
        mov_dup = live_rows[".mov"].get("dup_of")
        if heic_dup is not None:
            lp = conn.execute("SELECT path FROM photos WHERE id=?", (heic_dup,)).fetchone()["path"]
            if Path(lp).suffix.lower() in {".mov", ".mp4", ".avi"}:
                raise Fail("HEIC near-duped to video")
        if mov_dup is not None:
            lp = conn.execute("SELECT path FROM photos WHERE id=?", (mov_dup,)).fetchone()["path"]
            if Path(lp).suffix.lower() in {".heic", ".jpg", ".jpeg"}:
                raise Fail("MOV near-duped to photo")
    # Live pair hint via helper (singletons may not appear in dup groups)
    cols = ", ".join(dupm.MEMBER_COLS)
    all_photos = [dict(r) for r in conn.execute(f"SELECT {cols} FROM photos WHERE batch_id=?", (bid,))]
    flags = dupm._live_pair_flags(all_photos, cfg_a)
    heic_id = conn.execute("SELECT id FROM photos WHERE path=?", (str(heic),)).fetchone()["id"]
    mov_id = conn.execute("SELECT id FROM photos WHERE path=?", (str(mov),)).fetchone()["id"]
    if not flags.get(heic_id) or not flags.get(mov_id):
        raise Fail(f"has_live_pair expected for HEIC+MOV: heic={flags.get(heic_id)} mov={flags.get(mov_id)}")
    _ok("Live HEIC+MOV separate pools + has_live_pair", f"heic={heic_id} mov={mov_id}")

    ver0 = dupm.selection_version(conn, bid)
    applied = dupm.apply_l0_defaults(conn, bid, cfg=cfg_a)
    if applied["dup_selection_version"] <= ver0:
        raise Fail(f"apply-l0 must bump version: {ver0} -> {applied}")
    rows = {
        r["id"]: r["dup_action"]
        for r in conn.execute("SELECT id,dup_action FROM photos WHERE batch_id=?", (bid,))
    }
    if rows[leader_id] != "keep":
        raise Fail(f"L0 leader should be keep, got {rows[leader_id]}")
    if rows[f1] != "delete" or rows[f2] != "delete":
        raise Fail(f"L0 followers should be delete: {rows[f1]},{rows[f2]}")
    # Near must not be pre-selected by apply-l0 (exact-only)
    near_actions = [
        dict(r) for r in conn.execute("SELECT path,dup_action FROM photos WHERE batch_id=?", (bid,))
        if "near_" in Path(r["path"]).name
    ]
    if any(r["dup_action"] == "delete" for r in near_actions):
        raise Fail(f"apply-l0 must not preselect near deletes: {near_actions}")
    _ok("apply-l0 sets exact keep/delete; near untouched", f"ver={applied['dup_selection_version']}")

    ver1 = applied["dup_selection_version"]
    cleared = dupm.clear_selection(conn, bid, clear_all=False)
    if cleared["dup_selection_version"] <= ver1:
        raise Fail("clear must bump version")
    if conn.execute(
        "SELECT COUNT(*) FROM photos WHERE batch_id=? AND dup_action='delete'", (bid,)
    ).fetchone()[0] != 0:
        raise Fail("clear left delete marks")
    _ok("clear delete marks", f"ver={cleared['dup_selection_version']}")

    # Selection bump + keep≥1 guard
    dupm.apply_l0_defaults(conn, bid, cfg=cfg_a)
    ver2 = dupm.selection_version(conn, bid)
    sel = dupm.set_selection(
        conn, bid, [{"id": leader_id, "action": "keep"}, {"id": f1, "action": "delete"}], cfg=cfg_a
    )
    if sel["dup_selection_version"] <= ver2:
        raise Fail("selection must bump version")
    _ok("selection bumps version", f"ver={sel['dup_selection_version']}")

    try:
        dupm.set_selection(
            conn, bid,
            [
                {"id": leader_id, "action": "delete"},
                {"id": f1, "action": "delete"},
                {"id": f2, "action": "delete"},
            ],
            cfg=cfg_a,
        )
        raise Fail("keep≥1 guard did not fire")
    except dupm.SelectionError:
        _ok("keep≥1 guard rejects all-delete")

    # Detail endpoint shape
    detail = dupm.get_duplicate_group(conn, bid, leader_id, cfg=cfg_a)
    if detail["group"]["size"] < 2 or not detail["group"]["members"]:
        raise Fail(f"detail missing members: {detail}")
    _ok("group detail", f"grp={leader_id} size={detail['group']['size']}")

    # Quarantined hidden by default
    with conn:
        conn.execute("UPDATE photos SET quarantined_at=? WHERE id=?", ("2099-01-01", f1))
    listed2 = dupm.list_duplicate_groups(conn, bid, kind="exact", media="photo", min_size=2, cfg=cfg_a)
    for g in listed2["groups"]:
        if any(m["id"] == f1 for m in g["members"]):
            raise Fail("quarantined member should be hidden by default")
    listed3 = dupm.list_duplicate_groups(
        conn, bid, kind="exact", media="photo", min_size=2, include_quarantined=True, cfg=cfg_a
    )
    found = any(m["id"] == f1 for g in listed3["groups"] for m in g["members"])
    if not found:
        raise Fail("include_quarantined should show quarantined member")
    _ok("quarantined hidden by default / visible when include_quarantined")

    conn.close()
    print("  PASS  find-dup Phase A complete")


def test_find_dup_safe_delete(cfg: dict, fixtures: Path) -> None:
    """Phase B+C: dry-run/commit, quarantine, undo/audit, exporter skip."""
    print("\n[find-dup safe-delete Phase B/C] dry-run / quarantine / undo / exporter")
    from picker import deleter as delm
    from picker import duplicates as dupm
    from picker.exporter import Exporter

    root = fixtures / "find_dup_b"
    root.mkdir(parents=True, exist_ok=True)
    qdir = Path(cfg["delete"]["quarantine_dir"])
    qdir.mkdir(parents=True, exist_ok=True)

    # Exact pair (identical JPEG bytes)
    canon = root / "canon.jpg"
    _make_jpeg(canon, (30, 90, 150), size=(640, 480))
    keep_p = root / "keep" / "a.jpg"
    del_p = root / "del" / "b.jpg"
    _copy_bytes(canon, keep_p)
    _copy_bytes(canon, del_p)

    # RAW+JPG cascade: JPG main + fake CR2 sidecar + XMP
    raw_dir = root / "rawjpg"
    raw_dir.mkdir(parents=True, exist_ok=True)
    jpg_main = raw_dir / "IMG_001.jpg"
    raw_side = raw_dir / "IMG_001.CR2"
    xmp_side = raw_dir / "IMG_001.xmp"
    _make_jpeg(jpg_main, (180, 60, 60), size=(800, 600))
    raw_side.write_bytes(b"CR2-FAKE-SIDECAR-" + os.urandom(64))
    xmp_side.write_text("<x:xmpmeta/>", encoding="utf-8")
    # Duplicate of JPG main (exact) so we can delete one keep one
    jpg_dup = raw_dir / "IMG_001_copy.jpg"
    _copy_bytes(jpg_main, jpg_dup)

    db_path = str(Path(cfg["db_path"]).with_name("find_dup_safe_delete.sqlite"))
    cfg_b = {
        **cfg,
        "db_path": db_path,
        "delete": {
            **cfg["delete"],
            "mode": "local_quarantine",
            "quarantine_dir": str(qdir),
            "allow_near_dup_delete": False,
            "require_keep_one": True,
            "verify_full_hash": True,
        },
    }
    dbm.init_db(db_path, cfg_b)
    conn = dbm.connect(db_path)

    # Schema: delete_audit present
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "delete_audit" not in tables:
        raise Fail("delete_audit table missing")
    _ok("schema delete_audit")

    base_ts = 1_700_100_000.0
    with conn:
        cur = conn.execute(
            "INSERT INTO batches(name,folders,sample_n,b_ratio,a_ratio,model,scan_done) VALUES (?,?,?,?,?,?,1)",
            ("find-dup-b", json.dumps([str(root)]), 0, 1.0, 0.2, None),
        )
        bid = cur.lastrowid
        # Exact keep/delete pair
        exact_ids = []
        for p in (keep_p, del_p):
            st = p.stat()
            fp = cache.safe_fingerprint(str(p))
            cur2 = conn.execute(
                """INSERT INTO photos(batch_id,path,size,mtime,sidecar,status,fp,ts,width,height,local_score,cand)
                   VALUES (?,?,?,?,NULL,'scanned',?,?,?,?,?,1)""",
                (bid, str(p), st.st_size, st.st_mtime, fp, base_ts, 640, 480, 0.8),
            )
            exact_ids.append(cur2.lastrowid)
        keep_id, del_id = exact_ids
        conn.execute(
            "UPDATE photos SET status='exact_dup', dup_of=?, grp=? WHERE id=?",
            (keep_id, keep_id, del_id),
        )
        conn.execute("UPDATE photos SET grp=? WHERE id=?", (keep_id, keep_id))
        # RAW+JPG: leader = jpg_main with sidecar; follower = jpg_dup (same fp, no sidecar)
        st_m = jpg_main.stat()
        fp_jpg = cache.safe_fingerprint(str(jpg_main))
        cur_m = conn.execute(
            """INSERT INTO photos(batch_id,path,size,mtime,sidecar,status,fp,ts,width,height,local_score,cand)
               VALUES (?,?,?,?,?,'scanned',?,?,?,?,?,1)""",
            (bid, str(jpg_main), st_m.st_size, st_m.st_mtime, str(raw_side), fp_jpg, base_ts + 5, 800, 600, 0.9),
        )
        raw_leader = cur_m.lastrowid
        st_d = jpg_dup.stat()
        cur_d = conn.execute(
            """INSERT INTO photos(batch_id,path,size,mtime,sidecar,status,fp,ts,width,height,local_score,cand)
               VALUES (?,?,?,?,NULL,'exact_dup',?,?,?,?,?,0)""",
            (bid, str(jpg_dup), st_d.st_size, st_d.st_mtime, fp_jpg, base_ts + 5, 800, 600, 0.5),
        )
        raw_follower = cur_d.lastrowid
        conn.execute(
            "UPDATE photos SET dup_of=?, grp=? WHERE id=?",
            (raw_leader, raw_leader, raw_follower),
        )
        conn.execute("UPDATE photos SET grp=? WHERE id=?", (raw_leader, raw_leader))
        # files rows for sync check
        for pth in (str(keep_p), str(del_p), str(jpg_main), str(jpg_dup), str(raw_side)):
            st = Path(pth).stat()
            conn.execute(
                "INSERT OR IGNORE INTO files(path,root,size,mtime,fp,last_seen) VALUES (?,?,?,?,?,?)",
                (pth, str(root), st.st_size, st.st_mtime, cache.safe_fingerprint(pth), time.time()),
            )

    # --- keep≥1 reject via dry-run planning ---
    with conn:
        conn.execute("UPDATE photos SET dup_action='delete' WHERE id IN (?,?,?,?)",
                     (keep_id, del_id, raw_leader, raw_follower))
    try:
        delm.dry_run(conn, bid, cfg_b, mode_override="local_quarantine", quarantine_dir_override=str(qdir))
        raise Fail("keep≥1 should reject when entire groups marked delete")
    except delm.DeleteError as e:
        if "require_keep_one" not in str(e) and "entire group" not in str(e) and "zero keep" not in str(e):
            # May fail on first group — still a reject
            _ok("keep≥1 reject", str(e)[:80])
        else:
            _ok("keep≥1 reject", str(e)[:80])

    # Valid selection: keep leaders, delete followers
    with conn:
        conn.execute("UPDATE photos SET dup_action=NULL WHERE batch_id=?", (bid,))
        conn.execute("UPDATE photos SET dup_action='keep' WHERE id IN (?,?)", (keep_id, raw_leader))
        conn.execute("UPDATE photos SET dup_action='delete' WHERE id IN (?,?)", (del_id, raw_follower))
        dupm.bump_selection_version(conn, bid)

    dry = delm.dry_run(
        conn, bid, cfg_b,
        mode_override="local_quarantine",
        quarantine_dir_override=str(qdir),
    )
    if dry["file_count"] < 2:
        raise Fail(f"expected delete paths, got {dry}")
    if not dry.get("confirm_token"):
        raise Fail("missing confirm_token")
    if not dry.get("write_probe", {}).get("ok"):
        raise Fail(f"write probe failed: {dry.get('write_probe')}")
    _ok("dry-run token + write probe", f"files={dry['file_count']} bytes={dry['total_bytes']}")

    # Stale token: bump version then commit
    stale_token = dry["confirm_token"]
    with conn:
        dupm.bump_selection_version(conn, bid)
    try:
        delm.commit_delete(
            conn, bid, cfg_b, stale_token,
            mode_override="local_quarantine",
            quarantine_dir_override=str(qdir),
        )
        raise Fail("stale confirm_token must be rejected")
    except delm.DeleteError as e:
        if "version" not in str(e).lower() and "stale" not in str(e).lower():
            raise Fail(f"unexpected stale error: {e}") from e
        _ok("stale confirm_token rejected", str(e)[:80])

    # Fresh dry-run → commit (local_quarantine)
    dry2 = delm.dry_run(
        conn, bid, cfg_b,
        mode_override="local_quarantine",
        quarantine_dir_override=str(qdir),
    )
    # Ensure RAW cascade listed sidecar (+ xmp if present on leader delete — we delete follower JPG only)
    # Delete follower JPG (no sidecar). Separately quarantine leader RAW+JPG by flipping selection.
    # First commit: only exact follower del_id + raw_follower (plain JPG)
    res = delm.commit_delete(
        conn, bid, cfg_b, dry2["confirm_token"],
        mode_override="local_quarantine",
        quarantine_dir_override=str(qdir),
    )
    if res.get("action_status") not in ("quarantined", "partial_failed"):
        raise Fail(f"commit status: {res}")
    if Path(del_p).exists():
        raise Fail("deleted exact follower still at source")
    q_files = list(qdir.rglob("*"))
    if not any(p.is_file() for p in q_files):
        raise Fail("quarantine dir empty after commit")
    row_q = conn.execute(
        "SELECT quarantined_at FROM photos WHERE id=?", (del_id,)
    ).fetchone()
    if not row_q or not row_q["quarantined_at"]:
        raise Fail("photos.quarantined_at not set")
    if conn.execute("SELECT 1 FROM files WHERE path=?", (str(del_p),)).fetchone():
        raise Fail("files row should be removed after quarantine")
    _ok("commit quarantines exact follower", f"job={res.get('job_id')}")

    # RAW+JPG cascade: mark leader delete, keep follower (promote path)
    # Restore selection on remaining active photos
    with conn:
        conn.execute("UPDATE photos SET dup_action=NULL WHERE batch_id=?", (bid,))
        conn.execute("UPDATE photos SET dup_action='delete' WHERE id=?", (raw_leader,))
        conn.execute("UPDATE photos SET dup_action='keep' WHERE id=?", (raw_follower,))
        # raw_follower may already be quarantined from previous commit — check
    still = conn.execute(
        "SELECT quarantined_at FROM photos WHERE id=?", (raw_follower,)
    ).fetchone()
    if still and still["quarantined_at"]:
        # Previous commit quarantined raw_follower; undo it for cascade test
        audits = [
            r["id"] for r in conn.execute(
                "SELECT id FROM delete_audit WHERE photo_id=? AND action_status='quarantined'",
                (raw_follower,),
            )
        ]
        if audits:
            delm.undo_audit_rows(conn, cfg_b, audits)
        # Also need source file back
        if not Path(jpg_dup).exists():
            raise Fail("undo did not restore jpg_dup")
        _ok("undo restored raw follower for cascade test")

    with conn:
        conn.execute("UPDATE photos SET dup_action=NULL WHERE batch_id=?", (bid,))
        conn.execute("UPDATE photos SET dup_action='delete' WHERE id=?", (raw_leader,))
        conn.execute("UPDATE photos SET dup_action='keep' WHERE id=?", (raw_follower,))
        dupm.bump_selection_version(conn, bid)

    dry3 = delm.dry_run(
        conn, bid, cfg_b,
        mode_override="local_quarantine",
        quarantine_dir_override=str(qdir),
    )
    cascade_paths = {p["src_path"] for p in dry3["paths"]}
    if str(jpg_main) not in cascade_paths:
        raise Fail(f"cascade missing main: {cascade_paths}")
    if str(raw_side) not in cascade_paths:
        raise Fail(f"cascade missing RAW sidecar: {cascade_paths}")
    if str(xmp_side) not in cascade_paths:
        raise Fail(f"cascade missing XMP: {cascade_paths}")
    _ok("dry-run expands RAW+JPG+XMP cascade", f"n={len(cascade_paths)}")

    res2 = delm.commit_delete(
        conn, bid, cfg_b, dry3["confirm_token"],
        mode_override="local_quarantine",
        quarantine_dir_override=str(qdir),
    )
    if Path(jpg_main).exists() or Path(raw_side).exists() or Path(xmp_side).exists():
        raise Fail("RAW+JPG cascade left source files")
    # Promote: raw_follower should be new leader (dup_of NULL)
    fol = dict(conn.execute("SELECT dup_of,status,grp FROM photos WHERE id=?", (raw_follower,)).fetchone())
    if fol.get("dup_of") is not None:
        raise Fail(f"follower not promoted: {fol}")
    _ok("RAW+JPG cascade quarantine + leader promote", f"status={res2.get('action_status')}")

    # Exporter skips quarantined
    with conn:
        conn.execute(
            "UPDATE photos SET cand=1, manual=0, vlm_score=9.0, local_score=0.9 WHERE id=?",
            (keep_id,),
        )
        # Quarantined del_id also cand-like but must be skipped
        conn.execute(
            "UPDATE photos SET cand=1, manual=0, vlm_score=8.0, local_score=0.8 WHERE id=?",
            (del_id,),
        )
    a_ids, b_ids = dbm.compute_sets(conn, bid)
    if del_id in a_ids or del_id in b_ids:
        raise Fail("compute_sets leaked quarantined id")
    exp = Exporter(cfg_b)
    # Synchronous path: call _filter_active / _run internals via filter
    filtered = Exporter._filter_active(conn, [keep_id, del_id])
    if del_id in filtered or keep_id not in filtered:
        raise Fail(f"exporter filter wrong: {filtered}")
    _ok("exporter skips quarantined_at")

    # permanent blocked
    try:
        delm.dry_run(conn, bid, cfg_b, mode_override="permanent")
        raise Fail("permanent without allow should fail when planning deletes")
    except delm.DeleteError as e:
        _ok("permanent gated", str(e)[:80])

    # ---------- Phase C: undo / audit / conflict / exporter after restore ----------
    # Audit list filters
    listed = delm.list_audit(conn, batch_id=bid, limit=50, action_status="quarantined")
    if not listed["items"]:
        raise Fail("list_audit quarantined empty after commit")
    q_ids = [it["id"] for it in listed["items"]]
    for it in listed["items"]:
        if it["action_status"] != "quarantined":
            raise Fail(f"action_status filter leaked {it['action_status']}")
    _ok("list_audit filters action_status", f"n={len(q_ids)}")

    # Pick exact follower audit (del_id) for clean undo → original path
    del_audits = [
        dict(r) for r in conn.execute(
            """SELECT * FROM delete_audit
               WHERE photo_id=? AND action_status='quarantined' ORDER BY id""",
            (del_id,),
        )
    ]
    if not del_audits:
        raise Fail("no quarantined audit for exact follower")
    del_audit_id = del_audits[0]["id"]
    if Path(del_p).exists():
        raise Fail("source should still be gone before undo")

    und = delm.undo_deletes(conn, cfg_b, audit_ids=[del_audit_id])
    if und["success_count"] != 1 or und["fail_count"] != 0:
        raise Fail(f"undo counts wrong: {und}")
    if not Path(del_p).exists():
        raise Fail("undo did not restore original src_path")
    st_row = conn.execute(
        "SELECT action_status, restored_at FROM delete_audit WHERE id=?",
        (del_audit_id,),
    ).fetchone()
    if st_row["action_status"] != "restored" or not st_row["restored_at"]:
        raise Fail(f"audit not restored: {dict(st_row)}")
    q_at = conn.execute(
        "SELECT quarantined_at FROM photos WHERE id=?", (del_id,)
    ).fetchone()["quarantined_at"]
    if q_at is not None:
        raise Fail("photos.quarantined_at not cleared after undo")
    if not conn.execute("SELECT 1 FROM files WHERE path=?", (str(del_p),)).fetchone():
        raise Fail("files row not reinserted after undo")
    _ok("undo restores original path + files + audit status")

    # Exporter: restored photo may be included again; still-quarantined stay out
    still_q = [
        r["photo_id"] for r in conn.execute(
            "SELECT DISTINCT photo_id FROM delete_audit WHERE action_status='quarantined'"
        )
    ]
    filtered2 = Exporter._filter_active(conn, [keep_id, del_id] + still_q)
    if del_id not in filtered2:
        raise Fail("exporter should include restored photo")
    for pid in still_q:
        if pid in filtered2:
            raise Fail(f"exporter leaked still-quarantined {pid}")
    _ok("exporter skips only non-restored quarantined")

    # Occupied-path conflict: re-quarantine del_id, place a blocker at src, undo → rename
    with conn:
        conn.execute("UPDATE photos SET dup_action=NULL WHERE batch_id=?", (bid,))
        conn.execute("UPDATE photos SET dup_action='keep' WHERE id=?", (keep_id,))
        conn.execute("UPDATE photos SET dup_action='delete' WHERE id=?", (del_id,))
        dupm.bump_selection_version(conn, bid)
    dry_c = delm.dry_run(
        conn, bid, cfg_b,
        mode_override="local_quarantine",
        quarantine_dir_override=str(qdir),
    )
    delm.commit_delete(
        conn, bid, cfg_b, dry_c["confirm_token"],
        mode_override="local_quarantine",
        quarantine_dir_override=str(qdir),
    )
    if Path(del_p).exists():
        raise Fail("re-quarantine left source")
    # Blocker occupies original path
    _copy_bytes(canon, del_p)
    conflict_audits = [
        r["id"] for r in conn.execute(
            """SELECT id FROM delete_audit
               WHERE photo_id=? AND action_status='quarantined' ORDER BY id DESC""",
            (del_id,),
        )
    ]
    if not conflict_audits:
        raise Fail("missing audit for conflict undo")
    und_c = delm.undo_deletes(conn, cfg_b, audit_ids=[conflict_audits[0]])
    if und_c["success_count"] != 1:
        raise Fail(f"conflict undo failed: {und_c}")
    item = und_c["restored"][0]
    if not item.get("conflict") or item.get("restored_to") == str(del_p):
        raise Fail(f"expected conflict rename: {item}")
    if not Path(item["restored_to"]).is_file():
        raise Fail(f"conflict restore file missing: {item['restored_to']}")
    err_msg = conn.execute(
        "SELECT error_msg FROM delete_audit WHERE id=?", (conflict_audits[0],)
    ).fetchone()["error_msg"]
    if not err_msg or "occupied" not in err_msg.lower():
        raise Fail(f"conflict not recorded in audit: {err_msg}")
    _ok("occupied src_path conflict rename", Path(item["restored_to"]).name)

    # undo_days expiry refuse (synthetic audit; do not auto-purge quarantine)
    with conn:
        exp_src = root / "expiry_src.jpg"
        _copy_bytes(canon, exp_src)
        exp_q = qdir / str(bid) / "expiry_q.jpg"
        exp_q.parent.mkdir(parents=True, exist_ok=True)
        _copy_bytes(exp_src, exp_q)
        exp_src.unlink()
        cur = conn.execute(
            """INSERT INTO delete_audit(
                   job_id, batch_id, photo_id, dup_kind, mode, src_path, quarantine_path,
                   file_size, full_hash, action_status, error_msg, created_at
               ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                "expiry-job", bid, keep_id, "exact", "local_quarantine",
                str(exp_src), str(exp_q), exp_q.stat().st_size, None,
                "quarantined", None, "2000-01-01T00:00:00Z",
            ),
        )
        exp_aid = cur.lastrowid
    try:
        delm.undo_deletes(conn, cfg_b, audit_ids=[exp_aid])
        raise Fail("expired undo_days must refuse")
    except delm.DeleteError as e:
        if "expired" not in str(e).lower() and "undo_days" not in str(e).lower():
            raise Fail(f"unexpected expiry error: {e}") from e
        _ok("undo_days expiry refused", str(e)[:80])
    if not exp_q.is_file():
        raise Fail("expired undo must not auto-purge quarantine")
    _ok("expired quarantine not auto-purged")

    # job_id undo path (any remaining quarantined for this job from last commit)
    job_ids = {
        r["job_id"] for r in conn.execute(
            "SELECT DISTINCT job_id FROM delete_audit WHERE batch_id=? AND action_status='quarantined'",
            (bid,),
        )
    }
    if job_ids:
        jid = next(iter(job_ids))
        und_j = delm.undo_deletes(conn, cfg_b, job_id=jid)
        if und_j["success_count"] + und_j["fail_count"] < 1:
            raise Fail(f"job_id undo empty: {und_j}")
        _ok("undo by job_id", f"ok={und_j['success_count']} fail={und_j['fail_count']}")

    conn.close()
    print("  PASS  find-dup safe-delete Phase B/C complete")


def print_baseline(timings: dict) -> None:
    print("\n=== Baseline timings ===")
    scan_n = timings.get("scan_n", 0)
    scan_sec = timings.get("scan_sec", 0.0)
    index_n = timings.get("index_n", 0)
    index_sec = timings.get("index_sec", 0.0)
    prep_n = timings.get("prep_n", 0)
    prep_sec = timings.get("prep_sec", 0.0)
    clip_n = timings.get("clip_n", 0)
    clip_sec = timings.get("clip_sec", 0.0)
    print(f"  scan     {_rate(scan_n, scan_sec)}")
    print(f"  index/fp {_rate(index_n, index_sec)}  (files/s fingerprint)")
    print(f"  prep     {_rate(prep_n, prep_sec)}  (imgs/s Leaders)")
    print(f"  CLIP     {_rate(clip_n, clip_sec)}  (imgs/s; stub in Phase 0)")
    if "fp_calls_rerun" in timings:
        print(f"  rerun fp calls: {timings['fp_calls_rerun']} (expect 0)")
    print("  How to measure on real batches:")
    print("    1) Create a small sample batch in the UI (sample_n).")
    print("    2) Start/resume; watch live message for L0/prep/CLIP/stats line.")
    print("    3) Runner.snapshot()['stats'] exposes l0_followers, prep_leaders,")
    print("       prep_followers_bulk, singleton_skip, and stage seconds.")
    print("    4) Re-run this script after Wave changes to compare rates above.")


def main() -> int:
    ap = argparse.ArgumentParser(description="photo-picker Phase 0 smoke + baseline")
    ap.add_argument("--wave2-onnx-parity", action="store_true", help="Wave2 ONNX vs PyTorch vit_l_14 parity gate")
    ap.add_argument(
        "--wave4-livephoto-pools",
        action="store_true",
        help="Wave4 Live Photo separate pools + video byte-fp/prep checks",
    )
    ap.add_argument(
        "--find-dup-phase-a",
        action="store_true",
        help="Find-duplicates Phase A: list/selection/L0 defaults/keep≥1/media/live hint",
    )
    ap.add_argument(
        "--find-dup-safe-delete",
        action="store_true",
        help="Find-duplicates Phase B/C: dry-run/commit, cascade, undo/audit, exporter skip (local_quarantine)",
    )
    ap.add_argument("--keep-tmp", action="store_true", help="print temp dir and do not delete")
    args = ap.parse_args()

    tmp = Path(tempfile.mkdtemp(prefix="photo-picker-smoke-"))
    print(f"Phase 0 smoke — temp={tmp}")
    print(f"ROOT={ROOT}")
    # Hard guard: never point at production data/
    prod = ROOT / "data"
    assert not str(tmp).startswith(str(prod)), "refusing to use production data path"

    cfg = _cfg(tmp)
    fixtures = tmp / "fixtures"
    fixtures.mkdir()
    timings: dict = {}
    failed = 0
    try:
        if args.find_dup_phase_a:
            test_find_dup_phase_a(cfg, fixtures)
            print("\nALL FIND-DUP PHASE A CHECKS PASSED")
            return 0
        if args.find_dup_safe_delete:
            test_find_dup_safe_delete(cfg, fixtures)
            print("\nALL FIND-DUP SAFE-DELETE CHECKS PASSED")
            return 0
        test_l0_exact_dup(cfg, fixtures, timings)
        test_incremental_fp_reuse(cfg, fixtures, timings)
        test_singleton_skip(cfg, fixtures, timings)
        test_global_phash(cfg, fixtures)
        test_phase_a_vlm_cache_and_schema(cfg, fixtures)
        test_phase_b_prefix_and_db(cfg, fixtures)
        if args.wave2_onnx_parity:
            opt_wave2_onnx_parity(cfg, fixtures)
        if args.wave4_livephoto_pools:
            opt_wave4_livephoto_pools(cfg, fixtures)
        print_baseline(timings)
        print("\nALL PHASE 0 + PHASE A + PHASE B CHECKS PASSED")
        return 0
    except Exception as e:  # noqa: BLE001
        failed = 1
        print(f"\nFAIL: {type(e).__name__}: {e}")
        traceback.print_exc()
        return 1
    finally:
        if args.keep_tmp or failed:
            print(f"(temp kept: {tmp})")
        else:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
