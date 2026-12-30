# -*- coding: utf-8 -*-
"""로컬 TTS (Piper) — 외부 API 없음, CPU 실시간 합성.

Piper가 설치되어 있고 한국어 음성(.onnx)이 있으면 사용하고,
없으면 사용 가능 여부를 알려 UI가 샘플/시뮬레이션으로 대체하게 한다.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VOICE_DIR = ROOT / "voices"
DEFAULT_VOICE = "ko_KR-medium.onnx"  # Piper 한국어 음성 파일명 (사용자가 다운로드)


def tts_available() -> bool:
    return shutil.which("piper") is not None and (VOICE_DIR / DEFAULT_VOICE).exists()


def synthesize(text: str, voice: str = DEFAULT_VOICE) -> bytes | None:
    """텍스트를 WAV 바이트로 합성한다. 실패 시 None."""
    if not text.strip():
        return None
    model = VOICE_DIR / voice
    if not model.exists():
        return None
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        out_path = tmp.name
    try:
        proc = subprocess.run(
            ["piper", "--model", str(model), "--output_file", out_path, "--sentence-silence", "0.2"],
            input=text.encode("utf-8"),
            capture_output=True,
            timeout=30,
        )
        if proc.returncode != 0 or not os.path.exists(out_path):
            return None
        return Path(out_path).read_bytes()
    except Exception:
        return None
    finally:
        try:
            os.unlink(out_path)
        except OSError:
            pass
