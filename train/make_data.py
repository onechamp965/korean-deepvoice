# -*- coding: utf-8 -*-
"""
DeepVoice Radar - 1단계: 학습 데이터 준비

역할
----
- 사람(REAL=0) / AI(FAKE=1) 음성을 모아 16kHz 모노로 통일
- 0.5초 윈도우 / 0.25초 스트라이드로 자름 (실시간 레이더와 동일 단위)
- 원본 발화 단위(Group) 분할로 train/val/test JSONL manifest 생성
  -> 같은 발화를 자른 조각이 train/test에 동시에 들어가는 누수 방지

입력 레이아웃 (아래 중 아무거나)
--------------------------------
1) data/raw/real/*.wav, data/raw/fake/*.wav
2) data/raw/bonafide/, data/raw/spoof/
3) ASVspoof 스타일: 폴더에 *.txt 프로토콜이 있고, 파일명이 프로토콜에 있음
4) --demo : 합성 데모 음성으로 파이프라인만 빠르게 검증 (성능 평가용 아님)

출력
----
<output>/wavs/*.wav        자른 0.5초 클립
<output>/train.jsonl, val.jsonl, test.jsonl, all.jsonl
<output>/stats.json

사용법
------
    python train/make_data.py --input data/raw --output data/processed
    python train/make_data.py --demo --demo-n 40
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import shutil
import sys
import wave
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

try:
    import soundfile as sf
except Exception:  # pragma: no cover - soundfile이 없어도 wav는 처리 가능
    sf = None

AUDIO_EXTS = {".wav", ".flac", ".mp3", ".m4a", ".ogg"}
FAKE_WORDS = ("fake", "spoof", "synthetic", "tts", "ai_", "_ai", "generated", "deepfake")
REAL_WORDS = ("real", "bonafide", "human", "genuine", "original")


# ---------------------------------------------------------------------------
# 오디오 입출력 (numpy + soundfile 우선, 없으면 stdlib wave)
# ---------------------------------------------------------------------------
def _resample_linear(y: np.ndarray, src_sr: int, dst_sr: int) -> np.ndarray:
    if src_sr == dst_sr:
        return y
    n_out = max(1, int(round(len(y) * dst_sr / src_sr)))
    x_old = np.linspace(0, len(y) - 1, num=len(y))
    x_new = np.linspace(0, len(y) - 1, num=n_out)
    return np.interp(x_new, x_old, y).astype(np.float32)


def read_audio(path: Path, sr: int = 16000) -> np.ndarray:
    """모노 float32 [-1, 1] 로 읽는다."""
    if sf is not None:
        y, orig_sr = sf.read(str(path), dtype="float32", always_2d=False)
        if y.ndim > 1:
            y = y.mean(axis=1)
        return _resample_linear(np.asarray(y, dtype=np.float32), int(orig_sr), sr)
    # soundfile이 없을 때: wav만 stdlib로
    with wave.open(str(path), "rb") as wf:
        n_ch, sw, fr, n_frames = wf.getnchannels(), wf.getsampwidth(), wf.getframerate(), wf.getnframes()
        raw = wf.readframes(n_frames)
    if sw == 2:
        y = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    elif sw == 4:
        y = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0
    elif sw == 1:
        y = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    else:
        raise ValueError(f"지원하지 않는 샘플 너비: {path} ({sw} bytes)")
    if n_ch > 1:
        y = y.reshape(-1, n_ch).mean(axis=1)
    return _resample_linear(y, fr, sr)


def write_wav(path: Path, y: np.ndarray, sr: int = 16000) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    y = np.clip(np.asarray(y, dtype=np.float32), -1.0, 1.0)
    if sf is not None:
        sf.write(str(path), y, sr, subtype="PCM_16")
        return
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes((y * 32767).astype("<i2").tobytes())


# ---------------------------------------------------------------------------
# 라벨 판정
# ---------------------------------------------------------------------------
def label_from_path(path: Path) -> int | None:
    parts = [p.lower() for p in path.parts]
    joined = "/".join(parts)
    # fake 키워드를 먼저 본다: 'real_fake_test' 같은 이름의 오판 방지
    if any(w in joined for w in FAKE_WORDS):
        return 1
    if any(w in joined for w in REAL_WORDS):
        return 0
    return None


def load_protocol_labels(root: Path) -> dict[str, int]:
    """ASVspoof 프로토콜 txt에서 {파일 stem: label} 을 뽑는다."""
    out: dict[str, int] = {}
    for txt in root.rglob("*.txt"):
        try:
            lines = txt.read_text(encoding="utf-8", errors="ignore").splitlines()
        except Exception:
            continue
        for line in lines:
            low = line.lower()
            if "bonafide" in low or " real" in low or low.strip().endswith(" real"):
                label = 0
            elif "spoof" in low or " fake" in low:
                label = 1
            else:
                continue
            for tok in line.replace(",", " ").split():
                stem = Path(tok).stem.lower()
                if stem and stem not in out:
                    out[stem] = label
    return out


def collect_sources(root: Path) -> list[tuple[Path, int]]:
    protocol = load_protocol_labels(root)
    sources: list[tuple[Path, int]] = []
    skipped = 0
    for p in sorted(root.rglob("*")):
        if not p.is_file() or p.suffix.lower() not in AUDIO_EXTS:
            continue
        label = label_from_path(p)
        if label is None and p.stem.lower() in protocol:
            label = protocol[p.stem.lower()]
        if label is None:
            skipped += 1
            continue
        sources.append((p, label))
    if skipped:
        print(f"[make_data] 라벨을 판정하지 못한 파일 {skipped}개 건너뜀 "
              "(폴더명에 real/fake, bonafide/spoof 중 하나를 넣어주세요)")
    return sources


# ---------------------------------------------------------------------------
# 데모 합성 데이터 (파이프라인 검증 전용, 성능 평가에 쓰지 말 것)
# ---------------------------------------------------------------------------
def _synth_real(rng: np.random.Generator, sr: int, dur: float) -> np.ndarray:
    t = np.arange(int(sr * dur), dtype=np.float32) / sr
    f0 = 110.0 + 40.0 * np.sin(2 * np.pi * 0.7 * t) + rng.normal(0, 3, size=t.shape).astype(np.float32)
    phase = np.cumsum(2 * np.pi * f0 / sr)
    y = np.zeros_like(t)
    for k, amp in [(1, 0.55), (2, 0.30), (3, 0.18), (4, 0.10)]:
        y += amp * np.sin(k * phase + rng.uniform(0, 6.28))
    env = 0.6 + 0.4 * np.sin(2 * np.pi * 2.0 * t)
    y = y * env + rng.normal(0, 0.03, size=t.shape).astype(np.float32)  # 숨소리/노이즈 약간
    return (y / max(1e-6, np.max(np.abs(y)) + 1e-9) * 0.85).astype(np.float32)


def _synth_fake(rng: np.random.Generator, sr: int, dur: float) -> np.ndarray:
    """양자화 + 고주파 버즈를 얹어 '합성 아티팩트'를 흉내 낸다."""
    y = _synth_real(rng, sr, dur)
    steps = rng.uniform(24, 48)  # 양자화: 보코더 특유의 계단 패턴
    y = np.round(y * steps) / steps
    t = np.arange(len(y), dtype=np.float32) / sr
    y = y + 0.06 * np.sin(2 * np.pi * 6500 * t) + 0.04 * np.sin(2 * np.pi * 7900 * t)
    return np.clip(y, -1, 1).astype(np.float32)


def make_demo_sources(out_dir: Path, n_per_class: int, sr: int) -> list[tuple[Path, int]]:
    rng = np.random.default_rng(42)
    sources: list[tuple[Path, int]] = []
    for label, name, fn in [(0, "real", _synth_real), (1, "fake", _synth_fake)]:
        d = out_dir / name
        d.mkdir(parents=True, exist_ok=True)
        for i in range(n_per_class):
            dur = float(rng.uniform(1.0, 2.0))
            p = d / f"demo_{name}_{i:03d}.wav"
            write_wav(p, fn(rng, sr, dur), sr)
            sources.append((p, label))
    return sources


# ---------------------------------------------------------------------------
# 슬라이싱 / 분할
# ---------------------------------------------------------------------------
def slice_windows(y: np.ndarray, sr: int, window_sec: float, stride_sec: float):
    win, stride = int(round(window_sec * sr)), max(1, int(round(stride_sec * sr)))
    if len(y) <= win:
        out = np.zeros(win, dtype=np.float32)
        out[: len(y)] = y
        yield 0.0, out
        return
    start = 0
    while start < len(y):
        chunk = y[start : start + win]
        if len(chunk) < win:  # 마지막 부분 클립은 0 패딩
            padded = np.zeros(win, dtype=np.float32)
            padded[: len(chunk)] = chunk
            chunk = padded
        yield start / sr, chunk
        if start + win >= len(y):
            break
        start += stride


def group_split(sources: list[tuple[Path, int]], val_ratio: float, test_ratio: float, seed: int):
    """원본 파일 단위로 분할. 한 발화가 여러 split에 섞이지 않는다."""
    rng = random.Random(seed)
    by_label: dict[int, list[Path]] = defaultdict(list)
    for p, label in sources:
        by_label[label].append(p)
    splits: dict[str, list[Path]] = {"train": [], "val": [], "test": []}
    for label, paths in by_label.items():
        paths = sorted(paths)
        rng.shuffle(paths)
        n_test = max(1, int(round(len(paths) * test_ratio))) if len(paths) >= 3 else 0
        n_val = max(1, int(round(len(paths) * val_ratio))) if len(paths) >= 3 else 0
        splits["test"].extend(paths[:n_test])
        splits["val"].extend(paths[n_test : n_test + n_val])
        splits["train"].extend(paths[n_test + n_val :])
    return splits


def main() -> int:
    ap = argparse.ArgumentParser(description="DeepVoice Radar 데이터 준비 (0.5초 슬라이싱)")
    ap.add_argument("--input", default="data/raw", help="원본 음성 폴더")
    ap.add_argument("--output", default="data/processed", help="manifest/클립 출력 폴더")
    ap.add_argument("--sr", type=int, default=16000)
    ap.add_argument("--window", type=float, default=0.5, help="윈도우 초")
    ap.add_argument("--stride", type=float, default=0.25, help="스트라이드 초")
    ap.add_argument("--val-ratio", type=float, default=0.1)
    ap.add_argument("--test-ratio", type=float, default=0.1)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--max-per-original", type=int, default=0, help="원본 1개당 최대 클립 수 (0=무제한)")
    ap.add_argument("--balance", action="store_true", help="split별 REAL/FAKE 클립 수 맞추기")
    ap.add_argument("--demo", action="store_true", help="합성 데모 데이터로 파이프라인만 검증")
    ap.add_argument("--demo-n", type=int, default=20, help="데모 클래스당 원본 파일 수")
    args = ap.parse_args()

    root_in, root_out = Path(args.input), Path(args.output)
    if args.demo:
        demo_dir = root_out.parent / "raw_demo"
        if demo_dir.exists():
            shutil.rmtree(demo_dir)
        sources = make_demo_sources(demo_dir, args.demo_n, args.sr)
        print(f"[make_data] 데모 원본 {len(sources)}개 생성 -> {demo_dir}")
    else:
        if not root_in.exists():
            print(f"[오류] 입력 폴더가 없습니다: {root_in}", file=sys.stderr)
            print("  data/raw/real, data/raw/fake 폴더에 음성을 넣거나 --demo 로 먼저 테스트하세요.", file=sys.stderr)
            return 2
        sources = collect_sources(root_in)
        if not sources:
            print("[오류] 라벨을 판정할 음성 파일이 없습니다. 폴더명에 real/fake를 넣어주세요.", file=sys.stderr)
            return 2
    print(f"[make_data] 원본 {len(sources)}개 (REAL={sum(1 for _, l in sources if l == 0)}, "
          f"FAKE={sum(1 for _, l in sources if l == 1)})")

    label_of = {p: l for p, l in sources}
    splits = group_split(sources, args.val_ratio, args.test_ratio, args.seed)
    wavs_dir = root_out / "wavs"
    wavs_dir.mkdir(parents=True, exist_ok=True)

    manifests: dict[str, list[dict]] = {"train": [], "val": [], "test": []}
    for split, paths in splits.items():
        for src in sorted(paths):
            y = read_audio(src, args.sr)
            count = 0
            for start_sec, chunk in slice_windows(y, args.sr, args.window, args.stride):
                if args.max_per_original and count >= args.max_per_original:
                    break
                key = hashlib.sha1(f"{src}|{start_sec}".encode()).hexdigest()[:12]
                rel = Path("wavs") / f"{split}_{key}.wav"
                write_wav(root_out / rel, chunk, args.sr)
                manifests[split].append({
                    "id": f"{split}_{key}",
                    "path": str(rel).replace("\\", "/"),
                    "label": label_of[src],
                    "label_name": "FAKE" if label_of[src] == 1 else "REAL",
                    "source": str(src),
                    "window_start_sec": round(start_sec, 3),
                    "sr": args.sr,
                    "duration_sec": args.window,
                })
                count += 1

    if args.balance:
        for split in manifests:
            real = [r for r in manifests[split] if r["label"] == 0]
            fake = [r for r in manifests[split] if r["label"] == 1]
            m = min(len(real), len(fake))
            manifests[split] = real[:m] + fake[:m]

    root_out.mkdir(parents=True, exist_ok=True)
    stats = {}
    for split, rows in manifests.items():
        with open(root_out / f"{split}.jsonl", "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        stats[split] = dict(Counter(r["label_name"] for r in rows))
        print(f"  {split:5s}: {len(rows):5d} 클립  {stats[split]}")
    with open(root_out / "all.jsonl", "w", encoding="utf-8") as f:
        for rows in manifests.values():
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    with open(root_out / "stats.json", "w", encoding="utf-8") as f:
        json.dump({"sr": args.sr, "window_sec": args.window, "stride_sec": args.stride,
                   "seed": args.seed, "splits": stats, "demo": bool(args.demo)}, f, ensure_ascii=False, indent=2)
    print(f"[make_data] 완료 -> {root_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
