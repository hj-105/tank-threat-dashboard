"""전차 세부종 분류 (model_dip, 전차분류.ipynb 의 process_frame 판정 그대로). detector.build 가 전차 crop 마다 부른다.

  상위 4계열 (K2·Leopard 2·M1 Abrams·Merkava) → ASH-S Energy + 코사인으로 Unknown 판정 → Known 이면 세부 11종
  결과는 v2 계약의 detections[].classification.top_k (label = 아래 이름, label_map.json 으로 사전 tank_id/계열로 바뀜):
    Known  → 그 계열 세부종들의 softmax 확률 (K2 는 상위 softmax)  → 트랙 평균이 높고 1·2위 차이가 크면 Known
    Unknown→ [{"label": 가까운 계열, "score": 0}] — 점수 0 이라 Known 이 안 되고, 계열은 위협도 대체값 근거로만 쓰임
keras(torch 백엔드)는 model1_new_final/.venv 에만 있다 → detector 처럼 그 환경에서만 import 된다.
"""
import hashlib
import json
import math
import os
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

os.environ.setdefault("KERAS_BACKEND", "torch")
MODELS = Path(__file__).resolve().parents[2] / "model_dip" / "models"
FAMILIES = ["K2", "Leopard 2", "M1 Abrams", "Merkava"]
FINE = ["K2", "Leopard 2A4", "Leopard 2A5", "Leopard 2A6", "M1A1 Abrams", "M1A2 Abrams",
        "Merkava Mk1", "Merkava Mk2", "Merkava Mk3", "Merkava Mk4", "Strv122"]
PARENT = np.array([0, 1, 1, 1, 2, 2, 3, 3, 3, 3, 1])            # 세부종 → 상위계열 번호
CROP_PAD = 0.10                                                # 노트북과 같음 (박스 가로·세로 10% 여유)
# 팀원 노트북 3종의 Unknown 판정 (임계값은 팀원 값 그대로, 여기서 바꾸지 않음)
#   original : 전차분류.ipynb                     Energy > npz 기준(-13.74) 또는 코사인 < npz 기준 → Unknown, 계열 = 코사인 최근접
#   relaxed  : 전차분류_완화_코사인계열표시.ipynb  Energy > -12.3957 만 → Unknown,               계열 = 코사인 최근접
#   energy   : 전차분류_코사인제외.ipynb           Energy > npz 기준(-13.74) 만 → Unknown,        계열 = 상위모델 1위 (confidence = 그 softmax)
MODES = {"original": {"energy": None, "cosine": True, "unk_family": "cosine"},
         "relaxed": {"energy": -12.395668769079126, "cosine": False, "unk_family": "cosine"},
         "energy": {"energy": None, "cosine": False, "unk_family": "upper"}}
MODE = os.environ.get("TANK_DIP_MODE", "original")             # 팀이 정한 버전으로 (detector 가 이 값으로 돌고, 바꾸면 payload 를 지워 다시 분석)
_m = {}


def _load():
    """모델 3개를 한 번만 읽는다. 상위 모델과 코사인 기준이 짝이 안 맞으면 멈춘다 (틀린 판정 방지)."""
    if _m:
        return _m
    import keras
    with np.load(MODELS / "코사인기준.npz", allow_pickle=False) as bank:
        proto, cos_th = bank["prototypes"].astype(np.float64), float(bank["cosine_threshold"])
        ref = json.loads(str(bank["metadata_json"].item()))
    upper_path = MODELS / "upper.keras"
    if hashlib.sha256(upper_path.read_bytes()).hexdigest() != ref["model_sha256"]:
        raise RuntimeError("model_dip: upper.keras 와 코사인기준.npz 가 서로 다른 모델용")
    upper = keras.models.load_model(upper_path, compile=False)
    fine = keras.models.load_model(MODELS / "fine.keras", compile=False)
    W, b = (v.astype(np.float64) for v in upper.layers[-1].get_weights())
    x = inp = keras.Input(shape=(ref["size"], ref["size"], 3))
    for layer in upper.layers:                                 # 상위 모델을 'dense'(특징층)까지만
        if isinstance(layer, keras.layers.InputLayer):
            continue
        x = layer(x, training=False)
        if layer.name == ref["feature_layer"]:
            break
    _m.update(features=keras.Model(inp, x), fine=fine, W=W, b=b, proto=proto, cos_th=cos_th,
              size=ref["size"], pad_rgb=tuple(ref["pad_rgb"]), energy_th=ref["energy_threshold"], keep=ref["ash_keep"])
    return _m


def crop(img_rgb, b, pad=CROP_PAD):
    """원본 RGB 배열 + 픽셀 bbox {x,y,w,h} → 여유를 준 PIL crop (노트북과 같은 floor/ceil). 박스가 화면 밖이면 None."""
    h, w = img_rgb.shape[:2]
    x1, y1 = max(0, math.floor(b["x"] - b["w"] * pad)), max(0, math.floor(b["y"] - b["h"] * pad))
    x2, y2 = min(w, math.ceil(b["x"] + b["w"] * (1 + pad))), min(h, math.ceil(b["y"] + b["h"] * (1 + pad)))
    return Image.fromarray(img_rgb[y1:y2, x1:x2]) if x2 > x1 and y2 > y1 else None


def classify(pil_crop, mode=None):
    """전차 crop 1장 → {"top_k", "unknown", "family", "name", "confidence"} (confidence 뜻은 노트북 머리말과 같음)."""
    import torch
    m, cfg = _load(), MODES[mode or MODE]
    padded = ImageOps.pad(pil_crop, (m["size"], m["size"]), method=Image.Resampling.BILINEAR, color=m["pad_rgb"])
    x = torch.from_numpy(np.array(padded, dtype=np.float32)[None])
    with torch.inference_mode():
        feat = m["features"](x, training=False).cpu().numpy()[0].astype(np.float64)
    sims = np.clip(m["proto"] @ (feat / max(np.linalg.norm(feat), 1e-12)), 0, 1)
    nearest = int(sims.argmax())
    emb = [round(float(v), 5) for v in feat / max(np.linalg.norm(feat), 1e-12)]  # 특징층 128차원 (L2 정규화) → 미확인 레지스트리 그룹 매칭
    keep = np.argsort(-feat, kind="stable")[:m["keep"]]            # ASH-S: 상위 특징만 남기고 크기 보정
    shaped = np.zeros_like(feat)
    shaped[keep] = feat[keep]
    shaped *= np.exp(feat.sum() / max(shaped.sum(), 1e-12))
    energy = -float(np.logaddexp.reduce(shaped @ m["W"] + m["b"]))
    logits = feat @ m["W"] + m["b"]
    energy_th = m["energy_th"] if cfg["energy"] is None else cfg["energy"]
    if energy > energy_th or (cfg["cosine"] and sims[nearest] < m["cos_th"]):
        if cfg["unk_family"] == "cosine":
            fam, conf = FAMILIES[nearest], float(sims[nearest])
        else:
            p = np.exp(logits - logits.max())
            p /= p.sum()
            fam, conf = FAMILIES[int(logits.argmax())], float(p.max())
        return {"top_k": [{"label": fam, "score": 0.0, "family": fam}], "unknown": True, "family": fam, "name": None,
                "confidence": round(conf, 3), "mode": mode or MODE, "embedding": emb}
    fi = int(logits.argmax())
    if fi == 0:                                                    # K2 는 세부 모델 없이 상위 softmax
        p = np.exp(logits - logits.max())
        p /= p.sum()
        top = [{"label": "K2", "score": round(float(p[0]), 3), "family": "K2"}]
    else:
        with torch.inference_mode():
            p = m["fine"](x, training=False).cpu().numpy()[0].astype(np.float64)
        idx = sorted(np.flatnonzero(PARENT == fi), key=lambda i: -p[i])  # 그 계열 세부종만, 높은 순
        top = [{"label": FINE[i], "score": round(float(p[i]), 3), "family": FAMILIES[fi]} for i in idx]
    return {"top_k": top, "unknown": False, "family": FAMILIES[fi], "name": top[0]["label"], "confidence": top[0]["score"],
            "mode": mode or MODE, "embedding": emb}
