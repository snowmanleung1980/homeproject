from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent

# Phase A defaults: onnx runtime; missing keys in yaml still land here.
_AESTHETIC_DEFAULTS = {
    "enabled": True,
    "model": "vit_l_14",
    "runtime": "onnx",
    "onnx_parity_min_cos": 0.999,
    "threads": 6,
    "batch": 8,
    "weight": 0.6,
    "low": 4.0,
    "high": 7.0,
}

# Find-dup Phase B: safe delete / quarantine
_DELETE_DEFAULTS = {
    "mode": "same_share_quarantine",
    "quarantine_dir": "",
    "allow_permanent": False,
    "allow_near_dup_delete": False,
    "require_keep_one": True,
    "verify_full_hash": True,
    "free_space_buffer_ratio": 1.1,
    "undo_days": 14,
}

CONFIRM_TOKEN_TTL_SEC = 900
DELETE_MODES = frozenset({
    "same_share_quarantine",
    "local_quarantine",
    "script_only",
    "permanent",
})


def _apply_defaults(cfg: dict) -> dict:
    a = cfg.setdefault("aesthetic", {})
    if not isinstance(a, dict):
        a = {}
        cfg["aesthetic"] = a
    for key, val in _AESTHETIC_DEFAULTS.items():
        if key not in a or a[key] is None:
            a[key] = val
    d = cfg.setdefault("delete", {})
    if not isinstance(d, dict):
        d = {}
        cfg["delete"] = d
    for key, val in _DELETE_DEFAULTS.items():
        if key not in d or d[key] is None:
            d[key] = val
    return cfg


def load_config() -> dict:
    with open(ROOT / "config.yaml", "r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f) or {}
    _apply_defaults(cfg)
    for key in ("cache_dir", "output_dir", "db_path"):
        p = Path(cfg[key])
        cfg[key] = str(p if p.is_absolute() else ROOT / p)
    # Resolve relative local quarantine_dir against project root
    qd = (cfg.get("delete") or {}).get("quarantine_dir") or ""
    if qd:
        qp = Path(qd)
        if not qp.is_absolute():
            cfg["delete"]["quarantine_dir"] = str(ROOT / qp)
    Path(cfg["cache_dir"], "thumbs").mkdir(parents=True, exist_ok=True)
    Path(cfg["output_dir"]).mkdir(parents=True, exist_ok=True)
    Path(cfg["db_path"]).parent.mkdir(parents=True, exist_ok=True)
    return cfg
