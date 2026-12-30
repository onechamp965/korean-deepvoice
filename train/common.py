# -*- coding: utf-8 -*-
"""학습 스크립트 공통 유틸: manifest 로드, Dataset, 증강, 지표(AUC/EER)."""
from __future__ import annotations

import json
import random
from pathlib import Path

import numpy as np

try:
    import torch
    from torch.utils.data import Dataset
except Exception as exc:  # pragma: no cover
    raise ImportError("train/common.py는 PyTorch가 필요합니다. requirements.txt를 먼저 설치하세요.") from exc

try:
    import soundfile as sf
except Exception:
    sf = None


def set_seed(seed: int = 42) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


def load_manifest(manifest_path: Path, base_dir: Path | None = None) -> list[dict]:
    rows = []
    with open(manifest_path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    base = Path(base_dir) if base_dir else manifest_path.parent
    for r in rows:
        candidates = [base / r["path"], Path(r["path"]), manifest_path.parent / r["path"]]
        for cand in candidates:
            if cand.exists():
                r["_resolved"] = str(cand)
                break
        else:
            r["_resolved"] = str(candidates[0])
    return rows


def _read_wav(path: str, sr: int = 16000) -> np.ndarray:
    if sf is None:
        raise ImportError("soundfile이 필요합니다: pip install soundfile")
    y, orig = sf.read(path, dtype="float32", always_2d=False)
    if y.ndim > 1:
        y = y.mean(axis=1)
    if orig != sr:  # make_data가 이미 16k로 만들므로 보통 여기 안 옴
        y = np.interp(np.linspace(0, len(y) - 1, int(len(y) * sr / orig)),
                      np.arange(len(y)), y).astype(np.float32)
    return np.asarray(y, dtype=np.float32)


def augment(y: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """사람/AI 양쪽에 동일하게 적용하는 가벼운 증강."""
    if rng.random() < 0.8:
        y = y * rng.uniform(0.8, 1.2)
    if rng.random() < 0.5:  # 배경 노이즈
        snr_db = rng.uniform(15, 25)
        sig = np.mean(y ** 2) + 1e-9
        noise = rng.normal(0, np.sqrt(sig / (10 ** (snr_db / 10))), size=y.shape).astype(np.float32)
        y = y + noise
    if rng.random() < 0.3 and len(y) > 100:  # 시간 이동
        y = np.roll(y, int(rng.integers(-200, 201)))
    return np.clip(y, -1.0, 1.0).astype(np.float32)


class RadarDataset(Dataset):
    def __init__(self, rows: list[dict], sr: int = 16000, augment: bool = False):
        self.rows, self.sr, self.augment = rows, sr, augment

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, idx):
        row = self.rows[idx]
        y = _read_wav(row["_resolved"], self.sr)
        if self.augment:
            y = augment(y, np.random.default_rng())
        return torch.from_numpy(y), int(row["label"])


# ---------------------------------------------------------------------------
# 지표 (sklearn 없이 구현) - 딥페이크 탐지는 EER이 메인
# ---------------------------------------------------------------------------
def compute_auc(y_true: np.ndarray, y_score: np.ndarray) -> float:
    order = np.argsort(-y_score)
    y = np.asarray(y_true)[order]
    tp = np.cumsum(y == 1)
    fp = np.cumsum(y == 0)
    tpr, fpr = tp / max(1, (y == 1).sum()), fp / max(1, (y == 0).sum())
    return float(np.trapz(tpr, fpr)) if len(tpr) > 1 else 0.5


def compute_eer(y_true: np.ndarray, y_score: np.ndarray) -> float:
    thresholds = np.unique(y_score)[::-1]
    best_eer, best_diff = 1.0, 1e9
    for th in thresholds:
        pred = (y_score >= th).astype(int)
        fnr = np.mean(pred[y_true == 1] == 0) if (y_true == 1).any() else 0.0
        fpr = np.mean(pred[y_true == 0] == 1) if (y_true == 0).any() else 0.0
        if abs(fpr - fnr) < best_diff:
            best_diff, best_eer = abs(fpr - fnr), (fpr + fnr) / 2
    return float(best_eer)


def evaluate_metrics(y_true, y_score) -> dict:
    y_true, y_score = np.asarray(y_true), np.asarray(y_score)
    pred = (y_score >= 0.5).astype(int)
    tp = int(((pred == 1) & (y_true == 1)).sum())
    tn = int(((pred == 0) & (y_true == 0)).sum())
    fp = int(((pred == 1) & (y_true == 0)).sum())
    fn = int(((pred == 0) & (y_true == 1)).sum())
    return {
        "accuracy": float((tp + tn) / max(1, len(y_true))),
        "auc": compute_auc(y_true, y_score),
        "eer": compute_eer(y_true, y_score),
        "f1": float(2 * tp / max(1, 2 * tp + fp + fn)),
        "tp": tp, "tn": tn, "fp": fp, "fn": fn,
    }
