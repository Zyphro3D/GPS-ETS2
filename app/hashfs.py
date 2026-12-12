"""Lecture des archives SCS HashFS v1/v2 (.scs d'ETS2/ATS), en lecture seule.

Structure et CityHash64 (version 1.0, celle des archives SCS) repris de ts-map
(https://github.com/dariowouters/ts-map, licence MIT, (c) dariowouters).
Seuls les fichiers non compressés ou en zlib sont lus : les textures en
GDeflate ne servent pas au GPS.
"""
import struct
import zlib

M = 0xFFFFFFFFFFFFFFFF
K0, K1, K2, K3 = 0xc3a5c85c97cb3127, 0xb492b66fbe98f273, 0x9ae16a3b2f90404f, 0xc949d7c7509e6557


def _f64(s, p): return struct.unpack_from('<Q', s, p)[0]
def _f32(s, p): return struct.unpack_from('<I', s, p)[0]
def _rot(v, n): return v if n == 0 else ((v >> n) | (v << (64 - n))) & M
def _smix(v): return v ^ (v >> 47)


def _h16(u, v):
    k = 0x9ddfea08eb382d69
    a = ((u ^ v) * k) & M
    a ^= a >> 47
    b = ((v ^ a) * k) & M
    b ^= b >> 47
    return (b * k) & M


def _weak(s, p, a, b):
    w, x, y, z = _f64(s, p), _f64(s, p + 8), _f64(s, p + 16), _f64(s, p + 24)
    a = (a + w) & M
    b = _rot((b + a + z) & M, 21)
    c = a
    a = (a + x + y) & M
    b = (b + _rot(a, 44)) & M
    return (a + z) & M, (b + c) & M


def cityhash64(s):
    n = len(s)
    if n <= 16:
        if n > 8:
            a, b = _f64(s, 0), _f64(s, n - 8)
            return _h16(a, _rot((b + n) & M, n)) ^ b
        if n >= 4:
            return _h16((n + (_f32(s, 0) << 3)) & M, _f32(s, n - 4))
        if n > 0:
            y = s[0] + (s[n >> 1] << 8)
            z = n + (s[n - 1] << 2)
            return (_smix(((y * K2) ^ (z * K3)) & M) * K2) & M
        return K2
    if n <= 32:
        a = (_f64(s, 0) * K1) & M
        b = _f64(s, 8)
        c = (_f64(s, n - 8) * K2) & M
        d = (_f64(s, n - 16) * K0) & M
        return _h16((_rot((a - b) & M, 43) + _rot(c, 30) + d) & M,
                    (a + _rot(b ^ K3, 20) - c + n) & M)
    if n <= 64:
        z = _f64(s, 24)
        a = (_f64(s, 0) + (n + _f64(s, n - 16)) * K0) & M
        b = _rot((a + z) & M, 52)
        c = _rot(a, 37)
        a = (a + _f64(s, 8)) & M
        c = (c + _rot(a, 7)) & M
        a = (a + _f64(s, 16)) & M
        vf = (a + z) & M
        vs = (b + _rot(a, 31) + c) & M
        a = (_f64(s, 16) + _f64(s, n - 32)) & M
        z = _f64(s, n - 8)
        b = _rot((a + z) & M, 52)
        c = _rot(a, 37)
        a = (a + _f64(s, n - 24)) & M
        c = (c + _rot(a, 7)) & M
        a = (a + _f64(s, n - 16)) & M
        wf = (a + z) & M
        ws = (b + _rot(a, 31) + c) & M
        r = _smix(((vf + ws) * K2 + (wf + vs) * K0) & M)
        return (_smix((r * K0 + vs) & M) * K2) & M
    x = _f64(s, n - 40)
    y = (_f64(s, n - 16) + _f64(s, n - 56)) & M
    z = _h16((_f64(s, n - 48) + n) & M, _f64(s, n - 24))
    v = _weak(s, n - 64, n, z)
    w = _weak(s, n - 32, (y + K1) & M, x)
    x = (x * K1 + _f64(s, 0)) & M
    pos, left = 0, (n - 1) & ~63
    while True:
        x = (_rot((x + y + v[0] + _f64(s, pos + 8)) & M, 37) * K1) & M
        y = (_rot((y + v[1] + _f64(s, pos + 48)) & M, 42) * K1) & M
        x ^= w[1]
        y = (y + v[0] + _f64(s, pos + 40)) & M
        z = (_rot((z + w[0]) & M, 33) * K1) & M
        v = _weak(s, pos, (v[1] * K1) & M, (x + w[0]) & M)
        w = _weak(s, pos + 32, (z + w[1]) & M, (y + _f64(s, pos + 16)) & M)
        z, x = x, z
        pos += 64
        left -= 64
        if left == 0:
            break
    return _h16((_h16(v[0], w[0]) + _smix(y) * K1 + z) & M, (_h16(v[1], w[1]) + x) & M)


def path_hash(path):
    return cityhash64(path.strip('/').encode('utf-8'))


class Archive:
    """Une archive .scs : entries = {hash: (offset, taille compressée, taille, compression, dossier)}."""

    def __init__(self, path):
        self.path = path
        self.f = open(path, 'rb')
        h = self.f.read(0x30)
        magic, ver, _salt, meth, count = struct.unpack_from('<IHHII', h, 0)
        if magic != 0x23534353 or meth != 1498696003:
            raise ValueError(f'{path} : pas une archive HashFS')
        self.entries = {}
        if ver == 1:
            start = _f32(h, 0x10)
            self.f.seek(start)
            raw = self.f.read(count * 0x20)
            for i in range(count):
                hs, off, fl, _crc, size, csize = struct.unpack_from('<QQIIII', raw, i * 0x20)
                self.entries[hs] = (off, csize, size, 1 if fl & 2 else 0, bool(fl & 1))
        elif ver == 2:
            etsize, mcount, mtsize = struct.unpack_from('<III', h, 0x10)
            etoff, mtoff = struct.unpack_from('<qq', h, 0x1C)
            self.f.seek(etoff)
            ents = zlib.decompress(self.f.read(etsize))
            self.f.seek(mtoff)
            meta = zlib.decompress(self.f.read(mtsize))
            for i in range(count):
                hs, mstart, mcnt, fl = struct.unpack_from('<QIHH', ents, i * 0x10)
                plain = None
                for j in range(mcnt):
                    m0 = _f32(meta, (mstart + j) * 4)
                    if (m0 >> 24) in (0x80, 0x81, 0x82, 0x83, 0x84):
                        r = (m0 & 0xFFFFFF) * 4
                        d0, d1, _d2, d3 = struct.unpack_from('<IIII', meta, r)
                        plain = (d3 * 16, d0 & 0xFFFFFFF, d1 & 0xFFFFFFF, d0 >> 28)
                        break
                if plain:
                    self.entries[hs] = plain + (bool(fl & 1),)
        else:
            raise ValueError(f'{path} : HashFS v{ver} non géré')
        self.version = ver

    def read_hash(self, hs):
        off, csize, size, comp, _d = self.entries[hs]
        self.f.seek(off)
        raw = self.f.read(csize)
        if comp == 0 or csize == size:
            return raw
        if comp == 1:
            return zlib.decompress(raw)
        raise ValueError(f'compression {comp} non gérée')

    def has(self, path):
        return path_hash(path) in self.entries

    def read(self, path):
        return self.read_hash(path_hash(path))

    def listdir(self, path):
        """(dossiers, fichiers) d'un dossier de l'archive."""
        hs = path_hash(path)
        if hs not in self.entries:
            return [], []
        data = self.read_hash(hs)
        dirs, files = [], []
        if self.version == 2:
            n = _f32(data, 0)
            p = 4 + n
            for j in range(n):
                ln = data[4 + j]
                name = data[p:p + ln].decode('utf-8', 'replace')
                p += ln
                (dirs.append(name[1:]) if name.startswith('/') else files.append(name))
        else:
            for line in data.decode('utf-8', 'replace').split('\n'):
                if line:
                    (dirs.append(line[1:]) if line.startswith('*') else files.append(line))
        return dirs, files


class FileSystem:
    """Plusieurs archives ; la dernière ouverte l'emporte (ordre de chargement du jeu)."""

    def __init__(self, paths):
        self.archives = [Archive(p) for p in paths]

    def read(self, path):
        hs = path_hash(path)
        for a in reversed(self.archives):
            if hs in a.entries and not a.entries[hs][4]:
                return a.read_hash(hs)
        raise FileNotFoundError(path)

    def listdir(self, path):
        dirs, files = set(), set()
        for a in self.archives:
            d, f = a.listdir(path)
            dirs.update(d)
            files.update(f)
        return sorted(dirs), sorted(files)
