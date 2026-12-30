# 맥북 테스트 가이드 + 모델·데이터셋·파인튜닝·성능 개선 정리

> 2026-12-30 코드 대조: 현재 연결 모델·학습 산출물·미구현 항목은 [모델 구성 안내](MODELS.md)를 참고하세요. 아래의 계획 및 과거 검증 표기는 현재 실행 결과와 구분합니다.

## 1) 맥북에서 테스트하는 법 (Apple Silicon / Intel 공통)

맥북은 CUDA가 없어 **학습은 못 하지만 추론·데모 테스트는 전부 됩니다.** (PyTorch MPS/CPU로 동작)

### 설치 (최초 1회)

```bash
# 1) 프로젝트 폴더로 이동 (이 저장소를 맥북에 복사/클론)
cd deepvoice-radar

# 2) Python 3.11~3.13 확인 (없으면 python.org 또는 brew install python@3.12)
python3 --version

# 3) 가상환경 생성 + 활성화
python3 -m venv .venv
source .venv/bin/activate

# 4) 패키지 설치 (맥북은 CPU/MPS 휠이 자동 선택됩니다)
pip install --upgrade pip
pip install -r requirements.txt
```

> `torch`를 따로 CUDA 버전으로 설치하지 마세요. 맥북에서는 기본 `pip install torch`가 MPS/CPU 빌드를 줍니다.

### 실행

```bash
source .venv/bin/activate
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

브라우저에서 `http://127.0.0.1:8000` 접속. 터미널에 `Application startup complete`가 뜨면 성공입니다.

### 테스트 순서 (발표 시연 권장)

1. **헬스체크**: `http://127.0.0.1:8000/api/health` → `{"status":"ok", ...}` 확인
2. **AI 자가 테스트**: 화면에서 횟수(예: 50회) 지정 → 실행 → 정확도·지연시간·혼동 행렬 확인
3. **시나리오 데모**: "내 목소리 → AI 전환" 재생 → REAL → FAKE 전환 확인
4. **듀얼 채널 통화**: 탭 1개에서 "통화 시작" → 방 코드 확인 → 같은 맥북에서 새 탭 `http://127.0.0.1:8000/?room=XXXXXX` → 두 탭이 연결되면 양쪽 레이더가 따로 동작
5. **파일 판정**: 사람/AI 샘플 버튼 또는 WAV 드래그 → 판정 확인
6. **피싱 분석**: 하이브리드 카드에 사기 문장 입력 → 위험도·대응 조치 확인

### 맥북 주의사항

- **마이크 권한**: Chrome/Safari에서 처음 통화 시작 시 마이크 허용 팝업이 뜹니다. 거부하면 시뮬레이션으로 대체하세요.
- **두 탭 테스트**: 같은 맥북의 두 탭은 WebRTC 루프백으로 연결됩니다. 실제 두 기기 테스트는 같은 Wi-Fi에서 `http://<맥북 IP>:8000` 으로 접속하면 됩니다 (CORS는 localhost만 허용하므로, 외부 IP 접속 시 `app/main.py`의 `allow_origin_regex`를 조정하세요).
- **Piper TTS**: `brew install piper` + `voices/ko_KR-medium.onnx` 다운로드 후 `voices/`에 넣으면 내레이션이 켜집니다. 없어도 나머지 기능은 동작합니다.
- **Ollama**: `brew install --cask ollama` 후 `ollama pull qwen3:0.6b`를 하면 피싱 분석이 LLM 모드로 동작합니다. 없어도 규칙 휴리스틱으로 동작합니다.
- **학습은 맥북에서 금지**: WavLM 파인튜닝은 RTX A4000(16GB)급 GPU가 필요합니다. 맥북에서는 `checkpoints/detector-best/model.pt`를 미리 받아 두면 학습된 모델로 추론됩니다.

## 2) 사용한 모델

| 모델 | 역할 | 비고 |
|---|---|---|
| **WavLM-base** (`microsoft/wavlm-base`) | 음향 탐지 (Track A) | 0.5초 wav → Attention Pooling → FAKE 확률 |
| **Qwen3-8B** (Unsloth 4bit + LoRA) | 텍스트 사기 판별 (Track B) | `/no_think`, JSON만 출력, GGUF Q4_K_M 변환 |
| **Qwen3-0.6B** (Ollama) | 피싱 분석 폴백 | 로컬 LLM이 있을 때 사용 |
| **Qwen3-TTS 0.6B/1.7B** | 발표용 클론 샘플 사전 렌더링 | 3초 클로닝, 한국어 |
| **Piper** | 실시간 TTS 내레이션 | CPU 실시간, 한국어 음성 |
| 휴리스틱 (스펙트럼 특성) | 학습 전 데모 폴백 | 고주파 버즈 비율 기반, UI에 DEMO 표시 |

## 3) 사용한 데이터셋

| 데이터셋 | 용도 | 상태 |
|---|---|---|
| **ASVspoof 2019 LA** (bonafide/spoof) | 음향 탐지 학습 (사람/AI) | `data/raw/real`, `data/raw/fake`에 배치 |
| **LibriSpeech train-clean-100** | 깨끗한 사람 음성 보완 | 선택 |
| **KSponSpeech / Common Voice 한국어** | 한국어 검증 | 선택 |
| **합성 데모 데이터** (`train/make_data.py --demo`) | 파이프라인 즉시 검증 | 현재 포함 (93/12/11건) |
| **피싱 텍스트 20건** (`train/make_phishing_data.py`) | Qwen3-8B LoRA 학습 | 사기 50% / 정상 50% 균형, train/val 분리 |

## 4) 파인튜닝 방법

### Stage 1 — WavLM 탐지기 (`train/train_detector.py`)

1. `make_data.py`가 모든 음성을 **16kHz·모노·0.5초**로 통일하고, 발화 단위로 train/val/test 80/10/10 분할
2. WavLM 인코더 동결 → 분류 헤드만 학습 (`--freeze-all`, 3 epoch)
3. 상위 4개 레이어만 풀어서 학습 (`--unfreeze-top 4`, 10 epoch, bf16)
4. 평가 지표: **EER / AUC-ROC** (정확도보다 임계값 문제에 적합)

### Stage 2 — Qwen3-8B LoRA (`train/train_phishing.py`)

1. Unsloth 4bit 로드, LoRA r=16, 전 투영 모듈 타깃
2. 채팅 템플릿 + `/no_think` 강제, JSON만 출력하도록 학습
3. `max_steps=40`, lr 2e-4, adamw_8bit → LoRA 저장 후 **GGUF Q4_K_M** 변환

## 5) 성능을 향상시킨 방법

| 문제 | 해결책 |
|---|---|
| 단발 노이즈 오탐 | **EMA 스무딩(0.6/0.4) + 연속 FAKE 카운트** — 레이더와 Verdict가 같은 EMA 표시 |
| 음향 단독 한계 | **하이브리드 스코어링** — 음향 60% + 텍스트 사기 분석 40% |
| Thinking 지연 | `/no_think` 강제 + `num_predict` 제한 |
| VRAM 초과 | 개발/시연 모델 로딩 분리, 4bit 양자화 + LoRA |
| 스피커 에코 | WebRTC `echoCancellation` + 파일 주입/시뮬레이션 모드 |
| 키워드 회피 | 0.5초 음향 1차 경고 + LLM 문맥 분석 |
| 한국어 부재 | 한국어 피싱 시나리오 균형 데이터셋 |

## 6) 검증

```bash
python tests/run_tests.py   # 무음, 백그라운드 실행 가능 (현재 31개 PASS)
```
