# -*- coding: utf-8 -*-
"""DeepVoice Radar 무음 테스트 (오디오 재생 없음, 백그라운드 실행 가능)

    python tests/run_tests.py
"""
import json
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

passed, failed = [], []

def check(name, ok, detail=""):
    (passed if ok else failed).append(name)
    print(f"[{'PASS' if ok else 'FAIL'}] {name} {detail}")

# 1) 데모 manifest 존재 + 라벨 분포
for split in ("train", "val", "test"):
    p = ROOT / "data" / "processed" / f"{split}.jsonl"
    rows = [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []
    check(f"manifest {split}", len(rows) > 0 and {r["label"] for r in rows} == {0, 1}, f"({len(rows)}개)")

# 2) 데모 탐지기 정확도 (DEMO 아티팩트 기준)
from app.detector import Detector

d = Detector()
check("detector mode", d.mode in ("demo-heuristic", "wavlm-model"), f"({d.mode})")
for split in ("train", "val", "test"):
    rows = [json.loads(l) for l in (ROOT / "data" / "processed" / f"{split}.jsonl").read_text().splitlines()]
    ok = sum(1 for r in rows if d.predict(*sf.read(ROOT / "data" / "processed" / r["path"], dtype="float32"), )["label"] == r["label_name"])
    check(f"detector {split} acc", ok / max(1, len(rows)) >= 0.9, f"({ok}/{len(rows)})")

# 3) 무음 판정
out = d.predict(np.zeros(8000, dtype=np.float32), 16000)
check("silence -> SILENCE", out["label"] == "SILENCE")

# 4) FastAPI TestClient (실제 포트 열지 않음, 무음)
from fastapi.testclient import TestClient
from app.main import app
client = TestClient(app)
r = client.get("/api/health")
check("GET /api/health", r.status_code == 200 and r.json().get("status") == "ok", str(r.json()))
r = client.get("/")
check("GET / index", r.status_code == 200 and b"DeepVoice Radar" in r.content)
first = json.loads((ROOT / "data" / "processed" / "test.jsonl").read_text().splitlines()[0])
with open(ROOT / "data" / "processed" / first["path"], "rb") as f:
    r = client.post("/api/predict", files={"file": ("test.wav", f, "audio/wav")})
check("POST /api/predict", r.status_code == 200 and "fake_prob" in r.json(), str(r.json())[:120])

# 6) 합성 샘플 엔드포인트 + 파일 판정 경로
for kind, expect in (("real", "REAL"), ("fake", "FAKE")):
    r = client.get(f"/api/sample/{kind}")
    check(f"GET /api/sample/{kind}", r.status_code == 200 and r.headers.get("content-type", "").startswith("audio/wav") and len(r.content) > 1000, f"({len(r.content)} bytes)")
    r = client.post("/api/predict", files={"file": (f"{kind}.wav", r.content, "audio/wav")})
    ok = r.status_code == 200 and "fake_prob" in r.json()
    if d.mode == "demo-heuristic":
        ok = ok and r.json().get("label") == expect
    check(f"sample {kind} predict", ok, str(r.json())[:100])
check("GET /api/sample/unknown 404", client.get("/api/sample/unknown").status_code == 404)

# 7) 듀얼 채널 WebSocket 판정 (channel 태그 + 청크 크기 제한)
import io as _io


def _pcm_bytes(kind):
    y, _sr = sf.read(_io.BytesIO(client.get(f"/api/sample/{kind}").content), dtype="float32")
    return (np.clip(y, -1, 1) * 32767).astype("<i2").tobytes()


with client.websocket_connect("/ws?channel=remote") as ws:
    ws.send_bytes(_pcm_bytes("fake"))
    r = ws.receive_json()
    check("WS /ws?channel=remote FAKE", r.get("label") == "FAKE" and r.get("channel") == "remote", str(r)[:120])
with client.websocket_connect("/ws?channel=local") as ws:
    ws.send_bytes(_pcm_bytes("real"))
    r = ws.receive_json()
    check("WS /ws?channel=local REAL", r.get("label") == "REAL" and r.get("channel") == "local", str(r)[:120])
with client.websocket_connect("/ws") as ws:
    ws.send_bytes(b"\x00" * 40000)
    r = ws.receive_json()
    check("WS oversized chunk rejected", r.get("status") == "error", str(r)[:80])

# 8) WebRTC 시그널링 릴레이 (join / peer-joined / offer 전달)
with client.websocket_connect("/ws/signal") as ws1:
    ws1.send_json({"type": "join", "room": "test-room"})
    j1 = ws1.receive_json()
    check("signal join", j1.get("type") == "joined" and j1.get("peers") == 1, str(j1))
    with client.websocket_connect("/ws/signal") as ws2:
        ws2.send_json({"type": "join", "room": "test-room"})
        j2 = ws2.receive_json()
        check("signal second join", j2.get("type") == "joined" and j2.get("peers") == 2, str(j2))
        pj = ws1.receive_json()
        check("signal peer-joined", pj.get("type") == "peer-joined", str(pj))
        ws1.send_json({"type": "offer", "to": j2["id"], "sdp": {"type": "offer", "sdp": "dummy"}})
        got = ws2.receive_json()
        check("signal offer relay", got.get("type") == "offer" and got.get("sdp", {}).get("sdp") == "dummy", str(got)[:120])

# 9) 업로드 검증 (잘못된 파일 -> 400, 정상 파일 -> 200)
r = client.post("/api/predict", files={"file": ("bad.wav", b"not audio", "audio/wav")})
check("POST /api/predict invalid file 400", r.status_code == 400, str(r.status_code))

# 10) 피싱 텍스트 분석 (사기/정상, JSON 스키마)
r = client.post("/api/analyze", json={"text": "서울중앙지검 김민수 수사관입니다. 구속영장이 발부됐으니 보안 앱을 설치하세요."})
check("POST /api/analyze scam", r.status_code == 200 and r.json().get("is_scam") is True and "risk_score" in r.json(), str(r.json())[:140])
r = client.post("/api/analyze", json={"text": "엄마 나 오늘 학교 프로젝트 늦게 끝나서 저녁 안 먹고 들어갈게."})
check("POST /api/analyze normal", r.status_code == 200 and r.json().get("is_scam") is False, str(r.json())[:140])
check("POST /api/analyze empty 400", client.post("/api/analyze", json={"text": ""}).status_code == 400)
r = client.get("/api/status")
check("GET /api/status", r.status_code == 200 and "detector" in r.json() and "tts" in r.json(), str(r.json()))

# 11) AI 자가 테스트 (횟수 지정, 혼동 행렬 합 = n, 지연시간 측정)
r = client.post("/api/selftest", json={"n": 20, "include_phishing": True})
check("POST /api/selftest", r.status_code == 200 and "accuracy" in r.json() and "latency_ms" in r.json(), str(r.json())[:160])
if r.status_code == 200:
    c = r.json()["confusion"]
    check("selftest confusion sum == n", c["TP"] + c["TN"] + c["FP"] + c["FN"] + c["SILENCE"] == 20, str(c))
    check("selftest phishing included", "phishing" in r.json(), str(r.json().get("phishing")))

# 12) QR 인코더 (손계산 벡터) + /api/qr + AI 흉내 음성 샘플
from app.qr import data_codewords, choose_version, make_qr_png
check("qr data_codewords HELLO v1", data_codewords("HELLO", 1) == [0x40, 0x54, 0x84, 0x54, 0xC4, 0xC4, 0xF0, 0xEC, 0x11, 0xEC, 0x11, 0xEC, 0x11, 0xEC, 0x11, 0xEC])
check("qr choose_version bounds", choose_version(14) == 1 and choose_version(15) == 2 and choose_version(106) == 6)
try:
    choose_version(107); check("qr reject >106", False)
except ValueError:
    check("qr reject >106", True)
check("qr png signature", make_qr_png("http://192.168.0.10:8000/?room=ABC123")[:8] == b"\x89PNG\r\n\x1a\n")
r = client.get("/api/qr?room=TEST123")
check("GET /api/qr", r.status_code == 200 and r.headers.get("content-type", "").startswith("image/png") and len(r.content) > 500, f"({len(r.content)} bytes)")
r = client.get("/api/lan")
check("GET /api/lan", r.status_code == 200 and "url" in r.json(), str(r.json()))
r = client.get("/api/sample/ai")
check("GET /api/sample/ai", r.status_code == 200 and r.headers.get("content-type", "").startswith("audio/wav") and len(r.content) > 1000, f"({len(r.content)} bytes)")
if r.status_code == 200:
    r2 = client.post("/api/predict", files={"file": ("ai.wav", r.content, "audio/wav")})
    ok = r2.status_code == 200 and "fake_prob" in r2.json()
    if d.mode == "demo-heuristic":
        ok = ok and r2.json().get("label") == "FAKE"
    check("sample ai predict -> FAKE", ok, str(r2.json())[:120])

# 13) UI 스모크: 핵심 컨트롤 존재 + 채팅 제거 확인
html = client.get("/").text
for needle in ("micRequestBtn", "micTestBtn", "selftestBtn", "copyLinkBtn", "hybridBar", "scenarioBtn", "themePicker", "analyzeBtn", "qrBtn", "qrModal", "sampleAi", "injectAiBtn", "sendAiSampleBtn", "sendAiFileBtn", "aiFileInput", "playAudioToPeer", "iceServers: []"):
    check(f"UI has {needle}", needle in html)
check("UI chat removed", "chatCard" not in html and "chatForm" not in html)
check("UI on-premises (no STUN)", "stun.l.google.com" not in html)

print(f"\n결과: PASS {len(passed)} / FAIL {len(failed)}")
raise SystemExit(1 if failed else 0)
