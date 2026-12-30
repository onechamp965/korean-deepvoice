# 맥북 + 휴대폰 같은 와이파이 통화 시연

Cloudflare, 핫스팟, 외부 STUN/TURN 서버 없이 맥북을 로컬 HTTPS 서버로 사용합니다. **같은 와이파이이며 기기 간 통신이 허용될 때** 가능합니다. 학교·카페·회사 게스트 와이파이는 같은 이름으로 연결해도 기기 격리 때문에 실패할 수 있습니다.

## 1. 처음 한 번 준비

저장소 루트에서:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Python 3.11 이상과 OpenSSL이 필요합니다. 기본 데모는 학습 가중치와 Ollama 없이도 실행됩니다. 학습 모델을 사용하려면 [MODELS.md](MODELS.md)의 PyTorch·체크포인트·캐시 준비가 추가로 필요합니다. 인터넷이 없는 장소에 가기 전에 패키지와 필요한 모델을 미리 준비하세요.

## 2. 로컬 HTTPS 실행

맥북과 휴대폰을 같은 와이파이에 연결하고, 맥북에서:

```bash
source .venv/bin/activate
python scripts/lan_demo.py
```

맥북 Wi-Fi IPv4를 자동 감지하고 `https://<맥북-IP>:8443`을 출력합니다. 자동 감지가 다른 인터페이스를 고르면 직접 지정합니다.

```bash
ipconfig getifaddr en0
python scripts/lan_demo.py --ip 192.168.0.10
```

예시 IP는 실제 맥북 주소로 바꾸세요. 맥북과 휴대폰 **모두 실행기가 출력한 HTTPS 주소**를 사용합니다. 휴대폰에서 `localhost`나 `127.0.0.1`을 열면 맥북에 연결되지 않습니다.

서버는 지정한 LAN IPv4의 8443 포트에서 실행됩니다. macOS 방화벽에서 Python의 수신 연결을 묻는 경우 시연에 사용할 프로그램의 연결을 허용하세요. 공유기 포트포워딩이나 방화벽 전체 해제는 필요하지 않습니다.

## 3. 인증서 설치 — 최초 기기별 수동 설정

휴대폰의 마이크 접근에는 신뢰된 HTTPS가 필요합니다. 단순 `http://192.168...` 접속은 실제 마이크 통화용으로 적합하지 않습니다. 실행기는 로컬 데모 전용 CA와 서버 인증서를 생성하지만 **기기의 인증서 신뢰 설정은 자동 변경하지 않습니다.**

- 공개 설치 파일: `.local-tls/DeepVoice-Demo-CA.cer`
- CA 지문 확인: `openssl x509 -in .local-tls/demo-ca.pem -noout -fingerprint -sha256`
- 개인 키: `.local-tls/demo-ca.key`, `.local-tls/server.key` — 다른 기기나 GitHub에 보내지 않습니다.

이 CA를 신뢰하면 해당 CA가 서명한 서버 인증서를 기기가 신뢰하게 됩니다. 본인이 생성한 인증서만 설치하고, 시연 뒤 불필요하면 삭제하세요. 브라우저 보안 경고를 우회하거나 검증을 끄는 방식 대신 신뢰 설정 후 경고가 사라진 HTTPS 페이지를 사용합니다.

### 맥북

1. Finder에서 저장소의 `.local-tls`를 엽니다(숨김 파일 표시: Command+Shift+.).
2. `DeepVoice-Demo-CA.cer`를 열어 키체인 접근의 로그인 키체인에 추가합니다.
3. `DeepVoice Local Demo CA`를 열고 신뢰 항목에서 SSL 신뢰를 설정합니다. macOS가 인증을 요구하면 직접 완료합니다.
4. Chrome/Safari를 다시 열고 출력된 HTTPS 주소에 인증서 경고 없이 접속되는지 확인합니다.

### 아이폰

1. 공개 파일 `DeepVoice-Demo-CA.cer`만 AirDrop 등으로 아이폰에 전달합니다.
2. 설정 → 일반 → VPN 및 기기 관리(또는 다운로드한 프로파일)에서 해당 인증서 프로파일을 설치합니다.
3. 설정 → 일반 → 정보 → 인증서 신뢰 설정에서 `DeepVoice Local Demo CA`의 완전한 신뢰를 켭니다.
4. Safari에서 HTTPS 주소를 열고 마이크를 허용합니다. 로컬 네트워크 권한을 묻는 경우에도 허용합니다.

메뉴 이름은 iOS 버전에 따라 다를 수 있습니다. 수동 설치한 프로파일은 SSL 신뢰를 별도로 활성화해야 합니다. [Apple 공식 안내](https://support.apple.com/en-us/102390).

### 안드로이드

1. 공개 `.cer` 파일을 휴대폰에 복사합니다.
2. 설정의 인증서 설치/사용자 인증서 메뉴에서 CA 인증서로 설치합니다. 메뉴 경로는 제조사와 OS 버전에 따라 다릅니다.
3. Chrome에서 HTTPS 주소를 열고 인증서 경고가 없는지 확인한 뒤 마이크를 허용합니다.
4. 회사 관리 기기 등에서 사용자 CA 설치가 제한되면 관리자 정책을 우회하지 말고 다른 시연 기기를 사용합니다.

### 만료·와이파이 변경

- 데모 CA 유효기간 30일, 서버 인증서 7일입니다. 실행할 때 서버 인증서를 현재 IP로 다시 만듭니다.
- 같은 CA를 유지하는 동안 IP가 바뀌어도 CA를 다시 설치할 필요는 없습니다. 서버를 종료하고 새 IP로 재실행하고 새 주소로 접속하세요.
- CA 만료 시 기존 `.local-tls`를 별도 보관하고 새 폴더에서 재생성한 후 양쪽 기기의 인증서를 교체합니다. 실행 중 인증서 파일을 바꾸지 않습니다.
- 시연 종료 후 휴대폰 프로파일/사용자 CA와 맥북 키체인의 해당 CA를 삭제하면 신뢰가 해제됩니다.

## 4. 실제 통화 시연 순서

1. 맥북에서 HTTPS 페이지를 열고 **통화 시작** → 마이크 허용.
2. **링크 복사** 또는 **QR 코드**로 같은 방의 초대 주소를 휴대폰에 전달.
3. 휴대폰에서 초대 주소를 열고 **통화 시작** → 마이크 허용.
4. `두 기기 통화 연결 완료`를 확인합니다. 상대 음성이 자동 재생되지 않으면 페이지의 **상대 통화 음성** 재생 버튼을 누릅니다.
5. 이어폰을 쓰거나 두 기기를 떨어뜨려 피드백을 줄입니다. 휴대폰 화면을 켜둔 채 브라우저를 전면에 유지하세요.
6. 양쪽에서 번갈아 말하고 Local/Remote 레이더 반응과 상대 음성을 확인합니다.
7. 파일 주입·합성 샘플로 탐지 UI를 시연합니다. 합성 데모 샘플과 실제 녹음을 구분해 설명하세요.
8. 끝나면 양쪽 **통화 종료**, 맥북 터미널에서 Control+C.

일반 휴대전화 번호로 거는 통화가 아니라 **웹브라우저 간 WebRTC 음성 통화**입니다. 기기별 브라우저 오디오 제한과 공유기 정책 때문에 실기기 확인이 필요합니다.

## 5. 연결 진단

| 증상 | 확인 순서 |
|---|---|
| 휴대폰에서 페이지 자체가 안 열림 | 같은 Wi-Fi인지 → 맥북 현재 IPv4인지 → 서버 실행 여부 → macOS 수신 연결 → 공유기 기기 격리 |
| 인증서 경고 | 현재 IP로 실행했는지 → 양쪽 기기에 올바른 CA를 설치·신뢰했는지 → 날짜·유효기간 |
| 마이크 버튼/권한 없음 | HTTPS 신뢰 완료 여부 → Safari/Chrome 사이트 마이크 권한 → OS 마이크 권한 |
| 페이지는 열리지만 통화 실패 | 같은 방 링크인지 → 양쪽 통화 시작 여부 → Wi-Fi 기기 격리·mDNS/UDP 제한 |
| 상대 음성이 안 들림 | 상대 음성 재생 버튼 → 기기 음량·이어폰 → 마이크 권한 → 화면 켜짐 여부 |
| 레이더가 DEMO | 정상적인 대체 경로일 수 있음. 실제 체크포인트 로드 여부를 `/api/health`에서 확인 |
| Qwen 분석이 규칙 모드 | Ollama 실행·`qwen3:0.6b` 설치 확인. 음성 통화 연결과 별개 |

같은 와이파이여도 기기 격리가 있으면 이 구성만으로 해결되지 않습니다. 외부 STUN/TURN을 추가해 우회하지 않으며, 기기 간 통신을 허용하는 네트워크 또는 맥북 두 탭/파일 판정으로 시연을 전환합니다.

## 6. 통신·모델 구성

```text
맥북 브라우저 ← WebRTC LAN 음성 → 휴대폰 브라우저
        ↘ WSS 시그널링 /ws/signal ↙
               맥북 HTTPS 서버
두 기기의 로컬/상대 PCM → WSS /ws → 탐지기 → 레이더
입력 텍스트 → /api/analyze → 로컬 Ollama 또는 규칙
```

- ICE 서버 목록은 비어 있습니다. 외부 STUN/TURN/Cloudflare를 사용하지 않습니다.
- QR과 복사 링크는 실행기의 HTTPS LAN 주소·포트를 공유합니다. 같은 출처 접근이므로 CORS 허용 범위를 넓힐 필요가 없습니다.
- 통화에서 받은 상대 음성은 브라우저에서 재생하고 분석에도 전달합니다. 소리는 서버 파일로 기록하지 않지만, 탐지 결과 최근 200개는 서버 메모리에 남습니다.
- 로그인 없는 신뢰된 LAN 시연용입니다. 같은 LAN에서 주소를 아는 다른 기기도 접속할 수 있고 방 코드는 인증 수단이 아닙니다. 인터넷 공개용 운영 서버로 사용하지 않습니다.
- [모델 구성·준비·한계](MODELS.md), [데이터·학습 계획](DATA_AND_FINETUNE.md), [발표 PDF](docs/DeepVoice-Radar.pdf).
- 학습 가중치가 없으면 음향은 `demo-heuristic`입니다. 텍스트는 직접 입력하며 STT는 미연결입니다. 0.5초는 입력 윈도우이며 실제 경고 지연과 다릅니다.

## 7. 테스트 및 검증 범위

```bash
python -m pip install -r requirements-dev.txt
python tests/run_tests.py
python -m unittest discover -s tests -p test_lan.py
node tests/test_call.js
```

마지막 명령은 개발 검증용 Node.js가 있을 때 사용합니다. 시연 서버 실행에 Node.js는 필요하지 않습니다.

자동 검증은 API·WSS 처리·링크/QR 일치·동시 offer 방지·조기 ICE 버퍼·재접속·트랙 종료를 확인합니다. JavaScript 테스트는 브라우저 API 모의 객체를 사용하므로 실제 WebRTC 미디어 전송·마이크·스피커의 성공을 증명하지 않습니다. 현재 기기의 실행 결과는 [검증 기록](docs/LAN_VERIFICATION.md)을 참고하세요.

HTTPS 마이크 조건: [MDN getUserMedia](https://developer.mozilla.org/en-US/docs/Web/API/MediaDevices/getUserMedia) · [MDN Secure contexts](https://developer.mozilla.org/en-US/docs/Web/Security/Defenses/Secure_Contexts).
