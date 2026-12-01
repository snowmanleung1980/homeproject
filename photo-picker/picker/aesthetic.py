"""CLIP 美學評分 (LAION aesthetic predictor: CLIP 影像特徵 + 線性層, 輸出約 1~10 分)。
完全離線 (首次執行會下載 CLIP 權重與 LAION 線性層一次, 之後都在筆電本機)。"""
import os
import threading
import urllib.request

import numpy as np
import torch
from PIL import Image

LAION_URL = "https://github.com/LAION-AI/aesthetic-predictor/raw/main/sa_0_4_{name}_linear.pth"
MODELS = {  # 設定值 -> (open_clip 名稱, 預訓練, 特徵維度)
    "vit_l_14": ("ViT-L-14", "openai", 768),
    "vit_b_16": ("ViT-B-16", "openai", 512),
    "vit_b_32": ("ViT-B-32", "openai", 512),
}


class Aesthetic:
    def __init__(self, cfg: dict):
        import open_clip

        a = cfg.get("aesthetic", {})
        self.name = a.get("model", "vit_l_14")
        if self.name not in MODELS:
            raise ValueError(f"aesthetic.model 必須是 {list(MODELS)}")
        arch, pretrained, dim = MODELS[self.name]
        torch.set_num_threads(int(a.get("threads", 6)))
        self.batch = int(a.get("batch", 8))

        wdir = cfg.get("models_dir") or os.path.join(cfg["cache_dir"], "models")
        os.makedirs(wdir, exist_ok=True)
        wpath = os.path.join(wdir, f"sa_0_4_{self.name}_linear.pth")
        if not os.path.exists(wpath):
            tmp = wpath + ".part"
            urllib.request.urlretrieve(LAION_URL.format(name=self.name), tmp)
            os.replace(tmp, wpath)

        self.model, _, self.preprocess = open_clip.create_model_and_transforms(
            arch, pretrained=pretrained, cache_dir=os.path.join(wdir, "clip")
        )
        self.model.eval()
        self.head = torch.nn.Linear(dim, 1)
        self.head.load_state_dict(torch.load(wpath, map_location="cpu", weights_only=True))
        self.head.eval()
        self._lock = threading.Lock()

    @torch.inference_mode()
    def score_files(self, paths: list[str]):
        """回傳 (美學分數列表, 正規化 CLIP 特徵列表); 讀不到的為 None。特徵也用來判斷相似照片。"""
        tensors, idx = [], []
        for i, p in enumerate(paths):
            try:
                with Image.open(p) as im:
                    tensors.append(self.preprocess(im.convert("RGB")))
                idx.append(i)
            except Exception:  # noqa: BLE001
                continue
        out: list[float | None] = [None] * len(paths)
        embs: list[np.ndarray | None] = [None] * len(paths)
        if not tensors:
            return out, embs
        with self._lock:
            feats = self.model.encode_image(torch.stack(tensors))
            feats = feats / feats.norm(dim=-1, keepdim=True)
            scores = self.head(feats).squeeze(-1).tolist()
            arr = feats.float().numpy()
        for k, i in enumerate(idx):
            out[i] = float(scores[k] if isinstance(scores, list) else scores)
            embs[i] = arr[k]
        return out, embs
