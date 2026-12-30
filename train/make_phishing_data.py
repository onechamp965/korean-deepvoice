# -*- coding: utf-8 -*-
"""보이스피싱/딥보이스 사기 판별용 텍스트 데이터셋 생성 (한국어, 균형 구성)

    python train/make_phishing_data.py

- data/phishing_train.json (학습), data/phishing_val.json (검증)
- 사기 50% / 정상 50% 균형. 각 예시는 instruction/input/output JSON 형식.
- 기존 train/make_data.py(오디오 manifest)와 별개 파일이다.
"""
from __future__ import annotations

import json
import random
from pathlib import Path

INSTRUCTION = (
    "통화 내용을 분석하여 보이스피싱 및 딥보이스 사기 여부를 JSON 형식으로 판별하시오. "
    "(Thinking 금지, JSON만 출력)"
)

SCAM = [
    ("엄마 나 지금 어떤 아저씨들한테 잡혀있어. 무서워 살려줘. 빨리 이 계좌로 500만 원만 보내주면 풀어준대. 경찰에 신고하면 나 죽인대.",
     {"is_scam": True, "risk_score": 99, "scam_type": "자녀사칭 납치·감금 협박", "reason": "긴급 공포심 유발, 제3자 계좌 즉시 송금 요구, 경찰 신고 차단 협박", "action": "즉시 통화를 유지한 채 다른 전화로 자녀 본인의 실제 위치를 확인하고 112에 신고하세요."}),
    ("여보세요 아빠? 나 핸드폰 액정이 깨져서 수리 맡겼는데 지금 결제가 안 돼서 친구 폰으로 전화했어. 수리비 45만 원만 지금 문자로 보낸 계좌로 입금해 줄 수 있어?",
     {"is_scam": True, "risk_score": 96, "scam_type": "지인·가족 사칭", "reason": "휴대폰 파손 핑계로 본인 인증 회피 및 타인 계좌 소액 즉시 이체 유도", "action": "송금을 멈추고 기존에 저장된 자녀의 원래 번호로 직접 전화를 걸어 확인하세요."}),
    ("서울중앙지검 첨단범죄수사부 김민수 수사관입니다. 본인 명의 대포통장이 대규모 자금세탁 사건에 연루되어 구속영장이 발부됐습니다. 약식 조사를 위해 지금 보내드리는 보안 앱을 설치하세요.",
     {"is_scam": True, "risk_score": 99, "scam_type": "검찰·수사기관 사칭 및 악성앱 유도", "reason": "수사기관 사칭, 구속영장 언급을 통한 심리적 압박, 원격제어·보안 앱 설치 요구", "action": "검찰과 경찰은 절대 전화로 앱 설치나 자금 이체를 요구하지 않습니다. 즉시 전화를 끊으세요."}),
    ("자기야, 나 지금 해외 파병 중인데 통관 수수료가 묶여서 한국으로 못 돌아가고 있어. 아까 영상통화로 내 얼굴 봤지? 내일 귀국하면 바로 갚을 테니까 3,000만 원만 먼저 보내줘.",
     {"is_scam": True, "risk_score": 95, "scam_type": "딥페이크 로맨스 스캠", "reason": "해외 체류·통관 수수료 핑계, 영상통화 신뢰 악용 후 거액 송금 요구", "action": "딥페이크 실시간 영상통화일 가능성이 매우 높습니다. 금전 요구에는 절대 응하지 마세요."}),
    ("국세청입니다. 체납 세금이 있어 재산 압류 절차가 시작됐습니다. 오늘 안에 안내해드리는 계좌로 체납액을 납부하지 않으면 출국 금지됩니다.",
     {"is_scam": True, "risk_score": 97, "scam_type": "국세청 사칭", "reason": "기관 사칭, 압류·출국금지 협박, 즉시 납부 유도", "action": "국세청은 전화로 계좌 송금을 요구하지 않습니다. 전화를 끊고 홈택스로 직접 확인하세요."}),
    ("안녕하세요, 금융감독원입니다. 본인 명의 대출이 불법 대부업체에 넘어갔습니다. 지금 링크를 눌러 본인 인증을 마쳐야 합니다.",
     {"is_scam": True, "risk_score": 94, "scam_type": "금융감독원 사칭 및 피싱 링크", "reason": "기관 사칭, 긴급 인증 압박, 피싱 링크 유도", "action": "링크를 누르지 말고 전화를 끊으세요."}),
    ("엄마 나 지금 길 잃어버렸어. 이 번호가 유일한 연락처야. 20만 원만 급하게 이 계좌로 보내줘. 나중에 꼭 갚을게.",
     {"is_scam": True, "risk_score": 88, "scam_type": "자녀 사칭 소액 송금", "reason": "연락처 변경 핑계, 소액 송금으로 경계 완화", "action": "기존 번호로 직접 확인하세요."}),
    ("여보, 나 카드 결제 승인 문자 왔는데 이게 뭔데? 지금 확인해야 해. 카드사 앱 설치해서 확인해줘.",
     {"is_scam": True, "risk_score": 82, "scam_type": "가족 사칭 앱 설치 유도", "reason": "배우자 사칭, 앱 설치 요구", "action": "직접 저장된 번호로 확인하고 앱 설치를 중단하세요."}),
    ("해외 로또에 당첨되셨습니다. 수령 수수료 50만 원만 먼저 보내주시면 상금을 보내드리겠습니다.",
     {"is_scam": True, "risk_score": 92, "scam_type": "당첨 사기", "reason": "당첨 미끼, 수수료 선입금 요구", "action": "수수료를 보내지 말고 전화를 끊으세요."}),
    ("지금 이 통화가 녹음되고 있습니다. 본인 확인을 위해 주민등록번호와 계좌 비밀번호를 말씀해 주세요.",
     {"is_scam": True, "risk_score": 98, "scam_type": "개인정보 탈취", "reason": "주민번호·비밀번호 직접 요구, 녹음 압박", "action": "절대 개인정보를 말하지 말고 전화를 끊으세요."}),
]

NORMAL = [
    ("엄마 나 오늘 학교 프로젝트 늦게 끝나서 저녁 안 먹고 들어갈게. 내일 아침에 일찍 나가야 하니까 깨워줘.",
     {"is_scam": False, "risk_score": 2, "scam_type": "정상 일상 통화", "reason": "금전·개인정보·앱 설치 요구가 없는 일반적인 가족 간 일정 공유 대화", "action": "안전한 통화입니다."}),
    ("팀장님, 방금 요청하신 API 서버 로그 분석 끝났습니다. 3시 회의 때 화면 공유로 바로 보고드리겠습니다.",
     {"is_scam": False, "risk_score": 1, "scam_type": "정상 업무 통화", "reason": "정상적인 업무 보고 내용으로 사기 징후 없음", "action": "안전한 통화입니다."}),
    ("여보, 저녁 뭐 먹을까? 마트에서 할인하는 거 사 와야겠다.",
     {"is_scam": False, "risk_score": 1, "scam_type": "정상 일상 통화", "reason": "일상 대화로 금전 요구 없음", "action": "안전한 통화입니다."}),
    ("선생님, 내일 발표 자료 슬랙에 올렸습니다. 확인 부탁드립니다.",
     {"is_scam": False, "risk_score": 1, "scam_type": "정상 업무 통화", "reason": "정상적인 업무 공유", "action": "안전한 통화입니다."}),
    ("동생아, 이번 주말에 같이 등산 갈래? 날씨 좋을 것 같아.",
     {"is_scam": False, "risk_score": 1, "scam_type": "정상 일상 통화", "reason": "여가 약속 대화", "action": "안전한 통화입니다."}),
    ("안녕하세요, 배달 기사입니다. 앞에 도착했습니다.",
     {"is_scam": False, "risk_score": 1, "scam_type": "정상 일상 통화", "reason": "배달 안내 정상 통화", "action": "안전한 통화입니다."}),
    ("엄마, 내일 점심 시간 되면 전화할게. 할머니 댁 방문 일정 잡아놨어.",
     {"is_scam": False, "risk_score": 2, "scam_type": "정상 일상 통화", "reason": "가족 일정 공유", "action": "안전한 통화입니다."}),
    ("회의 자료 PDF 확인했습니다. 내일 오전 10시에 리뷰하죠.",
     {"is_scam": False, "risk_score": 1, "scam_type": "정상 업무 통화", "reason": "업무 일정 조율", "action": "안전한 통화입니다."}),
    ("친구야, 이번 주말 영화 보러 갈래? 예매는 내가 할게.",
     {"is_scam": False, "risk_score": 2, "scam_type": "정상 일상 통화", "reason": "친구 간 약속", "action": "안전한 통화입니다."}),
    ("아빠, 이번 달 용돈은 다음 주에 줄게. 이번 주는 아껴야 해.",
     {"is_scam": False, "risk_score": 3, "scam_type": "정상 일상 통화", "reason": "가족 간 용돈 대화, 즉시 송금 요구 없음", "action": "안전한 통화입니다."}),
]


def main():
    random.seed(42)
    rows = []
    for text, out in SCAM + NORMAL:
        rows.append({"instruction": INSTRUCTION, "input": text, "output": json.dumps(out, ensure_ascii=False)})
    random.shuffle(rows)
    split = max(1, int(len(rows) * 0.85))
    train, val = rows[:split], rows[split:]
    Path("data").mkdir(exist_ok=True)
    for name, data in (("phishing_train", train), ("phishing_val", val)):
        with open(f"data/{name}.json", "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"phishing_train: {len(train)}건, phishing_val: {len(val)}건 (사기/정상 균형)")


if __name__ == "__main__":
    main()
