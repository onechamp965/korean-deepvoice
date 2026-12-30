# -*- coding: utf-8 -*-
"""
DeepVoice Radar - Stage 1: WavLM 탐지기 학습 (실시간 판정용, MVP)

    0.5초 wav -> WavLM-base -> Attention Pooling -> 1개 logit (FAKE 확률)

사용법
------
    # 1) 파이프라인만 빠르게 (인코더 동결)
    python train/train_detector.py --epochs 3 --freeze-all
    # 2) 실제 학습 (상위 4개 레이어만 풀어서)
    python train/train_detector.py --epochs 10 --unfreeze-top 4

결과: checkpoints/detector-best/ (model.pt, config.json, metrics.json)
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
from torch.utils.data import DataLoader

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import RadarDataset, evaluate_metrics, load_manifest, set_seed  # noqa: E402


class AttentionPooling(nn.Module):
    def __init__(self, hidden: int):
        super().__init__()
        self.score = nn.Linear(hidden, 1)

    def forward(self, x):  # x: (B, T, H)
        w = torch.softmax(self.score(x).squeeze(-1), dim=-1)  # (B, T)
        return torch.einsum("bt,bth->bh", w, x)


class RadarDetector(nn.Module):
    def __init__(self, model_name: str = "microsoft/wavlm-base"):
        super().__init__()
        from transformers import WavLMModel
        self.wavlm = WavLMModel.from_pretrained(model_name)
        hidden = self.wavlm.config.hidden_size
        self.pool = AttentionPooling(hidden)
        self.head = nn.Sequential(
            nn.Linear(hidden, hidden // 2), nn.GELU(), nn.Dropout(0.1),
            nn.Linear(hidden // 2, 1),
        )

    def forward(self, wav: torch.Tensor) -> torch.Tensor:
        feats = self.wavlm(wav).last_hidden_state  # (B, T, H)
        return self.head(self.pool(feats)).squeeze(-1)


def set_trainable(model: RadarDetector, freeze_all: bool, unfreeze_top: int) -> None:
    for p in model.wavlm.parameters():
        p.requires_grad = False
    if not freeze_all and unfreeze_top > 0:
        layers = list(model.wavlm.encoder.layers)
        for layer in layers[-unfreeze_top:]:
            for p in layer.parameters():
                p.requires_grad = True
    for p in model.pool.parameters():
        p.requires_grad = True
    for p in model.head.parameters():
        p.requires_grad = True


@torch.no_grad()
def evaluate(model, loader, device) -> tuple[dict, list[float], list[int]]:
    model.eval()
    ys, scores = [], []
    for wav, label in loader:
        with torch.autocast("cuda", dtype=torch.bfloat16, enabled=device.type == "cuda"):
            logit = model(wav.to(device))
        scores.extend(torch.sigmoid(logit.float()).cpu().tolist())
        ys.extend(label.tolist())
    return evaluate_metrics(np.array(ys), np.array(scores)), scores, ys


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data/processed")
    ap.add_argument("--model", default="microsoft/wavlm-base")
    ap.add_argument("--output", default="checkpoints/detector-best")
    ap.add_argument("--epochs", type=int, default=10)
    ap.add_argument("--batch", type=int, default=16)
    ap.add_argument("--lr", type=float, default=1e-4)
    ap.add_argument("--unfreeze-top", type=int, default=4, help="WavLM 상위 N개 레이어 학습")
    ap.add_argument("--freeze-all", action="store_true", help="Stage 0: 인코더 완전 동결")
    ap.add_argument("--patience", type=int, default=3)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()
    set_seed(args.seed)

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"[detector] device={device}, freeze_all={args.freeze_all}, unfreeze_top={args.unfreeze_top}")
    data_dir = Path(args.data)
    train_rows = load_manifest(data_dir / "train.jsonl", data_dir)
    val_rows = load_manifest(data_dir / "val.jsonl", data_dir)
    train_dl = DataLoader(RadarDataset(train_rows, augment=True), batch_size=args.batch, shuffle=True, num_workers=0)
    val_dl = DataLoader(RadarDataset(val_rows), batch_size=args.batch, num_workers=0)
    print(f"[detector] train={len(train_rows)} val={len(val_rows)}")

    model = RadarDetector(args.model).to(device)
    set_trainable(model, args.freeze_all, args.unfreeze_top)
    enc_params = [p for n, p in model.named_parameters() if "wavlm" in n and p.requires_grad]
    head_params = [p for n, p in model.named_parameters() if "wavlm" not in n and p.requires_grad]
    opt = torch.optim.AdamW([
        {"params": enc_params, "lr": args.lr * 0.1},
        {"params": head_params, "lr": args.lr},
    ], weight_decay=0.01)
    crit = nn.BCEWithLogitsLoss()

    out = Path(args.output)
    best_eer, bad_epochs = 1.0, 0
    for epoch in range(1, args.epochs + 1):
        model.train()
        total = 0.0
        for wav, label in train_dl:
            wav, label = wav.to(device), label.float().to(device)
            with torch.autocast("cuda", dtype=torch.bfloat16, enabled=device.type == "cuda"):
                loss = crit(model(wav), label)
            opt.zero_grad(); loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            total += loss.item()
        metrics, _, _ = evaluate(model, val_dl, device)
        print(f"epoch {epoch:02d} loss={total/max(1,len(train_dl)):.4f} "
              f"val EER={metrics['eer']:.4f} AUC={metrics['auc']:.4f} acc={metrics['accuracy']:.4f}")
        if metrics["eer"] < best_eer:
            best_eer, bad_epochs = metrics["eer"], 0
            out.mkdir(parents=True, exist_ok=True)
            torch.save({"state_dict": model.state_dict(), "model_name": args.model,
                        "unfreeze_top": args.unfreeze_top, "freeze_all": args.freeze_all},
                       out / "model.pt")
            (out / "config.json").write_text(json.dumps(vars(args), indent=2), encoding="utf-8")
            (out / "metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
            print(f"  -> best 저장: {out} (EER {best_eer:.4f})")
        else:
            bad_epochs += 1
            if bad_epochs >= args.patience:
                print(f"[detector] early stopping (patience={args.patience})")
                break
    print("[detector] 완료")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
