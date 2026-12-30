# -*- coding: utf-8 -*-
"""
DeepVoice Radar - Stage 2: Qwen3-0.6B LoRA 융합 학습 (선택 단계)

Qwen3는 텍스트 전용이라, WavLM(동결)에서 뽑은 오디오 특징을
Qwen3 임베딩 공간으로 프로젝트한 뒤 LoRA로 REAL/FAKE 분류를 학습합니다.

    0.5초 wav -> WavLM(동결) -> 프레임 다운샘플링 -> Projector
             -> [오디오 토큰] + [프롬프트 토큰] -> Qwen3-0.6B(LoRA)
             -> 마지막 hidden -> 분류 헤드 (1 logit)

사용법
------
    python train/train_qwen3.py --epochs 5
    # peft가 없으면 Projector+헤드만 학습하고 경고만 표시합니다.

결과: checkpoints/qwen3-radar-best/ (adapter/, projector.pt, head.pt, metrics.json)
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

PROMPT = "Is this 0.5 second audio a real human or AI-generated? Answer REAL or FAKE."


class Qwen3Radar(nn.Module):
    def __init__(self, audio_name: str = "microsoft/wavlm-base", qwen_name: str = "Qwen/Qwen3-0.6B", use_lora: bool = True):
        super().__init__()
        from transformers import AutoModelForCausalLM, WavLMModel
        self.wavlm = WavLMModel.from_pretrained(audio_name)
        for p in self.wavlm.parameters():
            p.requires_grad = False
        self.qwen = AutoModelForCausalLM.from_pretrained(qwen_name, dtype=torch.bfloat16)
        self.qwen.config.use_cache = False
        self.hidden = self.qwen.config.hidden_size
        self.projector = nn.Sequential(nn.Linear(768, self.hidden), nn.GELU(), nn.Linear(self.hidden, self.hidden))
        self.head = nn.Linear(self.hidden, 1)
        self.use_lora = use_lora
        if use_lora:
            try:
                from peft import LoraConfig, get_peft_model
                cfg = LoraConfig(r=16, lora_alpha=32, lora_dropout=0.05, bias="none",
                                 target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"])
                self.qwen = get_peft_model(self.qwen, cfg)
            except Exception as exc:
                print(f"[qwen3] LoRA 적용 실패({exc}) -> Projector+헤드만 학습합니다.")
                self.use_lora = False

    def audio_tokens(self, wav: torch.Tensor) -> torch.Tensor:
        with torch.no_grad():
            feats = self.wavlm(wav).last_hidden_state  # (B, T, 768)
        # 4프레임씩 평균 -> 토큰 수 축소 (0.5초면 약 12개 토큰)
        b, t, _ = feats.shape
        t4 = (t // 4) * 4
        feats = feats[:, :t4].reshape(b, t4 // 4, 4, -1).mean(dim=2)
        return self.projector(feats.float())

    def forward(self, wav: torch.Tensor, prompt_embeds: torch.Tensor) -> torch.Tensor:
        audio = self.audio_tokens(wav)  # (B, Na, H)
        embeds = torch.cat([audio, prompt_embeds], dim=1)
        out = self.qwen(inputs_embeds=embeds, output_hidden_states=True)
        return self.head(out.hidden_states[-1][:, -1]).squeeze(-1)


@torch.no_grad()
def evaluate(model, loader, prompt_embeds, device) -> dict:
    model.eval()
    ys, scores = [], []
    for wav, label in loader:
        logit = model(wav.to(device), prompt_embeds.to(device))
        scores.extend(torch.sigmoid(logit.float()).cpu().tolist())
        ys.extend(label.tolist())
    return evaluate_metrics(np.array(ys), np.array(scores))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data/processed")
    ap.add_argument("--audio-model", default="microsoft/wavlm-base")
    ap.add_argument("--qwen", default="Qwen/Qwen3-0.6B")
    ap.add_argument("--output", default="checkpoints/qwen3-radar-best")
    ap.add_argument("--epochs", type=int, default=5)
    ap.add_argument("--batch", type=int, default=8)
    ap.add_argument("--lr", type=float, default=2e-4)
    ap.add_argument("--no-lora", action="store_true")
    args = ap.parse_args()
    set_seed(42)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"[qwen3] device={device} qwen={args.qwen} lora={not args.no_lora}")

    from transformers import AutoTokenizer
    tok = AutoTokenizer.from_pretrained(args.qwen)
    model = Qwen3Radar(args.audio_model, args.qwen, use_lora=not args.no_lora).to(device)
    prompt_ids = tok(PROMPT, return_tensors="pt")["input_ids"].to(device)
    with torch.no_grad():
        prompt_embeds = model.qwen.get_input_embeddings()(prompt_ids).expand(args.batch, -1, -1)[:1]
    # 배치마다 prompt_embeds를 다시 만드는 대신, evaluate/학습에서 1개 배치로 고정 사용
    def make_prompt(batch_size: int):
        with torch.no_grad():
            return model.qwen.get_input_embeddings()(prompt_ids).expand(batch_size, -1, -1)

    data_dir = Path(args.data)
    train_dl = DataLoader(RadarDataset(load_manifest(data_dir / "train.jsonl", data_dir), augment=True),
                          batch_size=args.batch, shuffle=True)
    val_dl = DataLoader(RadarDataset(load_manifest(data_dir / "val.jsonl", data_dir)), batch_size=args.batch)
    params = [p for p in model.parameters() if p.requires_grad]
    opt = torch.optim.AdamW(params, lr=args.lr, weight_decay=0.01)
    crit = nn.BCEWithLogitsLoss()
    out = Path(args.output)
    best_eer = 1.0
    for epoch in range(1, args.epochs + 1):
        model.train(); total = 0.0
        for wav, label in train_dl:
            wav, label = wav.to(device), label.float().to(device)
            with torch.autocast("cuda", dtype=torch.bfloat16, enabled=device.type == "cuda"):
                loss = crit(model(wav, make_prompt(len(wav))), label)
            opt.zero_grad(); loss.backward()
            torch.nn.utils.clip_grad_norm_(params, 1.0)
            opt.step(); total += loss.item()
        # 검증 (배치 1개씩으로 prompt 확장 문제 회피)
        ys, scores = [], []
        model.eval()
        with torch.no_grad():
            for wav, label in val_dl:
                for i in range(len(wav)):
                    logit = model(wav[i:i+1].to(device), make_prompt(1))
                    scores.append(torch.sigmoid(logit.float()).item()); ys.append(int(label[i]))
        metrics = evaluate_metrics(np.array(ys), np.array(scores))
        print(f"epoch {epoch} loss={total/max(1,len(train_dl)):.4f} val EER={metrics['eer']:.4f} AUC={metrics['auc']:.4f}")
        if metrics["eer"] < best_eer:
            best_eer = metrics["eer"]
            out.mkdir(parents=True, exist_ok=True)
            if model.use_lora:
                model.qwen.save_pretrained(out / "adapter")
            torch.save(model.projector.state_dict(), out / "projector.pt")
            torch.save(model.head.state_dict(), out / "head.pt")
            (out / "metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
            print(f"  -> best 저장: {out}")
    print("[qwen3] 완료")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
