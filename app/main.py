# -*- coding: utf-8 -*-
"""DeepVoice Radar 백엔드 (FastAPI + WebSocket) — 듀얼 채널 통화 모드

    uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload

WebSocket
- /ws?channel=local|remote : 16kHz 모노 PCM16 0.5초 청크 -> 판정 JSON (channel 포함)
- /ws/signal : WebRTC 시그널링 릴레이 (room 기반 offer/answer/ICE)
HTTP
- GET  /api/health, GET /api/history, GET /api/sample/{kind}
- POST /api/predict, POST /api/analyze, POST /api/selftest, POST /api/tts
"""
from __future__ import annotations

import io
import json
import time
import uuid
from collections import deque
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import numpy as np
from fastapi import FastAPI, File, Request, UploadFile, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from .detector import Detector
from .phishing import analyze_text
from .samples import wav_bytes
from .selftest import run_selftest
from .tts import synthesize, tts_available

ROOT = Path(__file__).resolve().parents[1]
detector = Detector()
history: deque[dict] = deque(maxlen=200)

MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # 업로드 10MB 상한
MAX_CHUNK_BYTES = 32768  # 약 1초 PCM16 상한
_rate: dict[str, list[float]] = {}


def _rate_ok(key: str, limit: int = 30, window: float = 60.0) -> bool:
    """간단한 IP당 슬라이딩 윈도우 레이트 리밋."""
    now = time.time()
    hits = [t for t in _rate.get(key, []) if now - t < window]
    if len(hits) >= limit:
        _rate[key] = hits
        return False
    hits.append(now)
    _rate[key] = hits
    return True


app = FastAPI(title="DeepVoice Radar")
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"http://(127\.0\.0\.1|localhost)(:\d+)?",
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self' 'unsafe-inline'; "
        "style-src 'self' 'unsafe-inline'; connect-src 'self' ws: wss:; "
        "media-src 'self' blob:; img-src 'self' data:; base-uri 'self'"
    )
    return response


@app.get("/api/health")
async def health():
    return {"status": "ok", "model": detector.mode, "sample_rate": 16000}


@app.get("/api/status")
async def status():
    return {
        "detector": detector.mode,
        "tts": "piper" if tts_available() else "unavailable",
        "llm": "ollama-qwen3" if _ollama_up() else "demo",
        "sample_rate": 16000,
    }


def _ollama_up() -> bool:
    import urllib.request

    try:
        urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=1)
        return True
    except Exception:
        return False


@app.post("/api/analyze")
async def analyze(request: Request, payload: dict):
    if not _rate_ok(request.client.host if request.client else "unknown"):
        return JSONResponse(status_code=429, content={"error": "too many requests"})
    text = str(payload.get("text", ""))[:4000]
    if not text.strip():
        return JSONResponse(status_code=400, content={"error": "empty text"})
    return analyze_text(text)


@app.post("/api/selftest")
async def selftest(request: Request, payload: dict):
    if not _rate_ok(request.client.host if request.client else "unknown"):
        return JSONResponse(status_code=429, content={"error": "too many requests"})
    try:
        n = int(payload.get("n", 50))
    except (TypeError, ValueError):
        return JSONResponse(status_code=400, content={"error": "invalid n"})
    return run_selftest(detector, n=n, include_phishing=bool(payload.get("include_phishing", True)))


@app.post("/api/tts")
async def tts(request: Request, payload: dict):
    text = str(payload.get("text", ""))[:500]
    if not text.strip():
        return JSONResponse(status_code=400, content={"error": "empty text"})
    audio = synthesize(text)
    if audio is None:
        return JSONResponse(
            status_code=503,
            content={"error": "Piper TTS unavailable", "hint": "piper 설치 + voices/ko_KR-medium.onnx 필요"},
        )
    return Response(audio, media_type="audio/wav")


@app.get("/api/history")
async def get_history():
    return list(history)[-20:]


@app.post("/api/predict")
async def predict_file(request: Request, file: UploadFile = File(...)):
    if not _rate_ok(request.client.host if request.client else "unknown"):
        return JSONResponse(status_code=429, content={"error": "too many requests"})
    data = await file.read()
    if len(data) > MAX_UPLOAD_BYTES:
        return JSONResponse(status_code=413, content={"error": "file too large (max 10MB)"})
    try:
        import soundfile as sf

        y, sr = sf.read(io.BytesIO(data), dtype="float32", always_2d=False)
    except Exception:
        return JSONResponse(status_code=400, content={"error": "invalid audio file"})
    if y.ndim > 1:
        y = y.mean(axis=1)
    result = detector.predict(np.asarray(y[: int(0.5 * sr)], dtype=np.float32), int(sr))
    history.append(result)
    return result


@app.get("/api/sample/{kind}")
async def get_sample(kind: str):
    if kind not in ("real", "fake"):
        return JSONResponse(status_code=404, content={"error": "unknown sample"})
    return Response(wav_bytes(kind), media_type="audio/wav")


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    query = parse_qs(urlparse(str(ws.url)).query)
    channel = query.get("channel", ["local"])[0]
    if channel not in ("local", "remote"):
        channel = "local"
    await ws.accept()
    try:
        while True:
            msg = await ws.receive()
            if msg.get("type") == "websocket.disconnect":
                break
            if "bytes" in msg and msg["bytes"]:
                if len(msg["bytes"]) > MAX_CHUNK_BYTES:
                    await ws.send_text(
                        json.dumps({"status": "error", "error": "chunk too large", "channel": channel})
                    )
                    continue
                pcm = np.frombuffer(msg["bytes"], dtype="<i2").astype(np.float32) / 32768.0
                result = detector.predict(pcm, 16000)
                result["channel"] = channel
                history.append(result)
                await ws.send_text(json.dumps(result, ensure_ascii=False))
            elif "text" in msg:
                await ws.send_text(
                    json.dumps({"status": "ok", "echo": msg["text"], "channel": channel})
                )
    except Exception:
        pass
    finally:
        try:
            await ws.close()
        except Exception:
            pass


# --- WebRTC 시그널링 릴레이 (방 코드 기반, 메모리에만 유지) ---
_signal_rooms: dict[str, set[WebSocket]] = {}
_signal_peers: dict[WebSocket, dict] = {}


@app.websocket("/ws/signal")
async def ws_signal(ws: WebSocket):
    await ws.accept()
    room: str | None = None
    peer_id: str | None = None
    try:
        while True:
            msg = await ws.receive()
            if msg.get("type") == "websocket.disconnect":
                break
            if "text" not in msg:
                continue
            try:
                data = json.loads(msg["text"])
            except Exception:
                continue
            kind = data.get("type")
            if kind == "join":
                room = str(data.get("room", "default"))[:32] or "default"
                peer_id = uuid.uuid4().hex[:8]
                _signal_rooms.setdefault(room, set()).add(ws)
                _signal_peers[ws] = {"room": room, "id": peer_id}
                ids = [_signal_peers[w]["id"] for w in _signal_rooms[room]]
                await ws.send_text(
                    json.dumps(
                        {"type": "joined", "id": peer_id, "room": room, "peers": len(ids), "peer_ids": ids}
                    )
                )
                for other in list(_signal_rooms[room]):
                    if other is not ws:
                        await other.send_text(
                            json.dumps({"type": "peer-joined", "id": peer_id, "peers": len(ids)})
                        )
            elif kind in ("offer", "answer", "ice") and room:
                target = data.get("to")
                for other in list(_signal_rooms.get(room, set())):
                    if other is not ws and _signal_peers.get(other, {}).get("id") == target:
                        payload = dict(data)
                        payload["from"] = peer_id
                        await other.send_text(json.dumps(payload))
            elif kind == "leave":
                break
    except Exception:
        pass
    finally:
        if room and ws in _signal_rooms.get(room, set()):
            _signal_rooms[room].discard(ws)
            if not _signal_rooms[room]:
                del _signal_rooms[room]
            else:
                for other in list(_signal_rooms[room]):
                    await other.send_text(json.dumps({"type": "peer-left", "id": peer_id}))
        _signal_peers.pop(ws, None)
        try:
            await ws.close()
        except Exception:
            pass


@app.get("/")
async def index():
    return FileResponse(ROOT / "web" / "index.html")


app.mount("/static", StaticFiles(directory=ROOT / "web"), name="static")
