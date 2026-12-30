# -*- coding: utf-8 -*-
"""통화 텍스트 -> 보이스피싱/딥보이스 사기 판별 (로컬 전용)

우선순위
1) Ollama Qwen3 (qwen3:0.6b) - /no_think 강제, JSON만 출력
2) 로컬 규칙 기반 휴리스틱 (LLM이 없어도 동작, DEMO 표시)
"""
from __future__ import annotations

import json
import re
import urllib.request

SYSTEM_PROMPT = (
    "통화 내용을 분석하여 보이스피싱 및 딥보이스 사기 여부를 JSON 형식으로 판별하시오. "
    "(Thinking 금지, JSON만 출력) /no_think"
)

# 규칙 기반 휴리스틱: (패턴, 가중치, 사기 유형 힌트)
_RULES = [
    (r"(경찰|검찰|수사관|국세청|금융감독|공무원)", 0.25, "기관 사칭"),
    (r"(구속영장|체포|압수|자금세탁|대포통장|범죄)", 0.3, "기관 사칭"),
    (r"(계좌|송금|이체|입금|보내|전송)", 0.25, "금전 요구"),
    (r"(앱|설치|보안|원격|링크)", 0.2, "악성앱 유도"),
    (r"(잡혀|감금|협박|죽|신고하면|무서워|살려)", 0.3, "자녀 사칭 협박"),
    (r"(해외|파병|통관|수수료|로맨스|남편|자기야)", 0.2, "로맨스 스캠"),
    (r"(액정|수리|깨져|친구 폰|다른 폰)", 0.15, "지인 사칭"),
    (r"(지금|즉시|빨리|당장|연장|기한)", 0.1, "긴급성 압박"),
]


def _rule_based(text: str) -> dict:
    score = 0.0
    hints: list[str] = []
    for pattern, weight, hint in _RULES:
        if re.search(pattern, text):
            score += weight
            hints.append(hint)
    score = min(1.0, score)
    is_scam = score >= 0.35
    if is_scam:
        scam_type = " / ".join(dict.fromkeys(hints)) or "사기 의심"
        reason = "금전·앱 설치 요구와 압박 표현이 함께 나타납니다."
        action = "송금·앱 설치를 중단하고, 기존 저장된 번호로 직접 확인한 뒤 112에 신고하세요."
    else:
        scam_type = "정상 통화"
        reason = "금전·개인정보·앱 설치 요구가 없는 일반적인 대화입니다."
        action = "안전한 통화입니다."
    return {
        "is_scam": is_scam,
        "risk_score": int(round(score * 100)),
        "scam_type": scam_type,
        "reason": reason,
        "action": action,
        "mode": "demo-rules",
    }


def _try_ollama(text: str) -> dict | None:
    try:
        payload = {
            "model": "qwen3:0.6b",
            "stream": False,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": text},
            ],
            "options": {"temperature": 0.1, "num_predict": 300},
        }
        req = urllib.request.Request(
            "http://127.0.0.1:11434/api/chat",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            content = json.loads(resp.read().decode()).get("message", {}).get("content", "")
        m = re.search(r"\{.*\}", content, re.S)
        if not m:
            return None
        data = json.loads(m.group(0))
        data["mode"] = "ollama-qwen3"
        return data
    except Exception:
        return None


def analyze_text(text: str) -> dict:
    """통화 텍스트를 분석해 사기 판별 JSON을 반환한다."""
    text = (text or "").strip()[:4000]
    if not text:
        return {"is_scam": False, "risk_score": 0, "scam_type": "빈 입력", "reason": "", "action": "", "mode": "demo-rules"}
    return _try_ollama(text) or _rule_based(text)
