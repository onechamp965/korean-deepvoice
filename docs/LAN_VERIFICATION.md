# LAN 통화 구성 검증 기록

확인일: 2026-12-30. 환경: macOS / Python 3.11 / 로컬 HTTPS 실행기.

## 변경 내용

- 같은 Wi-Fi의 맥북·휴대폰용 HTTPS 실행기와 인증서 생성 추가.
- CA 신뢰는 자동 설치하지 않고 기기별 수동 설치 안내 제공.
- QR·초대 링크가 동일한 HTTPS LAN 주소를 사용하도록 통일.
- WebRTC 양쪽의 동시 offer 충돌 방지: 기존 참가자만 최초 offer 생성.
- remote SDP보다 먼저 받은 ICE 후보를 버퍼링.
- 상대 음성 재생 요소 추가, 자동 재생 제한 시 수동 재생 안내.
- 통화 종료 시 마이크 트랙 stop, 상대 퇴장 시 재접속 상태 정리.
- 파일 업로드 의존성 `python-multipart` 명시, 인증서·개인 키·런타임 로그 Git 제외.

## 확인 결과

| 검사 | 결과 | 의미 |
|---|---|---|
| 기존 무음 테스트 | 58 PASS / 0 FAIL | API·데모 탐지·샘플·업로드·시그널링 회귀 확인 |
| LAN 링크·QR 테스트 | 3 PASS | 설정한 HTTPS 주소·포트 일치, localhost→LAN 변환 |
| 통화 JavaScript 모의 테스트 | PASS | offer 주체·ICE 버퍼·answer·재생 호출·종료·재접속 |
| Python/JavaScript 구문 검사 | PASS | 실행기·백엔드·프런트 스크립트 구문 |
| OpenSSL 인증서 체인 | PASS | 생성한 CA가 서버 인증서를 검증 |
| 실제 LAN IPv4 HTTPS | 200 | `/`, `/api/health`, `/api/lan`, `/api/qr` |
| 실제 WSS PCM 입력 | PASS | 무음 PCM 전송 → SILENCE 응답 |
| 실제 WSS 두 클라이언트 | PASS | join·peer-joined·offer 메시지 전달 |

HTTPS와 WSS 연결 검사는 생성한 CA를 지정하고 인증서·호스트명 검증을 활성화한 상태로 실행했습니다. `--insecure`나 인증서 검증 해제를 사용하지 않았습니다.

당시 탐지기는 `demo-heuristic`입니다. 현재 로컬 모델 가중치의 학습이나 성능을 검증한 결과가 아닙니다.

## 남은 실기기 확인

- 맥북·휴대폰 인증서 수동 설치/신뢰 및 브라우저 마이크 허용.
- 실제 두 기기의 WebRTC ICE 연결·양방향 음성 청취·모바일 자동 재생 동작.
- 현장 Wi-Fi의 기기 격리·UDP/mDNS 정책.
- 실제 모델 정확도와 종단 지연.

WSS 테스트는 메시지 전달 검사이며 실제 SDP나 WebRTC 음성 연결 시험이 아닙니다. 공개 설치용 CA 파일과 개인 키는 GitHub에 포함하지 않았으며 각 시연 환경에서 생성합니다.

## 로컬 환경에서 해결한 문제

기존 공용 Python의 FastAPI/Starlette 버전 조합이 맞지 않아 프로젝트 가상환경에 호환되는 FastAPI와 Uvicorn을 설치했습니다. 누락된 soundfile도 해당 가상환경에만 설치했습니다. 공용 Python 패키지를 제거하거나 변경하지 않았습니다.

macOS 기본 OpenSSL의 경로 처리 때문에 CA serial 파일 기본 위치 생성이 실패하여, 실행기가 명시적인 무작위 인증서 serial을 사용하도록 수정했습니다. 재실행 및 체인 검증 성공을 확인했습니다.
