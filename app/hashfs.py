"""Lecture des archives SCS HashFS v1/v2 (.scs d'ETS2/ATS), en lecture seule.

Structure et CityHash64 (version 1.0, celle des archives SCS) repris de ts-map
(https://github.com/dariowouters/ts-map, licence MIT, (c) dariowouters).
Seuls les fichiers non compressés ou en zlib sont lus : les textures en
GDeflate ne servent pas au GPS.

Mods : mêmes archives, zip (le jeu ne regarde pas l'extension) ou dossiers ; voir ouvrir().
"""
import functools
import os
import struct
import zipfile
import zlib

MAX_FICHIER = 512 << 20  # un fichier de mod annoncé plus gros est refusé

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


@functools.lru_cache(maxsize=1 << 16)  # un même chemin est cherché dans chaque archive
def path_hash(path):
    return cityhash64(path.strip('/').encode('utf-8'))


class Archive:
    """Une archive .scs : entries = {hash: (offset, taille compressée, taille, compression, dossier)}."""

    def __init__(self, path):
        self.path = path
        self.f = open(path, 'rb')
        h = self.f.read(0x30)
        if len(h) < 0x30:
            raise ValueError(f'{path} : fichier trop court')
        magic, ver, salt, meth, count = struct.unpack_from('<IHHII', h, 0)
        if magic != 0x23534353 or meth != 1498696003:
            raise ValueError(f'{path} : pas une archive HashFS')
        self.salt = str(salt) if salt else ''   # sel de quelques mods : son texte précède le chemin haché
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

    def _hash(self, path):
        return path_hash(self.salt + path.strip('/'))

    def has(self, path):
        return self._hash(path) in self.entries

    def has_file(self, path):
        e = self.entries.get(self._hash(path))
        return e is not None and not e[4]

    def read(self, path):
        return self.read_hash(self._hash(path))

    def fermer(self):
        self.f.close()

    def listdir(self, path):
        """(dossiers, fichiers) d'un dossier de l'archive."""
        hs = self._hash(path)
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


class ZipArchive:
    """Mod au format zip. Comme le jeu, on ignore le bit de chiffrement et les CRC, faux dans certains mods : noms, tailles et méthode
    viennent du répertoire central, le début des données de l'en-tête local."""

    def __init__(self, path):
        self.f = open(path, 'rb')
        try:
            with zipfile.ZipFile(self.f) as z:
                infos = z.infolist()
        except (zipfile.BadZipFile, NotImplementedError, UnicodeDecodeError, struct.error) as e:
            self.f.close()
            raise ValueError(f'zip illisible : {e}') from e
        self.files, self.dirs = {}, {'': (set(), set())}
        for i in infos:
            p = i.filename.replace('\\', '/').strip('/')
            if not p:
                continue
            parts = p.split('/')
            for n in range(len(parts) - (0 if i.is_dir() else 1)):
                d = '/'.join(parts[:n])
                self.dirs.setdefault(d, (set(), set()))[0].add(parts[n])
                self.dirs.setdefault('/'.join(parts[:n + 1]), (set(), set()))
            if not i.is_dir():
                self.files[p] = i
                self.dirs['/'.join(parts[:-1])][1].add(parts[-1])

    def has_file(self, path):
        return path.strip('/') in self.files

    def read(self, path):
        i = self.files[path.strip('/')]
        if i.file_size > MAX_FICHIER:
            raise ValueError('fichier trop gros')
        self.f.seek(i.header_offset)
        h = self.f.read(30)
        if h[:4] != b'PK\x03\x04':
            raise ValueError('en-tête zip absent')
        n, x = struct.unpack_from('<HH', h, 26)
        self.f.seek(i.header_offset + 30 + n + x)
        raw = self.f.read(i.compress_size)
        if i.compress_type == 0:
            return raw
        if i.compress_type != 8:
            raise ValueError(f'compression zip {i.compress_type} non gérée')
        try:
            return zlib.decompressobj(-15).decompress(raw, i.file_size or 1)
        except zlib.error as e:
            raise ValueError(str(e)) from e

    def listdir(self, path):
        d, f = self.dirs.get(path.strip('/'), ((), ()))
        return sorted(d), sorted(f)

    def fermer(self):
        self.f.close()


class DirArchive:
    """Mod non compressé : un dossier (mods du Steam Workshop)."""

    def __init__(self, path):
        self.path = path

    def _p(self, path):
        return os.path.join(self.path, *[x for x in path.split('/') if x not in ('', '.', '..')])

    def has_file(self, path):
        return os.path.isfile(self._p(path))

    def read(self, path):
        with open(self._p(path), 'rb') as f:
            return f.read()

    def listdir(self, path):
        try:
            with os.scandir(self._p(path)) as it:
                e = [(x.name, x.is_dir()) for x in it]
        except OSError:
            return [], []
        return sorted(n for n, d in e if d), sorted(n for n, d in e if not d)

    def fermer(self):
        pass


class SousDossier:
    """Mod à plusieurs dossiers (base/, dlc_xxx/) : le jeu en monte un par DLC possédé, vu comme une archive entière."""

    def __init__(self, archive, dossier):
        self.a, self.d = archive, dossier.strip('/') + '/'

    def has_file(self, path):
        return self.a.has_file(self.d + path.strip('/'))

    def read(self, path):
        return self.a.read(self.d + path.strip('/'))

    def listdir(self, path):
        return self.a.listdir((self.d + path.strip('/')).rstrip('/'))

    def fermer(self):
        self.a.fermer()


def ouvrir(path):
    """archive d'un mod d'après son contenu : HashFS, zip ou dossier ; « mod.scs/base » désigne un dossier dans l'archive."""
    p, reste = os.path.normpath(path), []
    while not os.path.exists(p):
        p, n = os.path.split(p)
        if not n:
            raise FileNotFoundError(path)
        reste.insert(0, n)
    if os.path.isdir(p):
        if reste:
            raise FileNotFoundError(path)
        return DirArchive(p)
    with open(p, 'rb') as f:
        magic = f.read(4)
    try:
        a = Archive(p) if magic == b'SCS#' else ZipArchive(p)
    except (struct.error, zlib.error) as e:
        raise ValueError(f'archive abîmée : {e}') from e
    return SousDossier(a, '/'.join(reste)) if reste else a


class FileSystem:
    """Plusieurs archives ; la dernière ouverte l'emporte (ordre de chargement du jeu)."""

    def __init__(self, paths, mods=()):
        self.archives = [Archive(p) for p in paths] + [ouvrir(p) for p in mods]
        self.jeu = len(paths)

    def read(self, path):
        for i in range(len(self.archives) - 1, -1, -1):
            a = self.archives[i]
            if a.has_file(path):
                try:
                    return a.read(path)
                except (ValueError, OSError, struct.error, zlib.error) as e:
                    if i < self.jeu:
                        raise
                    print(f'  fichier de mod illisible, ignoré : {path} ({e})')  # un mod abîmé ne prive pas de toute la carte
        raise FileNotFoundError(path)

    def listdir(self, path):
        dirs, files = set(), set()
        for a in self.archives:
            d, f = a.listdir(path)
            dirs.update(d)
            files.update(f)
        return sorted(dirs), sorted(files)
