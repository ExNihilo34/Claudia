"""A QR code, drawn without any extra library: byte mode, error correction M, versions 1 to 10 (up to 213 bytes).

Only what connecting a phone needs. Checked against an independent reader in tests/unit/test_v4460_phone.py when one is installed,
and against fixed codes that such a reader has read when it is not.
"""

from __future__ import annotations

# version: (error correction bytes per block, [(blocks, data bytes in each), ...]) for level M
_M = {1: (10, [(1, 16)]), 2: (16, [(1, 28)]), 3: (26, [(1, 44)]), 4: (18, [(2, 32)]), 5: (24, [(2, 43)]),
      6: (16, [(4, 27)]), 7: (18, [(4, 31)]), 8: (22, [(2, 38), (2, 39)]), 9: (22, [(3, 36), (2, 37)]), 10: (26, [(4, 43), (1, 44)])}
_MIDDLES = {1: [], 2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30], 6: [6, 34], 7: [6, 22, 38], 8: [6, 24, 42], 9: [6, 26, 46], 10: [6, 28, 50]}
_MASKS = (lambda r, c: (r + c) % 2, lambda r, c: r % 2, lambda r, c: c % 3, lambda r, c: (r + c) % 3, lambda r, c: (r // 2 + c // 3) % 2,
          lambda r, c: r * c % 2 + r * c % 3, lambda r, c: (r * c % 2 + r * c % 3) % 2, lambda r, c: ((r + c) % 2 + r * c % 3) % 2)

_EXP, _LOG = [0] * 512, [0] * 256
_x = 1
for _i in range(255):
    _EXP[_i], _LOG[_x] = _x, _i
    _x = (_x << 1) ^ (0x11D if _x & 0x80 else 0)
for _i in range(255, 512):
    _EXP[_i] = _EXP[_i - 255]


def _times(a: int, b: int) -> int:
    return _EXP[_LOG[a] + _LOG[b]] if a and b else 0


def _correction(data: list[int], n: int) -> list[int]:
    gen = [1]
    for i in range(n):
        nxt = gen + [0]
        for j, g in enumerate(gen):
            nxt[j + 1] ^= _times(g, _EXP[i])
        gen = nxt
    rest = data + [0] * n
    for i in range(len(data)):
        lead = rest[i]
        if lead:
            for j, g in enumerate(gen):
                rest[i + j] ^= _times(g, lead)
    return rest[len(data):]


def _codewords(raw: bytes) -> tuple[int, list[int]]:
    for version, (ec, groups) in _M.items():
        room = sum(n * size for n, size in groups)
        head = 4 + (8 if version < 10 else 16)
        if head + 8 * len(raw) <= 8 * room:
            break
    else:
        raise ValueError("too long for a QR code")
    bits = "0100" + format(len(raw), f"0{head - 4}b") + "".join(format(b, "08b") for b in raw)
    bits += "0" * min(4, 8 * room - len(bits))
    bits += "0" * (-len(bits) % 8)
    data = [int(bits[i:i + 8], 2) for i in range(0, len(bits), 8)]
    data += [(0xEC, 0x11)[i % 2] for i in range(room - len(data))]
    blocks, at = [], 0
    for n, size in groups:
        for _ in range(n):
            blocks.append(data[at:at + size])
            at += size
    checks = [_correction(b, ec) for b in blocks]
    out = [b[i] for i in range(max(map(len, blocks))) for b in blocks if i < len(b)]
    return version, out + [c[i] for i in range(ec) for c in checks]


def _remainder(value: int, poly: int, bits: int) -> int:
    v = value << bits
    for i in range(v.bit_length() - 1, bits - 1, -1):
        if v >> i & 1:
            v ^= poly << (i - bits)
    return v


def _penalty(m: list[list[int]]) -> int:
    n, score = len(m), 0
    for lines in (m, list(zip(*m))):
        for line in lines:
            text = "".join(map(str, line))
            run = 1
            for a, b in zip(text, text[1:] + "x"):
                if a == b:
                    run += 1
                else:
                    score += run - 2 if run >= 5 else 0
                    run = 1
            for i in range(n - 10):
                score += 40 if text[i:i + 11] in ("10111010000", "00001011101") else 0
    score += 3 * sum(m[r][c] == m[r][c + 1] == m[r + 1][c] == m[r + 1][c + 1] for r in range(n - 1) for c in range(n - 1))
    dark = sum(map(sum, m)) * 100 / (n * n)
    return score + 10 * int(abs(dark - 50) // 5)


def matrix(text: str) -> list[list[bool]]:
    """The squares, row by row, True for dark. Leave four light squares free on every side when drawing it."""
    version, words = _codewords(text.encode("utf-8"))
    n = 17 + 4 * version
    fixed: list[list[int | None]] = [[None] * n for _ in range(n)]

    def finder(r0: int, c0: int) -> None:
        for r in range(-1, 8):
            for c in range(-1, 8):
                if 0 <= r0 + r < n and 0 <= c0 + c < n:
                    ring = max(abs(r - 3), abs(c - 3))
                    fixed[r0 + r][c0 + c] = int(ring in (0, 1, 3))
    for r0, c0 in ((0, 0), (0, n - 7), (n - 7, 0)):
        finder(r0, c0)
    for i in range(8, n - 8):
        fixed[6][i] = fixed[i][6] = 1 - i % 2
    middles = _MIDDLES[version]
    for r0 in middles:
        for c0 in middles:
            if (r0, c0) in ((6, 6), (6, middles[-1]), (middles[-1], 6)):
                continue
            for r in range(-2, 3):
                for c in range(-2, 3):
                    fixed[r0 + r][c0 + c] = int(max(abs(r), abs(c)) != 1)
    if version >= 7:
        info = version << 12 | _remainder(version, 0x1F25, 12)
        for i in range(18):
            fixed[i // 3][n - 11 + i % 3] = fixed[n - 11 + i % 3][i // 3] = info >> i & 1
    spots = [(8, i) for i in (0, 1, 2, 3, 4, 5, 7, 8)] + [(i, 8) for i in (7, 5, 4, 3, 2, 1, 0)]           # most significant bit first
    others = [(n - 1 - i, 8) for i in range(7)] + [(8, n - 8 + i) for i in range(8)]
    for r, c in spots + others:
        fixed[r][c] = 0
    fixed[n - 8][8] = 1

    free, up = [], True
    for right in [c for c in range(n - 1, 0, -2) if c > 6] + [5, 3, 1]:
        for r in range(n - 1, -1, -1) if up else range(n):
            free += [(r, c) for c in (right, right - 1) if fixed[r][c] is None]
        up = not up
    bits = "".join(format(w, "08b") for w in words)
    best: tuple[int, list[list[int]]] | None = None
    for k, mask in enumerate(_MASKS):
        m = [[v or 0 for v in row] for row in fixed]
        for i, (r, c) in enumerate(free):
            m[r][c] = (int(bits[i]) if i < len(bits) else 0) ^ (mask(r, c) == 0)
        form = (k << 10 | _remainder(k, 0x537, 10)) ^ 0x5412                    # level M is 00
        for i in range(15):
            bit = form >> (14 - i) & 1
            for r, c in (spots[i], others[i]):
                m[r][c] = bit
        score = _penalty(m)
        if best is None or score < best[0]:
            best = (score, m)
    return [[bool(v) for v in row] for row in best[1]]
