# -*- coding: utf-8 -*-
"""
탐지기 추론 래퍼.

우선순위
1) checkpoints/detector-best/model.pt + PyTorch가 있으면 학습된 WavLM 모델 사용
2) 없으면 데모용 휴리스틱(스펙트럼 특성) 사용 - '학습된 탐지'가 아니므로 UI에 DEMO 표시
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

SR = 16000


def _spectral_features(y: np.ndarray, sr: int = SR) -> dict:
    y = np.asarray(y, dtype=np.float32)
    if len(y) == 0:
        return {"rms": 0.0, "flatness": 0.0, "hf_ratio": 0.0, "centroid": 0.0, "buzz_ratio": 0.0}
    rms = float(np.sqrt(np.mean(y ** 2)))
    spec = np.abs(np.fft.rfft(y * np.hanning(len(y)))) + 1e-9
    freqs = np.fft.rfftfreq(len(y), 1 / sr)
    flatness = float(np.exp(np.mean(np.log(spec))) / (np.mean(spec) + 1e-9))
    hf_ratio = float(spec[freqs > 6000].sum() / (spec.sum() + 1e-9))
    centroid = float((freqs * spec).sum() / (spec.sum() + 1e-9))
    buzz_mask = ((freqs >= 6300) & (freqs <= 6700)) | ((freqs >= 7700) & (freqs <= 8100))
    buzz_ratio = float(spec[buzz_mask].sum() / (spec.sum() + 1e-9))
    return {"rms": rms, "flatness": flatness, "hf_ratio": hf_ratio, "centroid": centroid, "buzz_ratio": buzz_ratio}


class HeuristicDetector:
    """학습 전 데모용. 고주파 에너지 + 스펙트럼 평탄도로 FAKE 점수를 만든다."""
    mode = "demo-heuristic"

    def predict(self, y: np.ndarray, sr: int = SR) -> dict:
        feats = _spectral_features(y, sr)
        if feats["rms"] < 0.005:
            return {"status": "silence", "fake_prob": None, "label": "SILENCE", "mode": self.mode, **feats}
        # 데모 합성 fake의 6.5k/7.9k 버즈 대역 비율로만 판정하는 데모 휴리스틱
        # (실제 사람/AI 음성에는 이 임계값이 그대로 적용되지 않음 - 학습 모델이 필요)
        fake_prob = float(1 / (1 + np.exp(-(feats.get("buzz_ratio", 0.0) - 0.05) * 150)))
        return {
            "status": "ok", "fake_prob": fake_prob,
            "label": "FAKE" if fake_prob >= 0.5 else "REAL",
            "mode": self.mode, **feats,
        }


class Detector:
    def __init__(self, checkpoint: Path | None = None):
        self.heuristic = HeuristicDetector()
        self.model = None
        self.mode = self.heuristic.mode
        ckpt = Path(checkpoint) if checkpoint else Path(__file__).resolve().parents[1] / "checkpoints" / "detector-best" / "model.pt"
        if ckpt.exists():
            try:
                import sys, torch
                sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "train"))
                from train_detector import RadarDetector  # noqa: F401
                payload = torch.load(ckpt, map_location="cuda" if torch.cuda.is_available() else "cpu", weights_only=False)
                self.model = RadarDetector(payload.get("model_name", "microsoft/wavlm-base"))
                self.model.load_state_dict(payload["state_dict"])
                self.model.eval().to("cuda" if torch.cuda.is_available() else "cpu")
                self.mode = "wavlm-model"
                print(f"[detector] 학습 모델 로드: {ckpt}")
            except Exception as exc:
                print(f"[detector] 모델 로드 실패, 데모 모드로 계속: {exc}")
                self.model, self.mode = None, self.heuristic.mode

    def predict(self, y: np.ndarray, sr: int = SR) -> dict:
        y = np.asarray(y, dtype=np.float32)
        if len(y) == 0:
            return {"status": "silence", "fake_prob": None, "label": "SILENCE", "mode": self.mode}
        if self.model is None:
            return self.heuristic.predict(y, sr)
        import torch
        if sr != SR:
            y = np.interp(np.linspace(0, len(y) - 1, int(len(y) * SR / sr)), np.arange(len(y)), y).astype(np.float32)
        with torch.no_grad():
            logit = self.model(torch.from_numpy(y).unsqueeze(0).to(next(self.model.parameters()).device))
            fake_prob = float(torch.sigmoid(logit.float()).item())
        feats = _spectral_features(y, SR)
        return {"status": "ok", "fake_prob": fake_prob,
                "label": "FAKE" if fake_prob >= 0.5 else "REAL", "mode": self.mode, **feats}
