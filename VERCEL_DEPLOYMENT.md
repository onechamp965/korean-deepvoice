# Vercel 공개 시연 배포

- 공개 주소: https://deepvoice-radar.vercel.app
- 배포일: 2026-12-30
- Vercel 프로젝트: `deepvoice-radar`

## 사용법

1. 맥북과 휴대폰에서 위 주소를 엽니다. 로컬 CA를 설치할 필요가 없습니다.
2. 맥북에서 통화 시작 → 마이크 허용 → 링크 복사/QR로 같은 방을 공유합니다.
3. 휴대폰에서도 통화 시작과 마이크 허용을 완료합니다.
4. 소리가 자동 재생되지 않으면 상대 통화 음성 재생 버튼을 누릅니다.

현재 ICE 서버 목록이 비어 있으므로 통화는 기기 간 통신이 가능한 같은 Wi-Fi에서 시험하세요. 공개 웹페이지에 접속된다는 사실만으로 다른 네트워크 사이의 음성 통화가 보장되지는 않습니다.

## 공개 배포와 로컬 시연의 차이

| 항목 | Vercel 공개 데모 | 맥북 로컬 HTTPS |
|---|---|---|
| 접속 | 공개 HTTPS 주소 | 맥북 LAN IP |
| 인증서 | Vercel 관리 | 기기별 CA 수동 신뢰 |
| 서버 음향 처리 | Vercel로 PCM 전송 | 맥북에서 처리 |
| 현재 음향 판정 | `demo-heuristic` | 체크포인트 없으면 `demo-heuristic` |
| LLM / TTS | Ollama·Piper 미설치, 규칙/사용 불가 | 설치 시 로컬 사용 |
| 방 상태 | 함수 인스턴스 메모리 | 단일 맥북 프로세스 메모리 |

**공개 배포는 온프레미스 구성이 아닙니다.** 음향 분석용 PCM이 Vercel 서버로 전송됩니다. 실제 학습 모델은 업로드하지 않았으며 현재 판정은 데모 휴리스틱입니다. 홈페이지에도 클라우드 데모 안내를 표시합니다.

## 배포 재현

저장소 루트에서, Vercel CLI 로그인 후 실행합니다.

```bash
python3 scripts/prepare_vercel.py --output /tmp/deepvoice-vercel-build
vercel deploy --prod --yes --name deepvoice-radar --cwd /tmp/deepvoice-vercel-build
```

출력 폴더는 새 폴더여야 합니다. 다른 계정에서는 프로젝트 소유자·범위를 확인하고 배포하세요. 현재 배포는 CLI로 수행했으며 GitHub push만으로 자동 배포가 연결되었다고 가정하지 않습니다.

업로드 구성은 `app/`, `web/`, `main.py`, 배포용 의존성·설정뿐입니다. 인증서·개인 키·원본 녹음·학습 가중치·훈련 데이터·로컬 가상환경은 업로드하지 않습니다. `deploy/vercel/requirements.txt`는 추론 데모에 필요한 최소 의존성만 설치합니다.

## 제한과 남은 작업

- Vercel 함수 최대 지속시간 설정은 300초입니다. 연결 종료 후 양쪽에서 통화 종료 → 통화 시작으로 재연결합니다.
- 방 목록·시그널링·최근 결과는 프로세스 메모리에 있습니다. 참가자가 서로 다른 함수 인스턴스로 분산되면 같은 방을 인식하지 못할 수 있습니다. 안정적 다중 사용자 운영에는 인스턴스 간 공유 상태/메시지 전달 구현이 필요합니다.
- 인증 없는 공개 데모입니다. 방 코드는 본인 인증이 아닙니다. 실제 통화 개인정보나 민감한 음성을 넣지 않고 시연용 자료로 시험하세요.
- 모델 기반 실제 딥보이스 탐지 성능이나 휴대폰 양방향 음성 청취 완료를 의미하지 않습니다.

Vercel은 현재 FastAPI ASGI WebSocket을 지원합니다. 함수 시간 제한과 인스턴스 간 상태를 별도로 고려해야 합니다. [공식 WebSocket 안내](https://vercel.com/docs/functions/websockets), [FastAPI 안내](https://vercel.com/docs/frameworks/backend/fastapi).

## 이번 배포 확인 결과

- 공개 홈페이지·`/api/health`·`/api/status`·`/api/lan`·QR: HTTP 200.
- 실제 공개 WSS로 무음 PCM 입력 → SILENCE 응답 확인.
- 공개 WSS 두 클라이언트가 같은 방에 접속(1명→2명)하고 offer 메시지 전달 성공.
- 실제 휴대폰 마이크·스피커·WebRTC 미디어는 사용자 기기 확인 전입니다. 이번 시그널링 성공이 여러 인스턴스에서의 안정성을 보장하지 않습니다.
