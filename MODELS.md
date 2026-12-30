# DeepVoice Radar 모델 구성과 준비 방법

2026-12-30 저장소 코드 기준 정리입니다. 발표 자료의 목표 구성과 현재 연결된 모델을 구분합니다. 모델 가중치 다운로드·학습·실기기 성능 시험은 이번 문서 정리에서 수행하지 않았습니다.

## 1. 모델 한눈에 보기

| 구분 | 모델 / 코드 식별자 | 역할 | 현재 구현 상태 |
|---|---|---|---|
| Track A | WavLM-base · `microsoft/wavlm-base` + Attention Pooling + 분류 헤드 | 16kHz 음성에서 REAL/FAKE 확률 산출 | 학습·추론 코드 있음. 체크포인트가 있어야 학습 모델로 동작 |
| Track A 대체 경로 | 스펙트럼 휴리스틱 | 학습 전 UI·스트리밍 시연 | 체크포인트 부재·로드 실패 시 `demo-heuristic`. 학습 모델이 아님 |
| Track B 현재 경로 | Ollama `qwen3:0.6b` | 입력 텍스트의 사기 여부·유형·대응 행동 분석 | `app/phishing.py`에서 로컬 Ollama 호출. 실패하면 `demo-rules` |
| Track B 발표·학습 구성 | `unsloth/Qwen3-8B-unsloth-bnb-4bit` | 사기 판별 LoRA 학습 → GGUF Q4_K_M | 학습 스크립트 있음. 생성된 8B 모델을 앱이 자동 선택하는 연결은 없음 |
| 선택 연구 경로 | WavLM + `Qwen/Qwen3-0.6B` LoRA | 오디오 특징을 Projector로 전달해 REAL/FAKE 분류 | 별도 학습 스크립트 있음. 현재 앱 탐지기와 미연결 |
| 시연용 음성 생성 계획 | Qwen3-TTS 0.6B / 1.7B | 발표용 합성·클론 샘플 사전 제작 | 기존 문서의 후보. 실행 코드·정확한 체크포인트·생성 결과는 저장소에 없음 |
| 로컬 내레이션 | Piper + `voices/ko_KR-medium.onnx` | `/api/tts`에서 WAV 합성 | 호출 코드 있음. 실행 파일·음성 모델 별도 준비 필요 |

현재 저장소에는 학습된 `.pt`, `.gguf`, `.safetensors` 가중치가 포함되지 않습니다. `.gitignore`에서 `checkpoints/`, `models/`와 해당 파일 확장자를 제외합니다. Piper의 파일명은 코드가 기대하는 경로이며, 한국어 모델의 배포처·호환성·품질을 검증했다는 뜻은 아닙니다.

## 2. 실제 추론 흐름

```text
마이크/상대방 음성 → 0.5초 PCM → Detector
  ├─ checkpoints/detector-best/model.pt 로드 성공 → WavLM + 분류 헤드
  └─ 체크포인트 없음/실패 → 스펙트럼 휴리스틱(DEMO)

화면에 입력한 통화 텍스트 → /api/analyze → analyze_text
  ├─ 로컬 Ollama qwen3:0.6b 응답 성공 → JSON 분석 결과
  └─ 실패/빈 응답/JSON 파싱 실패 → 규칙 기반 분석(DEMO)

내레이션 텍스트 → /api/tts → Piper + 별도 음성 모델 → WAV
```

Track B는 현재 화면에 입력한 텍스트를 사용합니다. 통화 음성을 자동 전사하는 STT 모델은 연결되어 있지 않습니다. Qwen3-TTS와 Piper는 음성 생성용이며 딥보이스 탐지 모델과 역할이 다릅니다.

## 3. WavLM 음향 탐지기

- 구현: [추론 래퍼](app/detector.py), [학습 스크립트](train/train_detector.py)
- 구조: WavLM 프레임 특징 → Attention Pooling → Linear/GELU/Dropout/Linear → logit → sigmoid FAKE 확률.
- 입력 전처리 기본값: 16kHz 모노, 윈도우 0.5초, 학습 데이터 슬라이싱 간격 0.25초.
- 추론 장치: 현재 코드는 CUDA가 있으면 CUDA, 없으면 CPU를 선택합니다. MPS 자동 선택은 구현되어 있지 않습니다.

저장소 루트에서 학습 환경을 준비한 뒤 실행합니다. `torch`는 별도 설치가 필요합니다.

```bash
# 실제 음성 데이터는 data/raw/real 및 data/raw/fake에 준비
python train/make_data.py --input data/raw --output data/processed

# 인코더 동결, 헤드 학습 시험
python train/train_detector.py --freeze-all --epochs 3 --output checkpoints/detector-head

# 상위 4개 레이어 + 헤드 학습
python train/train_detector.py --unfreeze-top 4 --epochs 10
```

**두 학습 명령은 각각 베이스 모델에서 새로 시작합니다.** 현재 스크립트에는 `--resume`이나 이전 헤드를 이어받는 인자가 없습니다. 동결 학습 결과를 이어서 미세조정하려면 체크포인트 로딩 기능을 추가해야 합니다.

기본 산출물은 다음과 같습니다.

```text
checkpoints/detector-best/
  model.pt       # state_dict, model_name, 동결 설정
  config.json    # 학습 실행 인자
  metrics.json   # 최적 validation EER/AUC/accuracy
```

앱을 재시작하면 위 경로를 확인해 로드합니다. 베이스 모델은 `from_pretrained`로 초기화하므로, 오프라인 실행 전 해당 모델의 로컬 캐시도 준비해야 합니다. 학습 스크립트의 `metrics.json`은 validation 결과이며 독립 test 성능과 구분해야 합니다.

## 4. 텍스트 사기 분석: 현재 0.6B와 계획 8B

### 현재 앱 경로

Ollama가 설치·실행 중인 환경에서:

```bash
ollama pull qwen3:0.6b
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

`app/phishing.py`는 `http://127.0.0.1:11434/api/chat`에 요청합니다. 모델 이름은 `qwen3:0.6b`로 고정되어 있으며, `/no_think`, temperature 0.1, `num_predict=300`, 요청 제한시간 8초를 사용합니다. 실패하면 규칙 기반으로 전환합니다.

### Qwen3-8B LoRA 학습 경로

구현: [데이터 생성](train/make_phishing_data.py), [학습·GGUF 변환](train/train_phishing.py).

```bash
python train/make_phishing_data.py
python train/train_phishing.py
```

별도 CUDA 학습 환경에 PyTorch, Unsloth, datasets, trl 등 호환 패키지가 필요합니다. 현재 `requirements.txt`만으로 이 학습 환경이 완성되지는 않습니다.

| 항목 | 코드 설정 |
|---|---|
| 베이스 | `unsloth/Qwen3-8B-unsloth-bnb-4bit`, 4bit 로딩 |
| LoRA | r=16, alpha=16, dropout=0 |
| 대상 | q/k/v/o 및 gate/up/down projection |
| 학습 | batch 2 × 누적 4, 최대 40 step, lr 2e-4, bf16 |
| 문맥 길이 | 1024 |
| 출력 | `models/deepvoice_qwen3_lora/`, `models/deepvoice_qwen3_gguf/` |
| 변환 | `q4_k_m` |

8B 모델을 사용하려면 학습·변환 외에 Ollama 등록과 `app/phishing.py`의 모델 이름 변경이 필요합니다. 현재 코드는 GGUF 디렉터리를 자동 검색하거나 8B를 우선 선택하지 않습니다. 생성 데이터와 짧은 학습 설정은 파이프라인 시험용으로 보고, 별도 평가 전 성능 향상을 확정하지 않습니다.

## 5. 선택 경로: WavLM + Qwen3-0.6B 융합

[train/train_qwen3.py](train/train_qwen3.py)는 음향 특징을 Qwen 임베딩 공간으로 투영하는 별도 실험입니다. Track B의 텍스트 분석용 Ollama 0.6B와 구분해야 합니다.

```bash
python train/train_qwen3.py --epochs 5
```

산출물: `checkpoints/qwen3-radar-best/`의 `adapter/`, `projector.pt`, `head.pt`, `metrics.json`. 현재 `app/detector.py`는 이 산출물을 로드하지 않습니다. 기본 WavLM과 같은 테스트셋에서 비교하고 앱 추론 연결을 구현한 후 채택 여부를 결정해야 합니다.

## 6. 실행 상태 확인과 발표 시 설명

```bash
curl http://127.0.0.1:8000/api/health
curl http://127.0.0.1:8000/api/status
curl -X POST http://127.0.0.1:8000/api/analyze \
  -H 'Content-Type: application/json' \
  -d '{"text":"오늘 회의는 오후 세 시입니다."}'
```

- 음향: `wavlm-model`이면 체크포인트 로드, `demo-heuristic`이면 데모 대체 경로입니다.
- 텍스트: 실제 분석 응답의 `mode`가 `ollama-qwen3`인지 `demo-rules`인지 확인합니다. `/api/status`의 LLM 표시는 Ollama 서버 접속 여부만 확인하므로 모델 설치·추론 성공을 보장하지 않습니다.
- TTS: `/api/status`의 `piper`는 실행 파일·기본 모델 파일 존재 확인입니다. 합성 품질 검증과 구분합니다.
- 0.5초는 입력 윈도우 크기입니다. 종단 지연과 경고 발생 시간은 별도 실측이 필요합니다.
- 실제 한국어 탐지 성능은 독립 평가 데이터의 EER/AUC 등으로 보고합니다. 데모 데이터의 정확도를 실제 통화 성능으로 사용하지 않습니다.

## 7. 남은 모델 작업

- 실제 학습 체크포인트, 베이스 모델 버전·리비전, 데이터 분할, 학습 로그 및 평가 결과 확보.
- 한국어·미학습 합성 엔진·통화 코덱 조건별 평가.
- 8B GGUF의 앱 연결 및 0.6B 대비 지연·정확도 비교.
- 필요 시 로컬 STT 연결 및 음성→텍스트 전체 지연 측정.
- TTS 체크포인트·음성 파일의 정확한 배포처와 사용 조건 확인.
- 가중치 배포 시 GitHub Release 또는 모델 저장소 주소, 파일 해시, 라이선스, 설치 경로 문서화.

관련 문서: [발표 PDF](docs/DeepVoice-Radar.pdf) · [데이터 및 학습 계획](DATA_AND_FINETUNE.md) · [기존 모델 검토](MODEL_REVIEW.md) · [맥북 실행 안내](MACBOOK_TESTING.md). 기존 문서와 구현 상태 설명이 다를 경우 이 문서의 확인 날짜와 연결된 코드를 함께 확인하세요.
