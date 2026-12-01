"""相似照片分組: 短時間內連拍/姿勢略不同的照片歸為一組, 每組只保留最好的 1~2 張。
相似度優先用 CLIP 特徵 (餘弦相似度), 沒有特徵時退回 pHash。

Live Photo 防護: separate_media_pools 時照片池與影片池分別 union-find, 禁止跨池合併。
可選 dup.global_phash: 各池內跨時間窗以代表 pHash Hamming ≤ N 合併（預設關；不加大 window_sec）。
"""
import math

import numpy as np

from .imgio import is_video


def emb_to_blob(v) -> bytes:
    return np.asarray(v, dtype=np.float16).tobytes()


def blob_to_emb(b):
    if not b:
        return None
    return np.frombuffer(b, dtype=np.float16).astype(np.float32)


def _hamming(a: dict, b: dict) -> int | None:
    """pHash Hamming；任一方缺 phash 則回傳 None（不可合併）。"""
    if not a.get("has_phash") or not b.get("has_phash"):
        return None
    return bin(a["h"] ^ b["h"]).count("1")


def _sim(a: dict, b: dict, ham_thr: int):
    """回傳 (相似度 0~1)。無特徵時用 pHash: 距離<=門檻 視為 1.0, 否則 0.0。"""
    if a["emb"] is not None and b["emb"] is not None:
        return float(a["emb"] @ b["emb"])
    dist = _hamming(a, b)
    if dist is None:
        return 0.0
    return 1.0 if dist <= ham_thr else 0.0


def group_items(
    items: list[dict],
    sim_thr: float,
    near_dup: float,
    keep: int,
    window: float,
    max_span: float,
    ham_thr: int,
    global_phash: bool = False,
    global_ham: int = 2,
):
    """items 需依 ts 排序, 每筆含 id/ts/h/emb/score（可選 has_phash）。
    回傳 (groups: list[list[item]] 組內依分數由高到低, kept: set[id], global_merges: int)。

    global_phash: 在時間窗 union-find 之後，同池內再以 pHash Hamming ≤ global_ham
    做跨時間合併（忽略 window_sec / max_span）。不跨媒體池。
    """
    n = len(items)
    parent = list(range(n))
    lo = [it["ts"] for it in items]
    hi = [it["ts"] for it in items]

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i in range(n):
        j = i - 1
        while j >= 0 and items[i]["ts"] - items[j]["ts"] <= window:
            if _sim(items[i], items[j], ham_thr) >= sim_thr:
                ri, rj = find(i), find(j)
                if ri != rj and max(hi[ri], hi[rj]) - min(lo[ri], lo[rj]) <= max_span:
                    parent[rj] = ri  # 限制單一組的時間跨度, 避免長串連續場景被連成一大組
                    lo[ri], hi[ri] = min(lo[ri], lo[rj]), max(hi[ri], hi[rj])
            j -= 1

    global_merges = 0
    if global_phash and global_ham >= 0:
        # 跨年壓縮副本等：只看代表 pHash，不靠加大 window_sec
        for i in range(n):
            if not items[i].get("has_phash"):
                continue
            for j in range(i):
                if not items[j].get("has_phash"):
                    continue
                dist = _hamming(items[i], items[j])
                if dist is None or dist > global_ham:
                    continue
                ri, rj = find(i), find(j)
                if ri == rj:
                    continue
                parent[rj] = ri
                lo[ri], hi[ri] = min(lo[ri], lo[rj]), max(hi[ri], hi[rj])
                global_merges += 1

    buckets: dict[int, list[dict]] = {}
    for i in range(n):
        buckets.setdefault(find(i), []).append(items[i])

    groups, kept = [], set()
    for members in buckets.values():
        members.sort(key=lambda m: -(m["score"] or 0))
        chosen = [members[0]]
        for m in members[1:]:
            if len(chosen) >= keep:
                break
            # 第二張以後必須和已保留的有明顯差異, 否則等於留了兩張一樣的
            if all(_sim(m, c, ham_thr) < near_dup for c in chosen):
                chosen.append(m)
        kept.update(c["id"] for c in chosen)
        groups.append(members)
    return groups, kept, global_merges


def _split_media_pools(items: list[dict], cfg: dict) -> list[list[dict]]:
    """separate_media_pools: 照片／影片分池; 否則單一池。"""
    if not cfg.get("dup", {}).get("separate_media_pools", True):
        return [items]
    photos, videos = [], []
    for it in items:
        if is_video(it.get("path") or ""):
            videos.append(it)
        else:
            photos.append(it)
    pools = []
    if photos:
        pools.append(photos)
    if videos:
        pools.append(videos)
    return pools or [[]]


def apply_grouping(conn, bid: int, cfg: dict, sim=None, keep=None, window=None) -> dict:
    """讀取批次的照片, 分組並更新 dup_of / grp / cand。可隨時重跑, 不需重新評分。

    綁定: 只重算 near-dup (status='prepped')；L0 exact_dup Followers 必須繼續綁在
    Leader (dup_of / grp 不可被清掉)。Leader 的 grp 更新後同步到 Followers。
    Live Photo: separate_media_pools 時 HEIC 與 MOV 不會進同一 union-find。
    """
    g = cfg.get("grouping", {})
    b = conn.execute("SELECT * FROM batches WHERE id=?", (bid,)).fetchone()
    sim = sim if sim is not None else (b["sim"] if b["sim"] is not None else g.get("sim", 0.9))
    keep = keep if keep is not None else (b["keep_n"] if b["keep_n"] is not None else g.get("keep", 2))
    window = window if window is not None else g.get("window_sec", 180)

    rows = conn.execute(
        """SELECT id, path, ts, phash, local_score, emb FROM photos
           WHERE batch_id=? AND status='prepped' AND reject_reason IS NULL ORDER BY ts""",
        (bid,),
    ).fetchall()
    items = [
        {
            "id": r["id"],
            "path": r["path"],
            "ts": r["ts"] or 0,
            "h": int(r["phash"], 16) if r["phash"] else 0,
            "has_phash": bool(r["phash"]),
            "emb": blob_to_emb(r["emb"]),
            "score": r["local_score"],
        }
        for r in rows
    ]

    ham_thr = int(cfg.get("dup_hamming", 6))
    near_dup = float(g.get("near_dup", 0.97))
    max_span = float(g.get("max_span_sec", 300))
    dup_cfg = cfg.get("dup", {}) or {}
    use_global_phash = bool(dup_cfg.get("global_phash", False))
    global_ham = int(dup_cfg.get("global_phash_hamming", 2))
    groups: list[list[dict]] = []
    kept: set = set()
    global_merges = 0
    for pool in _split_media_pools(items, cfg):
        if not pool:
            continue
        # 各池內依 ts 排序 (SQL 已大致排好; 分池後再確保)
        pool = sorted(pool, key=lambda it: (it["ts"], it["id"]))
        g_pool, k_pool, g_merges = group_items(
            pool,
            float(sim),
            near_dup,
            int(keep),
            float(window),
            max_span,
            ham_thr,
            global_phash=use_global_phash,
            global_ham=global_ham,
        )
        groups.extend(g_pool)
        kept.update(k_pool)
        global_merges += g_merges

    drops, grp_map = [], []
    for members in groups:
        top = members[0]["id"]
        for m in members:
            grp_map.append((top, m["id"]))
            if m["id"] not in kept:
                drops.append((top, m["id"]))

    valid = sorted((it for it in items if it["id"] in kept), key=lambda it: -(it["score"] or 0))
    total = conn.execute("SELECT COUNT(*) FROM photos WHERE batch_id=? AND status!='error'", (bid,)).fetchone()[0]
    n_b = max(1, math.ceil(total * (b["b_ratio"] or 0.3)))
    cand = [(it["id"],) for it in valid[:n_b]]

    followers = []
    with conn:
        # 只清 near-dup 參與列; 保留 L0 exact_dup 的 dup_of/grp
        conn.execute(
            "UPDATE photos SET dup_of=NULL, cand=0, grp=NULL WHERE batch_id=? AND status='prepped'",
            (bid,),
        )
        conn.executemany("UPDATE photos SET grp=? WHERE id=?", grp_map)
        conn.executemany("UPDATE photos SET dup_of=? WHERE id=?", drops)
        conn.executemany("UPDATE photos SET cand=1 WHERE id=?", cand)
        # 同步 exact_dup Followers → Leader 目前的 grp; dup_of 維持 Leader
        followers = conn.execute(
            """SELECT id, dup_of FROM photos
               WHERE batch_id=? AND status='exact_dup' AND dup_of IS NOT NULL""",
            (bid,),
        ).fetchall()
        for f in followers:
            leader = conn.execute("SELECT id, grp FROM photos WHERE id=?", (f["dup_of"],)).fetchone()
            if not leader:
                continue
            grp = leader["grp"] if leader["grp"] is not None else leader["id"]
            conn.execute(
                "UPDATE photos SET grp=?, cand=0, dup_of=? WHERE id=?",
                (grp, leader["id"], f["id"]),
            )
    n_photo = sum(1 for it in items if not is_video(it.get("path") or ""))
    n_video = len(items) - n_photo
    return {
        "groups": len(groups),
        "dropped": len(drops),
        "cand": len(cand),
        "sim": sim,
        "keep": keep,
        "has_emb": sum(1 for it in items if it["emb"] is not None),
        "n": len(items),
        "l0_bound": len(followers),
        "pools": 2 if (cfg.get("dup", {}).get("separate_media_pools", True) and n_photo and n_video) else 1,
        "n_photo": n_photo,
        "n_video": n_video,
        "global_phash": use_global_phash,
        "global_phash_hamming": global_ham,
        "global_phash_merges": global_merges,
    }
