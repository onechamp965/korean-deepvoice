# DeepVoice Radar — 0.5초 실시간 AI 딥보이스 탐지 레이더

**[공개 데모 열기](https://deepvoice-radar.vercel.app)** · [Vercel 배포 방법과 제한](VERCEL_DEPLOYMENT.md)

공개 데모는 Vercel에서 음향을 처리하며 학습 가중치 없는 DEMO 모드입니다. 맥북과 휴대폰에서 인증서 설치 없이 접속할 수 있습니다.

## 맥북 + 휴대폰 통화 시연 (같은 와이파이)

**[Cloudflare 없이 로컬 HTTPS로 시연하기 →](LAN_DEMO.md)**

```bash
source .venv/bin/activate
python scripts/lan_demo.py
```

출력된 `https://<맥북-IP>:8443`을 두 기기에서 엽니다. 최초에는 양쪽 기기에서 데모 CA 인증서를 직접 설치·신뢰해야 합니다. 같은 와이파이의 기기 간 통신이 허용되어야 합니다. 설치부터 연결 진단·모델·제한 사항은 위 안내에 정리했습니다.

[전체 문서 목차](docs/README.md) · [LAN 구성 검증 결과](docs/LAN_VERIFICATION.md)

## 발표 자료

- [발표 PDF (8장)](docs/DeepVoice-Radar.pdf)
- [Gamma 원본 발표 자료](https://gamma.app/docs/DeepVoice-Radar-pd5f0b7ntlnkeg2)

두 사람이 통화하는 동안 **내 목소리(Local)와 상대 목소리(Remote)를 분리해** 0.5초 단위로 각각 판정합니다. 두 탭에서 같은 방 코드로 접속하면 실제 통화처럼 테스트할 수 있습니다.

## 모델 구성

| 역할 | 모델 | 현재 상태 |
|---|---|---|
| 음향 REAL/FAKE 탐지 | WavLM-base + 분류 헤드 | 체크포인트 로드 시 사용, 없으면 데모 휴리스틱 |
| 텍스트 사기 분석 | Ollama Qwen3-0.6B | 현재 앱 연결, 실패 시 규칙 기반 |
| 텍스트 분석 고도화 | Qwen3-8B 4bit + LoRA → GGUF | 학습 스크립트 준비, 앱 연결은 별도 필요 |
| 선택 음향 실험 | WavLM + Qwen3-0.6B LoRA | 학습 코드만, 앱 미연결 |
| 시연 음성 / 내레이션 | Qwen3-TTS 계획 / Piper 호출 코드 | 모델·음성 파일 별도 준비 |

**[모델별 구성·설치·학습·산출물·구현 상태 상세](MODELS.md)**

학습된 가중치는 저장소에 포함되어 있지 않습니다. 텍스트 분석은 현재 직접 입력한 문장을 사용하며 자동 음성 전사는 연결되어 있지 않습니다.

## 왜 Gradio가 아닌가

Gradio는 데모용 업로드/큐 중심이라 0.5초 실시간 양방향 오디오와 커스텀 레이더 UI에는 부적합합니다. 대신 **FastAPI + WebSocket + WebRTC**를 사용합니다.

- `/ws?channel=local|remote` — 채널별 0.5초 PCM 판정
- `/ws/signal` — WebRTC 시그널링 릴레이 (offer/answer/ICE)
- `web/index.html` — 빌드 없는 단일 파일 UI

## 구조

```
내 마이크 ──────────────> /ws?channel=local ──> 탐지기
상대 음성(WebRTC) ──────> /ws?channel=remote ─> 탐지기
웹 UI: 두 채널 레이더 + 연속 FAKE 경고 + 실시간 AI 채팅
```

- `train/make_data.py` — 사람/AI 음성을 16kHz·0.5초로 자르고 train/val/test manifest 생성
- `train/train_detector.py` — WavLM-base + Attention Pooling 분류 학습 (MVP)
- `train/train_qwen3.py` — WavLM(동결) 특징을 Qwen3-0.6B LoRA로 융합 학습 (선택)
- `app/` — FastAPI + WebSocket 백엔드. 학습 모델이 없으면 DEMO 휴리스틱으로 동작
- `web/index.html` — 레이더 UI (빌드 없음, 단일 파일)

## 1) 환경 준비 (RTX A4000 16GB 기준)

```bat
cd C:\deepvoice-radar
python -m venv .venv
.venv\Scripts\activate
pip install torch --index-url https://download.pytorch.org/whl/cu128
pip install -r requirements.txt
```

> 학습 전에 `llama-server` 등 GPU를 점유하는 프로그램을 먼저 종료하세요.

## 2) 데이터 (데모로 먼저 확인)

```bat
python train/make_data.py --demo --demo-n 20
```

실제 데이터는 `data/raw/real`, `data/raw/fake` (또는 `bonafide`/`spoof`) 폴더에 넣고:

```bat
python train/make_data.py --input data/raw --output data/processed
```

## 3) 학습 (시간이 없을 때 Stage 1부터)

```bat
python train/train_detector.py --epochs 3 --freeze-all
python train/train_detector.py --epochs 10 --unfreeze-top 4
python train/train_qwen3.py --epochs 5
```

## 4) 웹 데모 실행

```bat
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

브라우저에서 `http://127.0.0.1:8000` 접속 → “통화 시작”. 상대는 같은 주소에 `?room=XXXXXX`를 붙여 접속하면 됩니다. 마이크 없이도 “시뮬레이션”으로 두 채널을 확인할 수 있습니다. 학습 모델이 없으면 화면에 **DEMO 모드**로 표시됩니다.

## 주의

- 데모 휴리스틱은 합성 데모 음성의 고주파 아티팩트만 구분합니다. 실제 사람/AI 판정은 학습된 모델이 필요합니다.
- 0.5초 한 번의 결과로 단정하지 않고, 3개 윈도우 연속 FAKE일 때만 경고합니다.
