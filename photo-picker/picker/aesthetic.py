"""CLIP 美學評分 (LAION aesthetic predictor: CLIP 影像特徵 + 線性層, 輸出約 1~10 分)。

完全離線 (首次執行會下載 CLIP 權重與 LAION 線性層一次, 之後都在筆電本機)。
Wave 2 / Phase A: aesthetic.runtime = pytorch | onnx（同 vit_l_14）。
預設 onnx；缺檔／ORT 失敗／parity 低於門檻 → 警告並回退 pytorch（不中止批次）。
runtime 變更不改 aes_model 名稱，既有 file_cache embeddings 繼續有效。
"""
from __future__ import annotations

import os
import threading
import urllib.request
import warnings

import numpy as np
import torch
from PIL import Image

LAION_URL = "https://github.com/LAION-AI/aesthetic-predictor/raw/main/sa_0_4_{name}_linear.pth"
MODELS = {  # 設定值 -> (open_clip 名稱, 預訓練, 特徵維度)
    "vit_l_14": ("ViT-L-14", "openai", 768),
    "vit_b_16": ("ViT-B-16", "openai", 512),
    "vit_b_32": ("ViT-B-32", "openai", 512),
}
# CLIP openai 前處理常數（與 open_clip ViT-L-14/openai 一致）
_CLIP_MEAN = (0.48145466, 0.4578275, 0.40821073)
_CLIP_STD = (0.26862954, 0.26130258, 0.27577711)
_ONNX_NAME = "clip_vit_l_14_visual.onnx"
_DEFAULT_PARITY_MIN = 0.999


def _models_dir(cfg: dict) -> str:
    wdir = cfg.get("models_dir") or os.path.join(cfg["cache_dir"], "models")
    os.makedirs(wdir, exist_ok=True)
    return wdir


def _clip_preprocess_torchvision():
    """輕量前處理；ONNX 路徑不必為了 preprocess 載入整個 open_clip 權重。"""
    from torchvision.transforms import CenterCrop, Compose, InterpolationMode, Normalize, Resize, ToTensor

    return Compose(
        [
            Resize(224, interpolation=InterpolationMode.BICUBIC, antialias=True),
            CenterCrop(224),
            ToTensor(),
            Normalize(_CLIP_MEAN, _CLIP_STD),
        ]
    )


def onnx_model_path(cfg: dict) -> str:
    return os.path.join(_models_dir(cfg), _ONNX_NAME)


def export_vit_l_14_onnx(cfg: dict, out_path: str | None = None) -> str:
    """從與 PyTorch 路徑相同的 open_clip 權重匯出 visual encoder → ONNX。"""
    import open_clip

    wdir = _models_dir(cfg)
    out_path = out_path or os.path.join(wdir, _ONNX_NAME)
    arch, pretrained, _dim = MODELS["vit_l_14"]
    model, _, _pre = open_clip.create_model_and_transforms(
        arch, pretrained=pretrained, cache_dir=os.path.join(wdir, "clip")
    )
    model.eval()

    class _EncodeImage(torch.nn.Module):
        def __init__(self, clip):
            super().__init__()
            self.clip = clip

        def forward(self, pixel_values: torch.Tensor) -> torch.Tensor:
            return self.clip.encode_image(pixel_values, normalize=False)

    enc = _EncodeImage(model)
    dummy = torch.randn(1, 3, 224, 224)
    tmp = out_path + ".part"
    if os.path.exists(tmp):
        os.remove(tmp)
    torch.onnx.export(
        enc,
        dummy,
        tmp,
        input_names=["pixel_values"],
        output_names=["image_embeds"],
        dynamic_axes={"pixel_values": {0: "batch"}, "image_embeds": {0: "batch"}},
        opset_version=17,
        dynamo=False,
    )
    os.replace(tmp, out_path)
    return out_path


def ensure_onnx_vit_l_14(cfg: dict) -> str:
    path = onnx_model_path(cfg)
    if not os.path.isfile(path) or os.path.getsize(path) < 1_000_000:
        export_vit_l_14_onnx(cfg, path)
    return path


def embedding_cosine(a: np.ndarray, b: np.ndarray) -> float:
    a = np.asarray(a, dtype=np.float64).reshape(-1)
    b = np.asarray(b, dtype=np.float64).reshape(-1)
    na = float(np.linalg.norm(a))
    nb = float(np.linalg.norm(b))
    if na <= 0 or nb <= 0:
        return 0.0
    return float(np.dot(a, b) / (na * nb))


def compare_runtime_embeddings(
    cfg: dict,
    image_paths: list[str],
    *,
    min_cos: float | None = None,
) -> dict:
    """同一批影像：PyTorch vs ONNX vit_l_14 embedding 餘弦對齊。

    回傳 dict: min_cos, mean_cos, per_image, passed, min_required。
    """
    a = cfg.setdefault("aesthetic", {})
    min_required = float(min_cos if min_cos is not None else a.get("onnx_parity_min_cos", _DEFAULT_PARITY_MIN))

    cfg_pt = {**cfg, "aesthetic": {**a, "runtime": "pytorch", "model": "vit_l_14"}}
    cfg_ox = {**cfg, "aesthetic": {**a, "runtime": "onnx", "model": "vit_l_14"}}
    pt = Aesthetic(cfg_pt, allow_fallback=False)
    ox = Aesthetic(cfg_ox, allow_fallback=False)
    if pt.runtime != "pytorch" or ox.runtime != "onnx":
        raise RuntimeError(f"parity backends unexpected: pt={pt.runtime} onnx={ox.runtime}")

    _scores_pt, embs_pt = pt.score_files(image_paths)
    _scores_ox, embs_ox = ox.score_files(image_paths)
    per: list[dict] = []
    cos_vals: list[float] = []
    for path, e1, e2 in zip(image_paths, embs_pt, embs_ox):
        if e1 is None or e2 is None:
            per.append({"path": path, "cos": None, "ok": False})
            continue
        c = embedding_cosine(e1, e2)
        cos_vals.append(c)
        per.append({"path": path, "cos": c, "ok": c >= min_required})
    if not cos_vals:
        raise RuntimeError("parity: no comparable embeddings (all loads failed)")
    min_c = float(min(cos_vals))
    mean_c = float(sum(cos_vals) / len(cos_vals))
    return {
        "min_cos": min_c,
        "mean_cos": mean_c,
        "min_required": min_required,
        "passed": min_c >= min_required,
        "per_image": per,
        "n": len(cos_vals),
    }


class Aesthetic:
    def __init__(self, cfg: dict, *, allow_fallback: bool = True):
        a = cfg.get("aesthetic", {})
        self.name = a.get("model", "vit_l_14")
        if self.name not in MODELS:
            raise ValueError(f"aesthetic.model 必須是 {list(MODELS)}")
        # 硬性：主路徑鎖定 vit_l_14；禁止把 vit_b_32 當預設速度檔
        if self.name != "vit_l_14":
            raise ValueError(
                f"aesthetic.model={self.name!r} 非允許主模型；鎖定 vit_l_14（禁止以 vit_b_32 當主槓桿）"
            )
        arch, pretrained, dim = MODELS[self.name]
        torch.set_num_threads(int(a.get("threads", 6)))
        self.batch = int(a.get("batch", 8))
        self._lock = threading.Lock()
        self._cfg = cfg
        self.wdir = _models_dir(cfg)

        wpath = os.path.join(self.wdir, f"sa_0_4_{self.name}_linear.pth")
        if not os.path.exists(wpath):
            tmp = wpath + ".part"
            urllib.request.urlretrieve(LAION_URL.format(name=self.name), tmp)
            os.replace(tmp, wpath)

        self.head = torch.nn.Linear(dim, 1)
        self.head.load_state_dict(torch.load(wpath, map_location="cpu", weights_only=True))
        self.head.eval()

        wanted = str(a.get("runtime", "onnx") or "onnx").strip().lower()
        if wanted not in ("pytorch", "onnx"):
            raise ValueError("aesthetic.runtime 必須是 'pytorch' 或 'onnx'")

        self.runtime = "pytorch"
        self.fallback_reason: str | None = None
        self.model = None
        self.preprocess = None
        self._ort_session = None
        self._parity_min = float(a.get("onnx_parity_min_cos", _DEFAULT_PARITY_MIN))

        if wanted == "onnx":
            try:
                # allow_fallback=True（批次）：缺檔不自動 export，直接回退
                self._init_onnx(export_if_missing=not allow_fallback)
                self._verify_onnx_parity()
                self.runtime = "onnx"
            except Exception as e:  # noqa: BLE001
                if not allow_fallback:
                    raise
                self.fallback_reason = f"{type(e).__name__}: {e}"
                warnings.warn(
                    f"aesthetic.runtime=onnx unavailable ({self.fallback_reason}); "
                    f"falling back to pytorch (aes_model={self.name} unchanged)",
                    UserWarning,
                    stacklevel=2,
                )
                self._init_pytorch(arch, pretrained)
                self.runtime = "pytorch"
        else:
            self._init_pytorch(arch, pretrained)

    def _init_pytorch(self, arch: str, pretrained: str) -> None:
        import open_clip

        self.model, _, self.preprocess = open_clip.create_model_and_transforms(
            arch, pretrained=pretrained, cache_dir=os.path.join(self.wdir, "clip")
        )
        self.model.eval()
        self._ort_session = None

    def _init_onnx(self, *, export_if_missing: bool = True) -> None:
        import onnxruntime as ort

        path = onnx_model_path(self._cfg)
        if not os.path.isfile(path) or os.path.getsize(path) < 1_000_000:
            if not export_if_missing:
                raise FileNotFoundError(f"missing ONNX model: {path}")
            path = ensure_onnx_vit_l_14(self._cfg)
        so = ort.SessionOptions()
        so.intra_op_num_threads = int(self._cfg.get("aesthetic", {}).get("threads", 6))
        self._ort_session = ort.InferenceSession(path, sess_options=so, providers=["CPUExecutionProvider"])
        self.preprocess = _clip_preprocess_torchvision()
        self.model = None

    def _verify_onnx_parity(self) -> None:
        """Synthetic image: ONNX vs PyTorch vit_l_14 embedding cosine must meet gate."""
        import open_clip

        assert self._ort_session is not None and self.preprocess is not None
        img = Image.new("RGB", (320, 240), (90, 140, 200))
        tensor = self.preprocess(img)
        batch = torch.stack([tensor])
        feats_ox = self._ort_session.run(None, {"pixel_values": batch.numpy()})[0]
        emb_ox = np.asarray(feats_ox, dtype=np.float64).reshape(-1)
        emb_ox = emb_ox / (np.linalg.norm(emb_ox) + 1e-12)

        arch, pretrained, _dim = MODELS["vit_l_14"]
        model, _, pre = open_clip.create_model_and_transforms(
            arch, pretrained=pretrained, cache_dir=os.path.join(self.wdir, "clip")
        )
        model.eval()
        with torch.inference_mode():
            try:
                t_pt = self.preprocess(img)
            except Exception:  # noqa: BLE001
                t_pt = pre(img)
            feats_pt = model.encode_image(torch.stack([t_pt]))
            feats_pt = feats_pt / feats_pt.norm(dim=-1, keepdim=True)
            emb_pt = feats_pt.float().numpy().reshape(-1).astype(np.float64)

        cos = embedding_cosine(emb_ox, emb_pt)
        if cos < self._parity_min:
            raise RuntimeError(
                f"ONNX parity failed: cos={cos:.6f} below min={self._parity_min}"
            )

    def _tensors_from_paths(self, paths: list[str]):
        tensors, idx = [], []
        for i, p in enumerate(paths):
            if not p:
                continue
            try:
                with Image.open(p) as im:
                    tensors.append(self.preprocess(im.convert("RGB")))
                idx.append(i)
            except Exception:  # noqa: BLE001
                continue
        return tensors, idx

    @torch.inference_mode()
    def score_files(self, paths: list[str]):
        """回傳 (美學分數列表, 正規化 CLIP 特徵列表); 讀不到的為 None。特徵也用來判斷相似照片。"""
        tensors, idx = self._tensors_from_paths(paths)
        out: list[float | None] = [None] * len(paths)
        embs: list[np.ndarray | None] = [None] * len(paths)
        if not tensors:
            return out, embs

        with self._lock:
            batch = torch.stack(tensors)
            if self.runtime == "onnx":
                assert self._ort_session is not None
                feats_np = self._ort_session.run(None, {"pixel_values": batch.numpy()})[0]
                feats = torch.from_numpy(np.asarray(feats_np, dtype=np.float32))
            else:
                feats = self.model.encode_image(batch)
            feats = feats / feats.norm(dim=-1, keepdim=True)
            scores = self.head(feats).squeeze(-1).tolist()
            arr = feats.float().numpy()

        for k, i in enumerate(idx):
            out[i] = float(scores[k] if isinstance(scores, list) else scores)
            embs[i] = arr[k]
        return out, embs
