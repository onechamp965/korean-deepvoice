# -*- coding: utf-8 -*-
"""순수 Python QR 코드 인코더 (외부 QR 라이브러리 불필요, Pillow만 사용)

- 바이트 모드, 오류 정정 레벨 M, 버전 1~6 (최대 106바이트)
- 핸드폰 접속용 URL(보통 30~45자)은 버전 3~4에 들어갑니다.
- 검증: data_codewords('HELLO', 1) == 손계산 값 (tests/run_tests.py)
"""
from __future__ import annotations

import io

# ---- GF(256), 원시 다항식 x^8 + x^4 + x^3 + x^2 + 1 (0x11D) ----
_EXP = [0] * 512
_LOG = [0] * 256
_x = 1
for _i in range(255):
    _EXP[_i] = _x
    _LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _EXP[_i] = _EXP[_i - 255]


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _EXP[_LOG[a] + _LOG[b]]


def _poly_mul(p, q):
    r = [0] * (len(p) + len(q) - 1)
    for i, a in enumerate(p):
        for j, b in enumerate(q):
            r[i + j] ^= _gf_mul(a, b)
    return r


def rs_ec(data, nsym):
    """Reed-Solomon 오류 정정 코드워드 (생성다항식 g(x)=prod(x - alpha^i))."""
    gen = [1]
    for i in range(nsym):
        gen = _poly_mul(gen, [1, _EXP[i]])
    msg = list(data) + [0] * nsym
    for i in range(len(data)):
        coef = msg[i]
        if coef:
            for j in range(len(gen)):
                msg[i + j] ^= _gf_mul(gen[j], coef)
    return msg[len(data):]


# 버전 -> (전체 코드워드, 블록당 EC 코드워드, 블록 수)  EC 레벨 M, 단일 그룹
_M_TABLE = {
    1: (26, 10, 1),
    2: (44, 16, 1),
    3: (70, 26, 1),
    4: (100, 18, 2),
    5: (134, 24, 2),
    6: (172, 16, 4),
}
_ALIGN = {1: [], 2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30], 6: [6, 34]}
_REMAINDER = {1: 0, 2: 7, 3: 7, 4: 7, 5: 7, 6: 7}


def _data_capacity(version: int) -> int:
    total, ec, blocks = _M_TABLE[version]
    return (total // blocks - ec) * blocks


def _max_payload(version: int) -> int:
    # 모드(4비트) + 문자 수(8비트) 오버헤드를 뺀 바이트 용량
    return _data_capacity(version) - 2


def choose_version(nbytes: int) -> int:
    for v in range(1, 7):
        if nbytes <= _max_payload(v):
            return v
    raise ValueError(f"payload too long for QR v6-M: {nbytes} bytes (max 106)")


def data_codewords(text: str, version: int) -> list[int]:
    """바이트 모드 데이터 코드워드 (패딩 포함)."""
    raw = text.encode("utf-8")
    cap_bits = _data_capacity(version) * 8
    bits: list[int] = []

    def put(value: int, length: int):
        for i in range(length - 1, -1, -1):
            bits.append((value >> i) & 1)

    put(0b0100, 4)  # 바이트 모드
    put(len(raw), 8)  # 문자 수 (버전 1~9)
    for b in raw:
        put(b, 8)
    put(0, min(4, cap_bits - len(bits)))  # 종료자
    while len(bits) % 8:
        bits.append(0)
    pad = [0xEC, 0x11]
    i = 0
    while len(bits) < cap_bits:
        put(pad[i % 2], 8)
        i += 1
    out = []
    for i in range(0, len(bits), 8):
        v = 0
        for b in bits[i:i + 8]:
            v = (v << 1) | b
        out.append(v)
    return out


def _interleave(version: int, data: list[int]) -> list[int]:
    total, ec_per, blocks = _M_TABLE[version]
    per = _data_capacity(version) // blocks
    blocks_data = [data[i * per:(i + 1) * per] for i in range(blocks)]
    blocks_ec = [rs_ec(b, ec_per) for b in blocks_data]
    out: list[int] = []
    for i in range(per):
        for b in blocks_data:
            out.append(b[i])
    for i in range(ec_per):
        for b in blocks_ec:
            out.append(b[i])
    return out  # 나머지 비트는 _build_matrix에서 비트 단위로 추가


# ---- 행렬 구성 ----
def _format_bits(mask: int) -> int:
    data = (0b00 << 3) | mask  # EC 레벨 M = 00
    rem = data
    for _ in range(10):
        rem = (rem << 1) ^ ((rem >> 9) * 0x537)
    return ((data << 10) | rem) ^ 0x5412


def _build_matrix(version: int, codewords: list[int]):
    """(모듈 행렬, 함수 모듈 그리드) 반환. 함수 모듈 = 파인더/타이밍/정렬/포맷/다크."""
    size = version * 4 + 17
    modules: list[list[bool | None]] = [[None] * size for _ in range(size)]
    fn = [[False] * size for _ in range(size)]

    def set_fn(x, y, dark):
        modules[y][x] = dark
        fn[y][x] = True

    def draw_finder(cx, cy):
        for dy in range(-4, 5):
            for dx in range(-4, 5):
                xx, yy = cx + dx, cy + dy
                if 0 <= xx < size and 0 <= yy < size:
                    r = max(abs(dx), abs(dy))
                    set_fn(xx, yy, r != 2 and r != 4)

    draw_finder(3, 3)
    draw_finder(size - 4, 3)
    draw_finder(3, size - 4)
    # 타이밍 패턴
    for i in range(size):
        if modules[6][i] is None:
            set_fn(i, 6, i % 2 == 0)
        if modules[i][6] is None:
            set_fn(6, i, i % 2 == 0)
    # 정렬 패턴 (파인더 9x9 영역과 겹치면 생략)
    def _hits_finder(x, y):
        for fx, fy in ((3, 3), (size - 4, 3), (3, size - 4)):
            if abs(x - fx) < 7 and abs(y - fy) < 7:
                return True
        return False

    for ay in _ALIGN[version]:
        for ax in _ALIGN[version]:
            if _hits_finder(ax, ay):
                continue
            for dy in range(-2, 3):
                for dx in range(-2, 3):
                    set_fn(ax + dx, ay + dy, max(abs(dx), abs(dy)) != 1)
    # 다크 모듈 + 포맷 정보 자리 예약
    set_fn(8, 4 * version + 9, True)
    for i in range(9):  # (x=i, y=8) / (x=8, y=i)
        if modules[8][i] is None:
            set_fn(i, 8, False)
        if modules[i][8] is None:
            set_fn(8, i, False)
    for i in range(8):  # (x=8, y=size-1-i) / (x=size-1-i, y=8)
        if modules[size - 1 - i][8] is None:
            set_fn(8, size - 1 - i, False)
        if modules[8][size - 1 - i] is None:
            set_fn(size - 1 - i, 8, False)
    # 데이터 배치 (지그재그, 함수 모듈 제외) + 나머지 비트
    bits: list[int] = []
    for cw in codewords:
        for i in range(7, -1, -1):
            bits.append((cw >> i) & 1)
    bits.extend([0] * _REMAINDER[version])
    idx = 0
    right = size - 1
    while right >= 1:
        if right == 6:
            right = 5
        for vert in range(size):
            for j in range(2):
                x = right - j
                upward = ((right + 1) & 2) == 0
                y = size - 1 - vert if upward else vert
                if not fn[y][x] and idx < len(bits):
                    modules[y][x] = bool(bits[idx])
                    idx += 1
        right -= 2
    assert idx == len(bits), f"data placement mismatch: {idx} != {len(bits)}"
    assert all(c is not None for row in modules for c in row), "unfilled module cells"
    return modules, fn


def _mask_bit(mask, x, y):
    if mask == 0:
        return (x + y) % 2 == 0
    if mask == 1:
        return y % 2 == 0
    if mask == 2:
        return x % 3 == 0
    if mask == 3:
        return (x + y) % 3 == 0
    if mask == 4:
        return (y // 2 + x // 3) % 2 == 0
    if mask == 5:
        return (x * y) % 2 + (x * y) % 3 == 0
    if mask == 6:
        return ((x * y) % 2 + (x * y) % 3) % 2 == 0
    return ((x + y) % 2 + (x * y) % 3) % 2 == 0


def _draw_format(modules, mask):
    size = len(modules)
    bits = _format_bits(mask)

    def bit(i):
        return bool((bits >> i) & 1)

    for i in range(6):
        modules[i][8] = bit(i)
    modules[7][8] = bit(6)
    modules[8][8] = bit(7)
    modules[8][7] = bit(8)
    for i in range(9, 15):
        modules[8][14 - i] = bit(i)
    for i in range(8):
        modules[8][size - 1 - i] = bit(i)
    for i in range(8, 15):
        modules[size - 15 + i][8] = bit(i)
    modules[size - 8][8] = True  # 다크 모듈


def _penalty(modules) -> int:
    size = len(modules)
    score = 0
    # 규칙 1: 같은 색 5연속 이상
    for line in list(modules) + [list(r) for r in zip(*modules)]:
        run, color = 1, line[0]
        for v in line[1:]:
            if v == color:
                run += 1
            else:
                if run >= 5:
                    score += 3 + (run - 5)
                run, color = 1, v
        if run >= 5:
            score += 3 + (run - 5)
    # 규칙 2: 2x2 동색 블록
    for y in range(size - 1):
        for x in range(size - 1):
            if modules[y][x] == modules[y][x + 1] == modules[y + 1][x] == modules[y + 1][x + 1]:
                score += 3
    # 규칙 3: 파인더 유사 패턴 1011101 + 양쪽 4모듈 여백
    def _get(line, i):
        return line[i] if 0 <= i < len(line) else False

    for line in list(modules) + [list(r) for r in zip(*modules)]:
        for i in range(len(line) - 6):
            if line[i:i + 7] == [True, False, True, True, True, False, True]:
                before = all(not _get(line, i - k) for k in range(1, 5))
                after = all(not _get(line, i + 6 + k) for k in range(1, 5))
                if before or after:
                    score += 40
    # 규칙 4: 검정 비율
    dark = sum(sum(row) for row in modules)
    score += 10 * (abs(dark * 20 - size * size * 10) // (size * size))
    return score


def encode(text: str) -> list[list[bool]]:
    """텍스트 -> QR 모듈 행렬 (True=검정)."""
    version = choose_version(len(text.encode("utf-8")))
    data = data_codewords(text, version)
    codewords = _interleave(version, data)
    base, fn = _build_matrix(version, codewords)
    best, best_score = None, None
    for mask in range(8):
        masked = [row[:] for row in base]
        for y in range(len(base)):
            for x in range(len(base)):
                if not fn[y][x] and _mask_bit(mask, x, y):
                    masked[y][x] = not masked[y][x]
        _draw_format(masked, mask)
        score = _penalty(masked)
        if best_score is None or score < best_score:
            best, best_score = masked, score
    return best  # type: ignore[return-value]


def make_qr_png(text: str, scale: int = 10, border: int = 4) -> bytes:
    """QR 코드 PNG 바이트 (Pillow 필요)."""
    from PIL import Image

    modules = encode(text)
    n = len(modules)
    img = Image.new("L", ((n + 2 * border) * scale, (n + 2 * border) * scale), 255)
    px = img.load()
    for y in range(n):
        for x in range(n):
            if modules[y][x]:
                for dy in range(scale):
                    for dx in range(scale):
                        px[(border + x) * scale + dx, (border + y) * scale + dy] = 0
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()
