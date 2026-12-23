"""7.1 / 7.1.4 spatial sound as Dolby Atmos (Dolby Digital Plus + JOC) for a TV or soundbar fed over Cast.

A TV only takes a 5.1 Dolby Digital Plus stream from an app; the extra channels of a 7.1 (or 7.1.4) track cannot travel as a second stream part (tried: the TV and the
Sonos Arc Ultra ignore it). What they DO accept is Dolby Atmos in a Dolby Digital Plus stream: an ordinary 5.1 core plus "joint object coding" (JOC) side information, which
tells the decoder how to rebuild a set of speaker-position objects from the 5 core channels. This module writes that side information itself (ETSI TS 103 420, clause 6;
the container is ETSI TS 102 366 annex H):

  1. the 7.1 / 7.1.4 channels are mixed down to a 5.1 core (heights folded into the floor channels, the side and back pairs sharing the two rear channels),
  2. for every frame (32 ms) and 12 frequency bands a least-squares matrix is worked out that rebuilds each original channel (as an object at its speaker position) from the core,
  3. the matrices are coded (differential, Huffman) into the JOC payload, packed with a fixed object-position (OAMD) payload into an EMDF container that rides in the
     AUXDATA field of every core frame, and the stream is flagged as Atmos in the frame header (addbsi) and in the MP4 (dec3 box, written by ffmpeg).

The result is an approximation (the 5 core channels cannot hold 7-12 separate ones), but on a Google TV + Sonos Arc Ultra system it sounded clearly more spatial than the plain 5.1.
Any failure raises AtmosError and the caller falls back to the ordinary 5.1 sound.
"""
import os
import subprocess
import threading

try:
    import numpy as np
except Exception:                                   # the program must start without numpy; the Atmos sound is then simply not made
    np = None

import atmos_tables

N = 1536                                            # samples per E-AC-3 frame (6 blocks of 256)
CANON = ['FL', 'FR', 'FC', 'LFE', 'BL', 'BR', 'SL', 'SR', 'TFL', 'TFR', 'TBL', 'TBR']
OBJECT_OF = {'FL': 0, 'FR': 1, 'FC': 2, 'BL': 3, 'BR': 4, 'SL': 5, 'SR': 6, 'TFL': 7, 'TFR': 8, 'TBL': 9, 'TBR': 10}   # JOC object index per channel (the positions of the OAMD below)
NOBJ = 15
CORE_KBPS = 448                                      # room is left in the 640 kbps frame for the side information
FRAME_BYTES = 2560
# object positions (OAMD payload): 15 static dynamic objects, the first 7 on the floor (front left/right/centre, rear left/right, side left/right), 7..12 on the ceiling
OAMD = bytes.fromhex('1f844ba420f51380040207f808040ef810081c0fa0103fdf4020701f8040ff3f0081c003e103fc07c20703ef840ff7df081c07fe103fcffc20700a8040ff15008000')
# JOC table 54, 12-band column: parameter band of each of the 23 QMF subband groups, and the QMF subbands of each group
_GROUP_BAND12 = [0, 1, 2, 3, 4, 4, 5, 5, 6, 6, 6, 7, 7, 8, 8, 9, 9, 10, 10, 10, 11, 11, 11]
_GROUP_SB = [(i, i) for i in range(12)] + [(12, 13), (14, 15), (16, 17), (18, 19), (20, 22), (23, 25), (26, 29), (30, 34), (35, 40), (41, 47), (48, 63)]
_NBANDS = [1, 3, 5, 7, 9, 12, 15, 23]
FOLD = {                                            # the same fold-down as spatial.SURROUND_FOLD (output floor channel -> {input channel: gain})
    'FL': {'FL': 1.0, 'FLC': .707, 'TFL': .707, 'WL': .5}, 'FR': {'FR': 1.0, 'FRC': .707, 'TFR': .707, 'WR': .5},
    'FC': {'FC': 1.0, 'TFC': .707, 'TC': .5}, 'LFE': {'LFE': 1.0},
    'SL': {'SL': 1.0, 'TSL': .707}, 'SR': {'SR': 1.0, 'TSR': .707},
    'BL': {'BL': 1.0, 'TBL': .707, 'BC': .707}, 'BR': {'BR': 1.0, 'TBR': .707, 'BC': .707},
}


class AtmosError(Exception):
    pass


def eligible(names):
    """True for a source that has side AND back pairs (a real 7.1 or 7.1.4); anything else keeps the ordinary 5.1."""
    has = set(names or [])
    return np is not None and {'FL', 'FR', 'FC', 'SL', 'SR', 'BL', 'BR'} <= has


# -- bit writing ---------------------------------------------------------------------------------------------------------------------

def _books():
    books = {}
    for key, tree in atmos_tables.TREES.items():
        book = {}

        def walk(node, code, n):
            for b in (0, 1):
                nxt = tree[node][b]
                c = (code << 1) | b
                if nxt > 0:
                    walk(nxt, c, n + 1)
                else:
                    book[-nxt - 1] = (c, n + 1)
        walk(0, 0, 0)
        books[key] = book
    return books


_BOOKS = None


def _joc_payload(q, present, seq):
    """JOC payload (clause 6.2): joc_header + joc_info + joc_data. q[obj] is an int array (5 core channels x 12 bands) of quantised matrix values 0..191."""
    global _BOOKS
    if _BOOKS is None:
        _BOOKS = _books()
    book = _BOOKS['joc_huff_code_fine_generic']
    out = []

    def u(k, v):
        out.append(format(v, '0%db' % k))
    u(3, 0); u(6, NOBJ - 1); u(3, 0)                # dmx config 0 (5.X), 15 objects, no extension
    u(3, 4); u(5, 0); u(10, seq)                    # clip gain x/y, frame sequence counter
    for o in range(NOBJ):
        if o in present:
            u(1, 1); u(3, 5); u(1, 0); u(1, 1); u(1, 0); u(1, 0)     # present, 12 bands, not sparse, fine quantisation, smooth slope, 1 data point
        else:
            u(1, 0)
    for o in range(NOBJ):
        if o not in present:
            continue
        for ch in range(5):
            row = q[o][ch]
            prev = 96
            for b in range(12):
                v = int((int(row[b]) - prev) % 192)
                c, n = book[v]
                out.append(format(c, '0%db' % n))
                prev = int(row[b])
    s = ''.join(out)
    s += '0' * (-len(s) % 8)
    return int(s, 2).to_bytes(len(s) // 8, 'big')


def _vbits(n, value):
    groups = []
    while True:
        groups.append(value & ((1 << n) - 1))
        value >>= n
        if value == 0:
            break
        value -= 1
    return ''.join(format(g, '0%db' % n) + ('1' if i < len(groups) - 1 else '0') for i, g in enumerate(reversed(groups)))


def _emdf(oamd, joc):
    """EMDF container (ETSI TS 102 366 annex H) with the OAMD (id 11) and JOC (id 14) payloads, the same configuration Dolby's encoder uses."""
    cfg = '0' + '0' + '1' + _vbits(2, 0) + '0' + '0' + '1' + '0' + '0' + '00000' + '00'
    body = '00' + '000'
    for pid, data in ((11, oamd), (14, joc)):
        body += format(pid, '05b') + cfg + _vbits(8, len(data)) + ''.join(format(b, '08b') for b in data)
    body += '00000' + '10' + '01' + '0' * 32 + '0' * 8
    body += '0' * (-len(body) % 8)
    return format(0x5838, '016b') + format(len(body) // 8, '016b') + body


def _crc16(data):
    crc = 0
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x8005) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def _graft(frame, cont, complexity):
    """A core frame -> an Atmos frame: header flag (addbsi), longer frame, the EMDF container in the auxdata field, new CRC."""
    s = bin(int.from_bytes(frame, 'big'))[2:].zfill(len(frame) * 8)
    L = len(s)
    if s[L - 18] != '0' or s[53] != '0':
        raise AtmosError('unexpected core frame layout')
    body = s[:L - 18]
    body = body[:21] + format(FRAME_BYTES // 2 - 1, '011b') + body[32:53] + '1' + format(1, '06b') + '0000000' + '1' + format(complexity, '08b') + body[54:]
    gap = FRAME_BYTES * 8 - len(body) - len(cont) - 32
    if gap < 0:
        raise AtmosError('the side information does not fit in the frame')
    out = body + '0' * gap + cont + format(len(cont), '014b') + '1' + '0'
    b = int(out, 2).to_bytes(len(out) // 8, 'big')
    return b + _crc16(b[2:]).to_bytes(2, 'big')


# -- analysis ----------------------------------------------------------------------------------------------------------------------

def _band_of_bin():
    sb2band = np.zeros(64, int)
    for g, (a, b) in enumerate(_GROUP_SB):
        sb2band[a:b + 1] = _GROUP_BAND12[g]
    return np.array([sb2band[min(63, k // 12)] for k in range(N // 2 + 1)])


def _canon(block, names):
    """Source rows (n x channels) -> (n x 12) canonical channels (FL FR FC LFE BL BR SL SR TFL TFR TBL TBR) + the 6-channel core (L R C LFE Ls Rs)."""
    nm = list(names)
    if 'SL' not in nm and 'SR' not in nm and 'BL' in nm and 'BR' in nm:      # a 5.1 track: its rear pair is the side pair
        nm = ['SL' if n == 'BL' else 'SR' if n == 'BR' else n for n in nm]
    n = block.shape[0]
    canon = np.zeros((n, len(CANON)), np.float64)
    for i, c in enumerate(CANON):
        if c in nm:
            canon[:, i] = block[:, nm.index(c)]
    has = set(nm)
    bed = {}
    for o, src in FOLD.items():
        pairs = [(g, nm.index(k)) for k, g in src.items() if k in has]
        if not pairs:
            bed[o] = np.zeros(n)
            continue
        norm = 1.0 / max(1.0, 0.75 * sum(g for g, _ in pairs))
        bed[o] = sum(g * norm * block[:, i] for g, i in pairs)
    a = 0.7071
    core6 = np.stack([bed['FL'], bed['FR'], bed['FC'], bed['LFE'], a * (bed['SL'] + bed['BL']), a * (bed['SR'] + bed['BR'])], 1)
    return canon, core6


def _estimate(canon, core6, bandmap, win):
    """Least-squares matrices for a batch of frames. canon: (B, N, 12), core6: (B, N, 6). Returns an int array (B, 11, 5, 12): the quantised matrix of each of
    the 11 speaker objects (rows in the order of OBJ_ORDER) from the 5 core channels (L R C Ls Rs) in each of the 12 bands."""
    cidx = [0, 1, 2, 4, 5]
    C = np.fft.rfft(core6[:, :, cidx] * win[None, :, None], axis=1)                 # (B, bins, 5)
    O = np.fft.rfft(canon[:, :, [CANON.index(c) for c in OBJ_ORDER]] * win[None, :, None], axis=1)   # (B, bins, 11)
    B = C.shape[0]
    M = np.zeros((B, len(OBJ_ORDER), 5, 12))
    for b in range(12):
        m = bandmap == b
        if not m.any():
            continue
        Cb, Ob = C[:, m, :], O[:, m, :]
        Rcc = np.einsum('bkc,bkd->bcd', Cb.conj(), Cb).real
        Rco = np.einsum('bkc,bko->bco', Cb.conj(), Ob).real
        tr = np.trace(Rcc, axis1=1, axis2=2)
        ok = tr > 1e-9
        Rcc = Rcc + np.eye(5)[None] * (1e-3 * tr[:, None, None] / 5 + 1e-12)
        sol = np.zeros_like(Rco)
        if ok.any():
            sol[ok] = np.linalg.solve(Rcc[ok], Rco[ok])
        M[:, :, :, b] = sol.transpose(0, 2, 1)
    return np.clip(np.round(M * 8192.0 / 820.0) + 96, 0, 191).astype(int)


OBJ_ORDER = ['FL', 'FR', 'FC', 'BL', 'BR', 'SL', 'SR', 'TFL', 'TFR', 'TBL', 'TBR']


class Stream:
    """The Atmos sound as it is made: add() the decoded rows of each track in turn (tracks join sample for sample), frames() returns the finished E-AC-3 frames
    so far (an elementary stream, ready to be copied into a TV stream), finish() the rest. Raises AtmosError when it cannot work."""

    def __init__(self, ffmpeg, nowin=0, log=None):
        if np is None:
            raise AtmosError('numpy is not available')
        self.log = log
        self.bandmap, self.win = _band_of_bin(), np.hanning(N)
        self.pc, self.pk = np.zeros((0, len(CANON))), np.zeros((0, 6))          # rows waiting for a whole frame
        self.q = []                                                              # per frame: (matrices, with heights?)
        self.tops = False
        self.seq, self.out_i, self.buf, self.err, self.lock = 0, 0, bytearray(), [], threading.Lock()
        self.proc = subprocess.Popen([ffmpeg, '-hide_banner', '-loglevel', 'error', '-y', '-f', 'f32le', '-ar', '48000', '-ch_layout', '5.1', '-i', 'pipe:0',
                                      '-c:a', 'eac3', '-b:a', '%dk' % CORE_KBPS, '-f', 'eac3', 'pipe:1'],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=nowin)

        def pump():
            while True:
                d = self.proc.stdout.read(1 << 16)
                if not d:
                    break
                with self.lock:
                    self.buf += d
        self._t = threading.Thread(target=pump, daemon=True)
        self._t.start()
        threading.Thread(target=lambda: self.err.append(self.proc.stderr.read()), daemon=True).start()

    def add(self, x, names):
        """x: float rows (n x len(names)) at 48 kHz."""
        canon, core6 = _canon(x, names)
        if {'TFL', 'TFR', 'TBL', 'TBR'} & set(names):
            self.tops = True
        self.pc, self.pk = np.concatenate([self.pc, canon]), np.concatenate([self.pk, core6])
        self._blocks()

    def _blocks(self):
        nb = len(self.pc) // N
        if not nb:
            return
        c, k = self.pc[:nb * N], self.pk[:nb * N]
        self.pc, self.pk = self.pc[nb * N:], self.pk[nb * N:]
        qq = _estimate(c.reshape(nb, N, -1), k.reshape(nb, N, -1), self.bandmap, self.win)
        for i in range(nb):
            self.q.append((qq[i], self.tops))
        try:
            self.proc.stdin.write(np.clip(k, -1, 1).astype('<f4').tobytes())
        except (OSError, ValueError):
            raise AtmosError('the core encoder stopped: ' + b''.join(self.err).decode('utf-8', 'replace').strip()[-200:])

    def _out(self):
        with self.lock:
            buf = self.buf
            out, i = [], 0
            while i + 4 <= len(buf):
                if buf[i] != 0x0B or buf[i + 1] != 0x77:
                    raise AtmosError('the encoder wrote an unexpected stream')
                size = (((buf[i + 2] & 7) << 8 | buf[i + 3]) + 1) * 2
                if i + size > len(buf):
                    break
                out.append(bytes(buf[i:i + size]))
                i += size
            del buf[:i]
        res = []
        for f in out:
            if not self.q:
                raise AtmosError('no audio')
            q, tops = self.q[min(self.out_i, len(self.q) - 1)]
            self.out_i += 1
            present = set(range(7)) | ({7, 8, 9, 10} if tops else set())
            qd = {OBJECT_OF[c]: q[k] for k, c in enumerate(OBJ_ORDER)}
            res.append(_graft(f, _emdf(OAMD, _joc_payload(qd, present, self.seq)), 16))      # 16 = the objects the OAMD declares (15 + LFE), whatever is present
            self.seq = self.seq + 1 if self.seq < 1023 else 1
        return res

    def frames(self):
        return self._out()

    def finish(self):
        if len(self.pc):                                                         # the last part frame: silence to fill it
            pad = (-len(self.pc)) % N
            self.pc = np.concatenate([self.pc, np.zeros((pad, self.pc.shape[1]))])
            self.pk = np.concatenate([self.pk, np.zeros((pad, self.pk.shape[1]))])
            self._blocks()
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        self.proc.wait()
        self._t.join(10)
        if self.proc.returncode:
            raise AtmosError('the core encoder failed: ' + b''.join(self.err).decode('utf-8', 'replace').strip()[-200:])
        return self._out()

    def kill(self):
        try:
            self.proc.kill()
        except OSError:
            pass


def decode_rows(ffmpeg, path, nch, nowin=0, chunk_frames=N * 64, gvec=None):
    """Yields the audio file's rows (float64, n x nch) at 48 kHz. gvec: a linear gain per channel (the Channels window), or None."""
    gv = np.array(gvec, dtype=np.float64) if gvec else None
    p = subprocess.Popen([ffmpeg, '-hide_banner', '-loglevel', 'error', '-i', path, '-vn', '-f', 'f32le', '-acodec', 'pcm_f32le', '-ar', '48000', '-ac', str(nch), 'pipe:1'],
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=nowin)
    carry = b''
    try:
        while True:
            raw = p.stdout.read(chunk_frames * nch * 4)
            if not raw:
                break
            raw = carry + raw
            whole = len(raw) // (nch * 4) * (nch * 4)
            carry = raw[whole:]
            if whole:
                rows = np.frombuffer(raw[:whole], dtype='<f4').reshape(-1, nch).astype(np.float64)
                yield rows * gv if gv is not None else rows
    finally:
        try:
            p.stdout.close()
        except OSError:
            pass
        p.kill()
        p.wait()


def build(sources, out_path, ffmpeg, nowin=0, log=None, cancel=None):
    """Makes the Atmos sound of the `sources` (a list of {'path': audio file, 'names': channel names}), joined sample for sample, as an audio-only MP4 at out_path.
    Raises AtmosError when it cannot (the caller then makes the ordinary 5.1)."""
    if np is None:
        raise AtmosError('numpy is not available')
    if not any(eligible(s['names']) for s in sources):
        raise AtmosError('no 7.1 source')
    work = out_path + '.work'
    os.makedirs(work, exist_ok=True)
    raw = os.path.join(work, 'atmos.ec3')
    st = Stream(ffmpeg, nowin, log)
    try:
        with open(raw, 'wb') as o:
            for src in sources:
                names = list(src['names'])
                for rows in decode_rows(ffmpeg, src['path'], len(names), nowin, gvec=src.get('gvec')):
                    if cancel is not None and cancel.is_set():
                        raise AtmosError('cancelled')
                    st.add(rows, names)
                    for f in st.frames():
                        o.write(f)
            for f in st.finish():
                o.write(f)
        r = subprocess.run([ffmpeg, '-hide_banner', '-loglevel', 'error', '-y', '-i', raw, '-c:a', 'copy', '-f', 'mp4', '-movflags', '+faststart', out_path + '.part'],
                           capture_output=True, text=True, creationflags=nowin)
        if r.returncode or not os.path.exists(out_path + '.part'):
            raise AtmosError('the sound could not be packed: ' + (r.stderr or '').strip()[-200:])
        os.replace(out_path + '.part', out_path)
        if log:
            log('atmos: %d frames, %s' % (st.out_i, 'with heights' if st.tops else 'floor only'))
    except AtmosError:
        raise
    except Exception as exc:
        raise AtmosError(str(exc))
    finally:
        st.kill()
        import shutil
        shutil.rmtree(work, ignore_errors=True)
