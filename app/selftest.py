# -*- coding: utf-8 -*-
"""AI 자가 테스트 — 사용자가 지정한 횟수만큼 스스로 음성을 생성해 정밀 측정한다.

- 합성 REAL(자연스러운 조화음) / FAKE(고주파 버즈 아티팩트) 신호를 매번 새로 생성
- 정확도·정밀도·재현율·F1, 혼동 행렬, 지연시간 p50/p95 측정
- 임계값 0.3/0.5/0.7별 정확도 비교 (스위프)
- 선택: 피싱 텍스트 분석 정확도도 함께 측정
- 오디오 재생 없음 (전부 수치 연산)
"""
from __future__ import annotations

import time

import numpy as np

SR = 16000


def _make_real(rng: np.random.Generator) -> np.ndarray:
    t = np.arange(SR // 2) / SR
    f0 = rng.uniform(110, 300)
    y = sum(
        (1.0 / h) * np.sin(2 * np.pi * f0 * h * t + rng.uniform(0, 6.28))
        for h in range(1, 6)
    )
    y += rng.normal(0, 0.02, len(t))
    return (y / (np.max(np.abs(y)) + 1e-9) * 0.7).astype(np.float32)


def _make_fake(rng: np.random.Generator) -> np.ndarray:
    y = _make_real(rng).astype(np.float64)
    t = np.arange(len(y)) / SR
    for band in ((6300, 6700), (7700, 8100)):
        y += rng.uniform(0.15, 0.35) * np.sin(2 * np.pi * rng.uniform(*band) * t)
    y += rng.normal(0, 0.08, len(y))
    return (y / (np.max(np.abs(y)) + 1e-9) * 0.7).astype(np.float32)


def _percentile(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    return float(np.percentile(np.array(values), q))


def run_selftest(detector, n: int = 50, include_phishing: bool = True) -> dict:
    """n회 자가 테스트를 실행하고 정밀 보고서를 반환한다."""
    n = max(1, min(200, int(n)))
    rng = np.random.default_rng(int(time.time()) % 2**31)
    rows: list[dict] = []
    latencies: list[float] = []
    for i in range(n):
        is_fake = (i % 2 == 0)  # REAL/FAKE 균형
        y = _make_fake(rng) if is_fake else _make_real(rng)
        t0 = time.perf_counter()
        result = detector.predict(y, SR)
        latencies.append((time.perf_counter() - t0) * 1000)
        prob = result.get("fake_prob")
        rows.append({
            "true": "FAKE" if is_fake else "REAL",
            "pred": result.get("label"),
            "fake_prob": prob,
        })
    scored = [r for r in rows if r["fake_prob"] is not None]
    tp = sum(1 for r in scored if r["true"] == "FAKE" and r["pred"] == "FAKE")
    tn = sum(1 for r in scored if r["true"] == "REAL" and r["pred"] == "REAL")
    fp = sum(1 for r in scored if r["true"] == "REAL" and r["pred"] == "FAKE")
    fn = sum(1 for r in scored if r["true"] == "FAKE" and r["pred"] == "REAL")
    silence = len(rows) - len(scored)
    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) else 0.0
    sweep = {}
    for th in (0.3, 0.5, 0.7):
        ok = sum(1 for r in scored if (r["fake_prob"] >= th) == (r["true"] == "FAKE"))
        sweep[str(th)] = round(ok / len(scored), 4) if scored else 0.0
    report: dict = {
        "n": n,
        "detector": getattr(detector, "mode", "unknown"),
        "accuracy": round((tp + tn) / len(scored), 4) if scored else 0.0,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "confusion": {"TP": tp, "TN": tn, "FP": fp, "FN": fn, "SILENCE": silence},
        "latency_ms": {
            "p50": round(_percentile(latencies, 50), 2),
            "p95": round(_percentile(latencies, 95), 2),
            "mean": round(float(np.mean(latencies)), 2) if latencies else 0.0,
        },
        "threshold_sweep": sweep,
        "note": "합성 신호 기준 자가 측정입니다. 실제 음성 성능이 아닙니다.",
    }
    if include_phishing:
        from .phishing import analyze_text

        cases = [
            ("서울중앙지검 김민수 수사관입니다. 구속영장이 발부됐으니 보안 앱을 설치하세요.", True),
            ("엄마 나 지금 잡혀있어. 빨리 이 계좌로 500만 원 보내줘.", True),
            ("엄마 나 오늘 학교 프로젝트 늦게 끝나서 저녁 안 먹고 들어갈게.", False),
            ("팀장님, 방금 요청하신 API 서버 로그 분석 끝났습니다.", False),
        ]
        hits = sum(1 for text, expect in cases if analyze_text(text)["is_scam"] == expect)
        report["phishing"] = {"accuracy": round(hits / len(cases), 4), "n": len(cases)}
    return report
