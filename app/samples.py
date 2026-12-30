# -*- coding: utf-8 -*-
"""합성 샘플 음성 생성 (마이크 없이 데모용, 소리 재생 없음)

사람 샘플: 조화수 + 약간의 노이즈
AI 샘플: 양자화 + 6.5k/7.9k 고주파 버즈 (데모 휴리스틱이 잡는 아티팩트)
실제 사람/AI 음성이 아니므로, UI에는 항상 '합성 샘플'로 표시한다.
"""
from __future__ import annotations

import io
import wave

import numpy as np

SR = 16000
DUR = 0.5


def _synth_real(rng: np.random.Generator, sr: int = SR, dur: float = DUR) -> np.ndarray:
    t = np.arange(int(sr * dur), dtype=np.float32) / sr
    f0 = 110.0 + 40.0 * np.sin(2 * np.pi * 0.7 * t) + rng.normal(0, 3, size=t.shape).astype(np.float32)
    phase = np.cumsum(2 * np.pi * f0 / sr)
    y = np.zeros_like(t)
    for k, amp in [(1, 0.55), (2, 0.30), (3, 0.18), (4, 0.10)]:
        y += amp * np.sin(k * phase + rng.uniform(0, 6.28))
    env = 0.6 + 0.4 * np.sin(2 * np.pi * 2.0 * t)
    y = y * env + rng.normal(0, 0.03, size=t.shape).astype(np.float32)
    return (y / max(1e-6, np.max(np.abs(y)) + 1e-9) * 0.85).astype(np.float32)


def _synth_fake(rng: np.random.Generator, sr: int = SR, dur: float = DUR) -> np.ndarray:
    y = _synth_real(rng, sr, dur)
    steps = rng.uniform(24, 48)
    y = np.round(y * steps) / steps
    t = np.arange(len(y), dtype=np.float32) / sr
    y = y + 0.06 * np.sin(2 * np.pi * 6500 * t) + 0.04 * np.sin(2 * np.pi * 7900 * t)
    return np.clip(y, -1, 1).astype(np.float32)


def _synth_ai(rng: np.random.Generator, sr: int = SR, dur: float = DUR) -> np.ndarray:
    """사람 흉내 AI 음성: 자연스러운 f0/조화수(사람처럼 들림) + AI 아티팩트.

    실제 AI 음성(예: TTS/보이스 클론)처럼 들리지만, 양자화 스텝과 고주파
    버즈가 섞여 있어 데모 휴리스틱이 FAKE로 잡는 '어려운' 케이스다.
    """
    y = _synth_real(rng, sr, dur)
    # 1) 미세 진폭 평활 (사람보다 '매끈한' 음량)
    y = np.convolve(y, np.ones(5, dtype=np.float32) / 5, mode="same")
    # 2) 양자화 (합성 음성의 계단 아티팩트)
    steps = rng.uniform(32, 64)
    y = np.round(y * steps) / steps
    # 3) 고주파 버즈 (6.5k/7.9k) — 평활 이후에 얹어 아티팩트가 남도록
    t = np.arange(len(y), dtype=np.float32) / sr
    y = y + 0.05 * np.sin(2 * np.pi * 6500 * t) + 0.035 * np.sin(2 * np.pi * 7900 * t)
    return np.clip(y, -1, 1).astype(np.float32)


def wav_bytes(kind: str) -> bytes:
    """kind: 'real' | 'fake' | 'ai' -> 0.5초 wav 바이트 (16kHz 모노 PCM16)"""
    rng = np.random.default_rng({"real": 42, "fake": 43, "ai": 44}[kind])
    y = {"real": _synth_real, "fake": _synth_fake, "ai": _synth_ai}[kind](rng)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes((np.clip(y, -1, 1) * 32767).astype("<i2").tobytes())
    return buf.getvalue()
