"""Code QR (norme ISO 18004) en Python pur : mode octets, correction d'erreur M, versions 1 à 6 (largement assez pour une adresse locale). Sert à ouvrir le tableau de bord d'un scan depuis la tablette.
Algorithme classique (corps de Galois 0x11D, masques 0 à 7) ; sortie : matrice de booléens ou image SVG."""

ECC_PER_BLOCK = [None, 10, 16, 26, 18, 24, 16]  # niveau M
NUM_BLOCKS = [None, 1, 1, 1, 2, 2, 4]
MAX_VERSION = 6


def _raw_modules(ver):
    r = (16 * ver + 128) * ver + 64
    if ver >= 2:
        n = ver // 7 + 2
        r -= (25 * n - 10) * n - 55
    return r


def _data_codewords(ver):
    return _raw_modules(ver) // 8 - ECC_PER_BLOCK[ver] * NUM_BLOCKS[ver]


def _gf_mul(x, y):
    z = 0
    for i in range(7, -1, -1):
        z = (z << 1) ^ ((z >> 7) * 0x11D)
        z ^= ((y >> i) & 1) * x
    return z


def _rs_divisor(degree):
    res = [0] * (degree - 1) + [1]
    root = 1
    for _ in range(degree):
        for j in range(degree):
            res[j] = _gf_mul(res[j], root)
            if j + 1 < degree:
                res[j] ^= res[j + 1]
        root = _gf_mul(root, 2)
    return res


def _rs_remainder(data, div):
    res = [0] * len(div)
    for b in data:
        f = b ^ res.pop(0)
        res.append(0)
        for i, c in enumerate(div):
            res[i] ^= _gf_mul(c, f)
    return res


def _codewords(text_bytes, ver):
    bits = [0, 1, 0, 0]
    bits += [(len(text_bytes) >> i) & 1 for i in range(7, -1, -1)]
    for b in text_bytes:
        bits += [(b >> i) & 1 for i in range(7, -1, -1)]
    cap = _data_codewords(ver) * 8
    bits += [0] * min(4, cap - len(bits))
    bits += [0] * (-len(bits) % 8)
    data = [int(''.join(map(str, bits[i : i + 8])), 2) for i in range(0, len(bits), 8)]
    pad = 0xEC
    while len(data) < cap // 8:
        data.append(pad)
        pad ^= 0xEC ^ 0x11
    return data


def _interleave(data, ver):
    nb, el = NUM_BLOCKS[ver], ECC_PER_BLOCK[ver]
    raw = _raw_modules(ver) // 8
    short_n = nb - raw % nb
    short_len = raw // nb
    div = _rs_divisor(el)
    blocks, k = [], 0
    for i in range(nb):
        d = data[k : k + short_len - el + (0 if i < short_n else 1)]
        k += len(d)
        ecc = _rs_remainder(d, div)
        if i < short_n:
            d = d + [0]
        blocks.append(d + ecc)
    out = []
    for i in range(len(blocks[0])):
        for j, blk in enumerate(blocks):
            if i != short_len - el or j >= short_n:
                out.append(blk[i])
    return out


class _Grid:
    def __init__(self, ver):
        self.ver = ver
        self.n = ver * 4 + 17
        self.m = [[False] * self.n for _ in range(self.n)]
        self.f = [[False] * self.n for _ in range(self.n)]
        self._patterns()

    def _set(self, x, y, v):
        self.m[y][x] = bool(v)
        self.f[y][x] = True

    def _patterns(self):
        n = self.n
        for i in range(n):
            self._set(6, i, i % 2 == 0)
            self._set(i, 6, i % 2 == 0)
        for cx, cy in ((3, 3), (n - 4, 3), (3, n - 4)):
            for dy in range(-4, 5):
                for dx in range(-4, 5):
                    x, y = cx + dx, cy + dy
                    if 0 <= x < n and 0 <= y < n:
                        self._set(x, y, max(abs(dx), abs(dy)) not in (2, 4))
        pos = self._align_positions()
        for i, cy in enumerate(pos):
            for j, cx in enumerate(pos):
                if (i == 0 and j == 0) or (i == 0 and j == len(pos) - 1) or (i == len(pos) - 1 and j == 0):
                    continue
                for dy in range(-2, 3):
                    for dx in range(-2, 3):
                        self._set(cx + dx, cy + dy, max(abs(dx), abs(dy)) != 1)
        self.format_bits(0)

    def _align_positions(self):
        v = self.ver
        if v == 1:
            return []
        k = v // 7 + 2
        step = (v * 4 + k * 2 + 1) // (k * 2 - 2) * 2
        return list(reversed([(self.n - 7 - i * step) for i in range(k - 1)] + [6]))

    def format_bits(self, mask):
        n = self.n
        data = (0 << 3) | mask  # niveau M = 00
        rem = data
        for _ in range(10):
            rem = (rem << 1) ^ ((rem >> 9) * 0x537)
        bits = ((data << 10) | rem) ^ 0x5412
        b = lambda i: (bits >> i) & 1
        for i in range(6):
            self._set(8, i, b(i))
        self._set(8, 7, b(6))
        self._set(8, 8, b(7))
        self._set(7, 8, b(8))
        for i in range(9, 15):
            self._set(14 - i, 8, b(i))
        for i in range(8):
            self._set(n - 1 - i, 8, b(i))
        for i in range(8, 15):
            self._set(8, n - 15 + i, b(i))
        self._set(8, n - 8, True)

    def place(self, data):
        n, i = self.n, 0
        for right in range(n - 1, 0, -2):
            if right == 6:
                right = 5
            for vert in range(n):
                for j in range(2):
                    x = right - j
                    up = ((right + 1) & 2) == 0
                    y = n - 1 - vert if up else vert
                    if not self.f[y][x] and i < len(data) * 8:
                        self.m[y][x] = bool((data[i >> 3] >> (7 - (i & 7))) & 1)
                        i += 1

    def mask(self, k):
        f = (
            lambda x, y: (x + y) % 2 == 0,
            lambda x, y: y % 2 == 0,
            lambda x, y: x % 3 == 0,
            lambda x, y: (x + y) % 3 == 0,
            lambda x, y: (x // 3 + y // 2) % 2 == 0,
            lambda x, y: x * y % 2 + x * y % 3 == 0,
            lambda x, y: (x * y % 2 + x * y % 3) % 2 == 0,
            lambda x, y: ((x + y) % 2 + x * y % 3) % 2 == 0,
        )[k]
        for y in range(self.n):
            for x in range(self.n):
                if not self.f[y][x] and f(x, y):
                    self.m[y][x] ^= True

    def penalty(self):
        n, m, s = self.n, self.m, 0
        for rows in (m, [list(c) for c in zip(*m)]):  # règle 1 : suites de 5 modules ou plus
            for row in rows:
                run = 1
                for i in range(1, n):
                    if row[i] == row[i - 1]:
                        run += 1
                        if run == 5:
                            s += 3
                        elif run > 5:
                            s += 1
                    else:
                        run = 1
        for y in range(n - 1):  # règle 2 : blocs 2×2
            for x in range(n - 1):
                if m[y][x] == m[y][x + 1] == m[y + 1][x] == m[y + 1][x + 1]:
                    s += 3
        dark = sum(sum(r) for r in m)
        s += abs(dark * 20 - n * n * 10) // (n * n) * 10  # règle 4 : équilibre noir/blanc
        return s


def encode(text):
    """matrice de modules (True = noir) du code QR de `text` (octets UTF-8)."""
    raw = text.encode('utf-8')
    ver = next((v for v in range(1, MAX_VERSION + 1) if len(raw) <= _data_codewords(v) - 2), None)
    if ver is None:
        raise ValueError('texte trop long pour ce code QR')
    allc = _interleave(_codewords(raw, ver), ver)
    best = None
    for k in range(8):
        g = _Grid(ver)
        g.place(allc)
        g.mask(k)
        g.format_bits(k)
        p = g.penalty()
        if best is None or p < best[0]:
            best = (p, g)
    return best[1].m


def svg(text, size=220):
    """image SVG du code QR (fond blanc, marge de 4 modules exigée par la norme)."""
    m = encode(text)
    n = len(m)
    q = 4
    cells = ''.join(f'M{x + q},{y + q}h1v1h-1z' for y, row in enumerate(m) for x, v in enumerate(row) if v)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {n + 2 * q} {n + 2 * q}" width="{size}" height="{size}" shape-rendering="crispEdges" role="img" aria-label="QR">'
        f'<rect width="100%" height="100%" fill="#fff"/><path d="{cells}" fill="#000"/></svg>'
    )
