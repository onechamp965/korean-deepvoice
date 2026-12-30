# -*- coding: utf-8 -*-
"""Qwen3-8B LoRA 파인튜닝 — 통화 텍스트 사기 판별 (Unsloth, /no_think)

    python train/make_phishing_data.py
    python train/train_phishing.py

- 학습 전제: Unsloth + RTX A4000 16GB (4bit 로드)
- 결과: models/deepvoice_qwen3_lora (LoRA) + GGUF Q4_K_M 변환
- 추론은 Ollama로 GGUF를 등록해 /api/analyze가 사용한다.
"""
from __future__ import annotations

import os

os.makedirs("models", exist_ok=True)

try:
    import torch
    from datasets import load_dataset
    from trl import SFTTrainer, SFTConfig
    from unsloth import FastLanguageModel
except ImportError as exc:  # pragma: no cover
    raise SystemExit(f"Unsloth 학습 환경이 필요합니다: {exc}") from exc

model, tokenizer = FastLanguageModel.from_pretrained(
    model_name="unsloth/Qwen3-8B-unsloth-bnb-4bit",
    max_seq_length=1024,
    dtype=None,
    load_in_4bit=True,
)

model = FastLanguageModel.get_peft_model(
    model,
    r=16,
    target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
    lora_alpha=16,
    lora_dropout=0,
    bias="none",
    use_gradient_checkpointing="unsloth",
    random_state=3407,
)


def format_prompts(examples):
    texts = []
    for inst, inp, out in zip(examples["instruction"], examples["input"], examples["output"]):
        messages = [
            {"role": "system", "content": inst + " /no_think"},
            {"role": "user", "content": inp},
            {"role": "assistant", "content": out},
        ]
        texts.append(tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=False))
    return {"text": texts}


dataset = load_dataset("json", data_files="data/phishing_train.json", split="train")
dataset = dataset.map(format_prompts, batched=True)

trainer = SFTTrainer(
    model=model,
    tokenizer=tokenizer,
    train_dataset=dataset,
    dataset_text_field="text",
    max_seq_length=1024,
    args=SFTConfig(
        per_device_train_batch_size=2,
        gradient_accumulation_steps=4,
        warmup_steps=5,
        max_steps=40,
        learning_rate=2e-4,
        bf16=True,
        logging_steps=5,
        optim="adamw_8bit",
        output_dir="outputs",
    ),
)

print("Qwen3-8B 파인튜닝 시작...")
trainer.train()
model.save_pretrained("models/deepvoice_qwen3_lora")
tokenizer.save_pretrained("models/deepvoice_qwen3_lora")
print("GGUF Q4_K_M 양자화 변환 시작...")
model.save_pretrained_gguf("models/deepvoice_qwen3_gguf", tokenizer, quantization_method="q4_k_m")
print("완료: models/deepvoice_qwen3_lora + models/deepvoice_qwen3_gguf")
