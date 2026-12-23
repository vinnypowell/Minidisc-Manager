"""Smart surround engine: makes a pseudo 5.1 / 7.1 version of a stereo file by SEPARATING it (vocals, piano, drums, bass, the rest) and placing the parts.

Runs inside the program (numpy + ONNX Runtime + Deezer's Spleeter model, MIT licence, no TensorFlow); the model file is part of the installation
(models\\spleeter).
The placement (version "G" of the tests): lead vocal in the centre; the vocal's width, the band and a delayed copy of the band behind; bursts of rear
takeover guided by where a plain upmix of the same track puts sound in its rears; the piano mostly at the sides; short vocal throws to a rear on emphasised words; the bass channel kept
light; the loudness held steady so the takeover does not make the track jump louder and quieter; the whole mix then rises and falls as the stereo
original does, and its peaks are kept 2 dB under full level. It is an estimate of surround, not a real mix.

    make(src, out_wav, '5.1' | '7.1', progress=fn(step, fraction), cancel=threading.Event)  ->  {'seconds', 'channels', 'layout'}
    available()  ->  (True, '') when numpy, ONNX Runtime and the model are all there, else (False, why)"""
import os
import shutil
import subprocess
import sys
import time

import numpy as np

import spatial

RATE = 44100
FF = spatial.FFMPEG
PEAK = 10 ** (-2.0 / 20)                                              # headroom: no channel above -2 dBFS
MODEL_NAMES = ('spleeter5_fp16weights.onnx',)
KARA_NAME = 'UVR_MDXNET_KARA_2.onnx'                              # lead / backing voices; without it the surround is made as before


class EngineError(RuntimeError):
    """A problem the user can be told about."""


class Cancelled(EngineError):
    pass


# ---------------------------------------------------------------------------------------------------------------------------------------
# What is installed
# ---------------------------------------------------------------------------------------------------------------------------------------
def _model_dirs():
    base = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))              # an installed program carries the model in its own folder
    yield os.path.join(base, 'models', 'spleeter')
    try:
        from mdm_paths import ASR_DIR                                                      # a development copy: next to the speech recogniser's folder
        yield os.path.join(os.path.dirname(ASR_DIR), 'smart', 'spleeter')
    except Exception:
        pass


def model_file():
    for d in _model_dirs():
        for root, _dirs, files in os.walk(d):
            for name in MODEL_NAMES:
                if name in files:
                    return os.path.join(root, name)
    return ''


def kara_file():
    for d in _model_dirs():
        for root, _dirs, files in os.walk(d):
            if KARA_NAME in files:
                return os.path.join(root, KARA_NAME)
    return ''


def available():
    try:
        import onnxruntime  # noqa: F401
    except Exception as exc:
        return False, 'The separation tools are not installed (%s).' % exc
    if not model_file():
        return False, 'The separation model is missing.'
    return True, ''


# ---------------------------------------------------------------------------------------------------------------------------------------
# Small signal helpers (numpy only)
# ---------------------------------------------------------------------------------------------------------------------------------------
def mid(a): return (a[0] + a[1]) / 2
def side(a): m = mid(a); return a[0] - m, a[1] - m
def delay(a, ms): d = int(RATE * ms / 1000); return np.concatenate([np.zeros(d, a.dtype), a[:-d]]) if d else a
def rmsdb(a): return 10 * np.log10(float((a.astype(np.float64) ** 2).mean()) + 1e-12)
def curve(idx, v, n): return np.interp(np.arange(n), idx, v).astype(np.float32)
def smoothstep(x): return x * x * (3 - 2 * x)


def lp(a, hz):
    """A smooth low-pass (full below 0.8 x hz, nothing above 1.25 x hz) that adds no delay: done in the frequency domain."""
    f = np.fft.rfftfreq(len(a), 1.0 / RATE)
    w = np.clip((1.25 * hz - f) / (0.45 * hz), 0, 1)
    return np.fft.irfft(np.fft.rfft(a) * (0.5 - 0.5 * np.cos(np.pi * w)), len(a)).astype(np.float32)


def mavg(a, size):
    """Moving average over `size` samples (the ends repeat their edge value)."""
    a = a.astype(np.float64)
    pad = size // 2
    c = np.cumsum(np.concatenate([np.full(pad + 1, a[0]), a, np.full(size - pad, a[-1])]))
    return (c[size:size + len(a)] - c[:len(a)]) / size


def env_db(x, win=0.5, hop=0.05):
    sq = mavg(x.astype(np.float64) ** 2, int(RATE * win))
    idx = np.arange(0, len(x), int(RATE * hop))
    return idx, 10 * np.log10(sq[idx] + 1e-12)


def smooth_ar(v, attack, release, rate=20.0):
    out = np.empty_like(v)
    y = v[0]
    a, r = 1 - np.exp(-1.0 / (attack * rate)), 1 - np.exp(-1.0 / (release * rate))
    for i, x in enumerate(v):
        y += (x - y) * (a if x > y else r)
        out[i] = y
    return out


def _run(args):
    return subprocess.run([FF, '-hide_banner', '-loglevel', 'error'] + args, capture_output=True, creationflags=spatial.NOWIN)


# ---------------------------------------------------------------------------------------------------------------------------------------
# The steps
# ---------------------------------------------------------------------------------------------------------------------------------------
def upmix_driver(src_wav, tmp_wav):
    """0..1 over time: how strongly the plain upmix of this track puts sound in its rears (against its fronts), and the front level of that plain upmix."""
    spatial.upmix(src_wav, tmp_wav, '7.1', 'auto')
    r = _run(['-i', tmp_wav, '-vn', '-f', 'f32le', '-ar', str(RATE), '-ac', '8', 'pipe:1'])
    a = np.frombuffer(r.stdout, dtype='<f4').reshape(-1, 8).T.copy()
    w = int(RATE * 0.5)
    m = a.shape[1] // w
    p = lambda c: (c[:m * w].reshape(m, w) ** 2).mean(1)
    tl = 10 * np.log10((p(a[4]) + p(a[5])) / 2 + 1e-12) - 10 * np.log10((p(a[0]) + p(a[1])) / 2 + 1e-12)
    lo, hi = np.percentile(tl, 20), np.percentile(tl, 90)
    front = 10 * np.log10((10 ** (rmsdb(a[0]) / 10) + 10 ** (rmsdb(a[1]) / 10)) / 2)
    return np.arange(m) * w + w // 2, np.clip((tl - lo) / max(hi - lo, 1.0), 0, 1), front


N_FFT, HOP, N_FRAMES, N_BINS = 4096, 1024, 512, 1536             # the model looks at 512 frames (11.9 s) and the lowest 1536 bins (16.5 kHz) at a time
STEMS = ('vocals', 'piano', 'drums', 'bass', 'other')             # the order of the model's outputs


def read_wav(path):
    """A 16-bit stereo WAV as float32 (2, n)."""
    import wave
    with wave.open(path, 'rb') as w:
        if w.getnchannels() != 2 or w.getsampwidth() != 2:
            raise EngineError('The file could not be read.')
        raw = w.readframes(w.getnframes())
    return (np.frombuffer(raw, dtype='<i2').astype(np.float32) / 32768.0).reshape(-1, 2).T.copy()


def separate(wav_path, progress, cancel):
    """The five parts (vocals, piano, drums, bass, other) of a 44.1 kHz stereo WAV, by Deezer's Spleeter model run with ONNX Runtime. This is
    Spleeter's own method written out in numpy: the short-time Fourier transform, the model's estimate of each part's loudness at every frequency,
    ratio masks from those estimates (carried on above 16.5 kHz with their average, so nothing of the top end is lost), and back to sound.
    The parts add up to the original."""
    import onnxruntime as ort
    path = model_file()
    if not path:
        raise EngineError('The separation model is missing.')
    mix = read_wav(wav_path)
    opts = ort.SessionOptions()
    opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    sess = ort.InferenceSession(path, sess_options=opts, providers=['CPUExecutionProvider'])
    total = mix.shape[1]
    bins = N_FFT // 2 + 1
    win = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(N_FFT) / N_FFT)).astype(np.float32)
    x = np.concatenate([np.zeros((2, N_FFT), np.float32), mix], axis=1)
    frames = (x.shape[1] + HOP - 1) // HOP
    x = np.pad(x, ((0, 0), (0, (frames - 1) * HOP + N_FFT - x.shape[1])))
    out = np.zeros((len(STEMS), 2, x.shape[1]), np.float32)
    n_chunks = (frames + N_FRAMES - 1) // N_FRAMES
    for i in range(n_chunks):
        if cancel is not None and cancel.is_set():
            raise Cancelled('Cancelled.')
        first = i * N_FRAMES
        n = min(N_FRAMES, frames - first)
        spec = np.zeros((2, N_FRAMES, bins), np.complex64)
        for c in range(2):
            view = np.lib.stride_tricks.sliding_window_view(x[c, first * HOP:(first + n - 1) * HOP + N_FFT], N_FFT)[::HOP]
            spec[c, :n] = np.fft.rfft(view * win, axis=1)
        mag = np.abs(spec[:, :, :N_BINS]).transpose(1, 2, 0)[None].astype(np.float32)      # (1, frames, bins, 2)
        est = sess.run(None, {sess.get_inputs()[0].name: mag})[0][0]                       # (part, frames, bins, 2)
        power = est ** 2
        denom = power.sum(0) + 1e-10
        for k in range(len(STEMS)):
            mask = (power[k] + 1e-10 / len(STEMS)) / denom
            mask = np.concatenate([mask, np.repeat(mask.mean(axis=1, keepdims=True), bins - N_BINS, axis=1)], axis=1)
            for c in range(2):
                y = np.fft.irfft(spec[c, :n] * mask[:n, :, c], N_FFT, axis=1).astype(np.float32) * win * np.float32(2.0 / 3.0)
                for j in range(n):
                    a = (first + j) * HOP
                    out[k, c, a:a + N_FFT] += y[j]
        if progress:
            progress('separating', 0.1 + 0.8 * (i + 1) / n_chunks)
    return {nm: out[k, :, N_FFT:N_FFT + total] for k, nm in enumerate(STEMS)}


# ---------------------------------------------------------------------------------------------------------------------------------------
# Lead and backing voices (Ultimate Vocal Remover's "Karaoke 2" model, by the UVR developers; MIT with credit, see THIRD-PARTY-NOTICES.txt)
# ---------------------------------------------------------------------------------------------------------------------------------------
K_FFT, K_HOP, K_F, K_T = 5120, 1024, 2048, 256                         # the model looks at 256 frames (5.9 s) and the lowest 2048 bins
K_CHUNK = K_HOP * (K_T - 1)
BACKING_MAX = RATE * 60 * 12                                          # a longer file is placed without this step (it needs a lot of memory)


BACKING_SPLIT = 'subtract'                                            # 'subtract' (cleaner, tried by ear against 'mask') or 'mask'
SWELL_ATTACK, SWELL_RELEASE = 0.6, 1.8                                # seconds: how fast the rear speakers open in an instrumental passage and close when the voice comes back


def _stft(x, nfft):                                                   # (2, n) -> (2, bins, frames), hop 1024, centred
    win = np.hanning(nfft + 1)[:-1].astype(np.float32)
    x = np.pad(x.astype(np.float32), ((0, 0), (nfft // 2, nfft // 2)), mode='reflect')
    frames = 1 + (x.shape[1] - nfft) // K_HOP
    out = np.empty((x.shape[0], nfft // 2 + 1, frames), np.complex64)
    for c in range(x.shape[0]):
        view = np.lib.stride_tricks.sliding_window_view(x[c], nfft)[::K_HOP][:frames]
        for a in range(0, frames, 512):                               # a few hundred frames at a time, to keep the memory small
            out[c, :, a:a + 512] = np.fft.rfft(view[a:a + 512] * win, axis=1).T
    return out


def _istft(s, nfft, length):
    win = np.hanning(nfft + 1)[:-1].astype(np.float32)
    frames = s.shape[2]
    total = nfft + K_HOP * (frames - 1)
    y, norm = np.zeros((s.shape[0], total), np.float32), np.zeros(total, np.float32)
    for i in range(frames):
        y[:, i * K_HOP:i * K_HOP + nfft] += np.fft.irfft(s[:, :, i], n=nfft, axis=1).astype(np.float32) * win
        norm[i * K_HOP:i * K_HOP + nfft] += win ** 2
    y /= np.maximum(norm, 1e-8)
    return y[:, nfft // 2:nfft // 2 + length]


def _share(vocals, lead_guess):
    """Shares the separated vocal between lead and backing (a soft mask), so that the two still add up to it exactly. Returns the backing."""
    n = vocals.shape[1]
    block, margin = K_HOP * 1280, K_HOP * 8                           # about 30 s at a time
    back = np.empty_like(vocals)
    for start in range(0, n, block):
        a, b = max(0, start - margin), min(n, start + block + margin)
        v, g = _stft(vocals[:, a:b], 4096), _stft(lead_guess[:, a:b], 4096)
        p, q = np.abs(g) ** 2, np.abs(v - g) ** 2
        lead = _istft(v * (p / (p + q + 1e-10)), 4096, b - a)
        end = min(n, start + block)
        back[:, start:end] = vocals[:, start:end] - lead[:, start - a:end - a]
    return back


def backing_voices(mix, vocals, progress, cancel):
    """The backing voices within the separated `vocals` of the stereo `mix`. The model gives the mix without the LEAD voice; what it took away is the lead."""
    import onnxruntime as ort
    sess = ort.InferenceSession(kara_file(), providers=['CPUExecutionProvider'])
    name = sess.get_inputs()[0].name
    n, trim = mix.shape[1], K_FFT // 2
    gen = K_CHUNK - 2 * trim
    pad = gen - n % gen
    x = np.zeros((2, trim + n + pad + trim), np.float32)
    x[:, trim:trim + n] = mix
    rest = np.empty((2, n + pad), np.float32)
    starts = range(0, n + pad, gen)
    for i, start in enumerate(starts):
        if cancel is not None and cancel.is_set():
            raise Cancelled('Cancelled.')
        s = _stft(x[:, start:start + K_CHUNK], K_FFT)[:, :K_F, :K_T]
        inp = np.stack([s[0].real, s[0].imag, s[1].real, s[1].imag])[None].astype(np.float32)
        inp[:, :, :3, :] = 0
        est = (sess.run(None, {name: inp})[0] - sess.run(None, {name: -inp})[0])[0] * 0.5      # both ways round: less of the model's own noise
        full = np.zeros((2, K_FFT // 2 + 1, K_T), np.complex64)
        full[0, :K_F] = est[0] + 1j * est[1]
        full[1, :K_F] = est[2] + 1j * est[3]
        rest[:, start:start + gen] = _istft(full, K_FFT, K_CHUNK)[:, trim:-trim]
        if progress:
            progress('backing', 0.30 + 0.62 * (i + 1) / len(starts))
    lead = mix - rest[:, :n] * 1.065                                  # the model's estimate of the lead voice
    if BACKING_SPLIT == 'mask':
        return _share(vocals, lead)                                   # the older way: a soft mask in long windows (it smears: the backing voices sound robotic and echoey)
    return (vocals - lead).astype(np.float32)                         # the backing voices are what is left of the vocals when the lead is taken away: no mask, so nothing is smeared


def backing_presence(vocals, backing):
    """0..1 over time: how clearly there are backing voices. 0 = they are 10 dB or more under the whole vocal (or near silent), 1 = within 5 dB of it."""
    idx, ks = env_db(np.sqrt((backing ** 2).sum(0)), 1.0)
    _, v = env_db(np.sqrt((vocals ** 2).sum(0)), 1.0)
    x = np.clip((ks - v + 10.0) / 5.0, 0, 1) * np.clip((ks + 42.0) / 6.0, 0, 1)
    x = mavg(x, 30)                                                   # a lone blip does not count
    return idx, smoothstep(np.clip(smooth_ar(x, 0.5, 1.5), 0, 1))


GUARD_FINE, GUARD_BAD, GUARD_GAP_LO, GUARD_GAP_HI = 3.0, -6.0, -1.0, 3.0      # how far (dB) the rear instruments may be over the lead voice: well balanced track ... badly balanced track
GUARD_CEILING, GUARD_KNEE, GUARD_MOST = 3.5, 4.0, 12.0                         # instruments in the surround speakers vs the front pair as heard (dB); softness of the start; most that is ever taken off
GUARD_ATTACK, GUARD_RELEASE = 0.6, 2.5                                         # seconds: how fast the instruments are taken down / let back up (slow enough that notes are not pumped)
CEIL_ATTACK, CEIL_RELEASE = 0.6, 2.5
def _knee(x, w):                                                   # 0 well under the threshold, a smooth start around it, then 1:1
    return np.where(x <= -w / 2, 0.0, np.where(x >= w / 2, x, (x + w / 2) ** 2 / (2 * w)))
def _weigh(x):                                                     # A-weighting: how loud it SOUNDS rather than how much energy it has (the front is bass heavy, the rears bright)
    f = np.fft.rfftfreq(len(x), 1 / RATE); f[0] = 1; f2 = f ** 2
    a = (12194 ** 2 * f2 ** 2) / ((f2 + 20.6 ** 2) * np.sqrt((f2 + 107.7 ** 2) * (f2 + 737.9 ** 2)) * (f2 + 12194 ** 2)) * 10 ** (2.0 / 20)
    return np.fft.irfft(np.fft.rfft(x.astype(np.float64)) * a, len(x)).astype(np.float32)



class Mix:
    def __init__(self, S, driver, backing=None):
        self.K = backing                                              # None: the voices as one; else the backing voices go round the back
        self.V, self.D, self.B, self.O = S['vocals'] if backing is None else S['vocals'] - backing, S['drums'], S['bass'], S['other']
        self.n = self.V.shape[1]
        self.driver = driver
        self.Vm, (self.Vl, self.Vr) = mid(self.V), side(self.V)
        self.Dm, self.Om = mid(self.D), mid(self.O)
        self.Ol, self.Or = side(self.O)
        self.P = S['piano']
        self.Pl, self.Pr = side(self.P)
        self.plain = False
        if backing is not None:
            self.wide = self.Vl, self.Vr
            self.Vl, self.Vr = 0.6 * self.Vl, 0.6 * self.Vr         # less of the lead's width goes round the back

    def swell(self):
        wide = np.sqrt((self.Ol + self.Pl) ** 2 + (self.Or + self.Pr) ** 2 + 0.5 * (self.Vl ** 2 + self.Vr ** 2))    # the piano counts with the band for the timing
        idx, e = env_db(wide)
        lo, hi = np.percentile(e, 25), np.percentile(e, 80)
        return idx, np.clip((e - lo) / max(hi - lo, 1.0), 0, 1)

    def gaps(self):                                                   # 1 where the vocal is quiet or absent (an instrumental passage)
        idx, e = env_db(self.Vm, 0.4)
        e = np.maximum(e, -90)
        lo, hi = np.percentile(e, 10), np.percentile(e, 60)
        return idx, 1 - np.clip((e - lo) / max(hi - lo, 1.0), 0, 1)

    def events(self):                                                 # emphasised moments of the vocal: peaks well above their surroundings
        idx, e = env_db(self.Vm, 0.3)
        e = np.maximum(e, -90)
        med = mavg(e, 40)
        thr = np.percentile(e, 80)
        ev, last = [], -99.0
        for i in range(1, len(e) - 1):
            t = idx[i] / RATE
            if e[i] >= e[i - 1] and e[i] > e[i + 1] and e[i] > med[i] + 3.5 and e[i] > thr and t - last >= 2.5:
                ev.append(t)
                last = t
        return ev

    def clear_words(self):
        """Moments where the lead is CLEARLY emphasised: a peak well above the singing around it and among its loudest tenth, at least 3 s apart."""
        idx, e = env_db(self.Vm, 0.3)
        e = np.maximum(e, -90)
        med, thr = mavg(e, 40), np.percentile(e, 90)
        out, last = [], -99.0
        for i in range(1, len(e) - 1):
            t = idx[i] / RATE
            if e[i] >= e[i - 1] and e[i] > e[i + 1] and e[i] > med[i] + 5.0 and e[i] > thr and t - last >= 3.0:
                out.append(t)
                last = t
        return out

    def build(self):
        V, D, B, O, n = self.V, self.D, self.B, self.O, self.n
        Vm, Vl, Vr, Dm, Om, Ol, Or = self.Vm, self.Vl, self.Vr, self.Dm, self.Om, self.Ol, self.Or
        i1, s = self.swell()
        i2, g = self.gaps()
        x = np.maximum(s, 0.8 * np.interp(i1, i2, g))
        di, dx = self.driver
        x = 0.75 * np.interp(i1, di, dx) + 0.25 * x
        r = curve(i1, smoothstep(smooth_ar(x, SWELL_ATTACK, SWELL_RELEASE)), n)
        if self.plain:
            r = r * 0
        dO = delay(O[0], 23), delay(O[1], 29)                         # a decorrelated copy of the band for the rears
        FL = 0.3 * V[0] + D[0] + 0.85 * B[0] + (0.85 - 0.4 * r) * O[0]
        FR = 0.3 * V[1] + D[1] + 0.85 * B[1] + (0.85 - 0.4 * r) * O[1]
        FC = 1.1 * Vm + 0.2 * Dm + 0.15 * Om
        SL = (1.0 * Vl) * (0.7 + 0.5 * r) + (0.5 + 0.9 * r) * (O[0] + 0.5 * dO[0]) + 0.1 * delay(D[0], 8)
        SR = (1.0 * Vr) * (0.7 + 0.5 * r) + (0.5 + 0.9 * r) * (O[1] + 0.5 * dO[1]) + 0.1 * delay(D[1], 8)
        BL = (0.8 * Vl) * (0.6 + 0.6 * r) + (0.6 + 1.2 * r) * (0.9 * Ol + 0.7 * dO[0]) + 0.1 * delay(D[0], 14)
        BR = (0.8 * Vr) * (0.6 + 0.6 * r) + (0.6 + 1.2 * r) * (0.9 * Or + 0.7 * dO[1]) + 0.1 * delay(D[1], 14)
        LFE = lp(B[0] + B[1], 90) * 0.5
        if not self.plain:
            lead = self.K is not None                                 # with backing voices: only clearly stressed words, at half the strength
            win = np.hanning(int(RATE * (1.2 if lead else 1.4))).astype(np.float32)
            for k, t in enumerate(self.clear_words() if lead else self.events()):      # a brief, clean send (no delay) of the word to one rear, alternating sides
                a = max(0, int(RATE * (t + 0.05) - len(win) / 2))
                b = min(n, a + len(win))
                amt = (0.45 if lead else 0.9) * Vm[a:b] * win[:b - a]
                if k % 2 == 0:
                    BR[a:b] += amt
                    SR[a:b] += 0.5 * amt
                else:
                    BL[a:b] += amt
                    SL[a:b] += 0.5 * amt
        P = self.P                                                    # the piano has its own place: mostly the sides, some in front and behind
        FL, FR = FL + 0.35 * P[0], FR + 0.35 * P[1]
        SL, SR = SL + 1.2 * P[0], SR + 1.2 * P[1]
        BL, BR = BL + 0.3 * P[0], BR + 0.3 * P[1]
        kp = np.zeros((8, n), np.float32)                             # the part of the rear channels that is the backing voices (never turned down later)
        if self.K is not None:                                        # the backing voices: mostly behind and at the sides, a little in front
            K, (wl, wr) = self.K, self.wide
            FL, FR = FL + 0.25 * K[0] + 0.4 * wl, FR + 0.25 * K[1] + 0.4 * wr
            kp[4], kp[5], kp[6], kp[7] = 1.2 * K[0], 1.2 * K[1], 1.0 * K[0], 1.0 * K[1]
            BL, BR = BL + kp[4], BR + kp[5]
            SL, SR = SL + kp[6], SR + kp[7]
        return np.stack([FL, FR, FC, LFE, BL, BR, SL, SR]).astype(np.float32), kp

    def final(self):
        """The eight channels, levelled like a real 5.1 mix, then kept from overpowering the lead vocal (see the notes at GUARD_* below)."""
        ch, kp = self.build()
        raw = ch.copy()
        front = 10 * np.log10((10 ** (rmsdb(ch[0]) / 10) + 10 ** (rmsdb(ch[1]) / 10)) / 2)
        self.plain = True
        try:
            ref, _ = self.build()
        finally:
            self.plain = False
        for i, tgt in ((4, -6.0), (5, -6.0), (6, -9.0), (7, -9.0), (3, -12.0)):   # levels from a real 5.1 mix: rears about 6 dB, sides 9 dB, bass channel 12 dB under the front pair
            g = 10 ** ((front + tgt - rmsdb(ch[i])) / 20)
            ch[i] *= g
            ref[i] *= g
            kp[i] *= g
        idx, pc = env_db(np.sqrt((ch ** 2).sum(0)), 1.0)
        _, pr = env_db(np.sqrt((ref ** 2).sum(0)), 1.0)
        d = smooth_ar(np.clip(pc - pr, -12, 12), 0.4, 1.5)             # steady loudness: undo the level changes the takeover itself causes
        dc = (10 ** (curve(idx, -np.clip(d, -8, 8), ch.shape[1]) / 20))[None, :]
        ch = ch * dc
        kp = kp * dc
        return self._guard(ch, kp, raw)

    def _guard(self, ch, kp, raw):
        """Lowers only the INSTRUMENTS in the rear speakers (never the backing voices, never the front): (1) while the lead sings, the instruments behind
        may not exceed the lead voice by more than G dB, and G tightens with how badly THIS track's rears overpower its voice (+3 dB for a well balanced
        track down to -6 dB for a bad one); (2) as heard (A-weighted) the instruments in the four surround speakers never sound more than GUARD_CEILING dB louder than the
        front pair. The backing voices are a separate group: never lowered, and their level never changes what is done to the instruments. Both have a soft knee, so a well balanced track changes by only about 1 dB and a harsh one a good deal more."""
        n = ch.shape[1]
        non = ch[4:8] - kp[4:8]
        keep = kp[4:8]
        gi, centre_now = env_db(ch[2], 0.4)
        _, centre_raw = env_db(raw[2], 0.4)
        _, voice = env_db(1.1 * self.Vm, 0.4)
        voice = voice + (centre_now - centre_raw)
        _, rear = env_db(np.sqrt((non ** 2).sum(0)), 0.4)
        singing = smoothstep(np.clip((voice - (np.percentile(voice, 70) - 14.0)) / 6.0, 0, 1))
        sing = singing > 0.5
        gap0 = float(np.median((rear - voice)[sing])) if sing.any() else -99.0
        G = GUARD_FINE - (GUARD_FINE - GUARD_BAD) * float(np.clip((gap0 - GUARD_GAP_LO) / (GUARD_GAP_HI - GUARD_GAP_LO), 0, 1))
        cut = smooth_ar(np.minimum(_knee(rear - (voice + G), GUARD_KNEE), GUARD_MOST) * singing, GUARD_ATTACK, GUARD_RELEASE)
        non = non * (10 ** (-curve(gi, cut, n) / 20))[None, :]
        wf = np.sqrt(_weigh(ch[0]) ** 2 + _weigh(ch[1]) ** 2)
        ws = np.sqrt(sum(_weigh(non[i]) ** 2 for i in range(4)))        # the instruments on their own: the backing voices never change how loud the instruments are, nor the other way round
        ci, fe = env_db(wf, 0.5)
        _, sx = env_db(ws, 0.5)
        over = smooth_ar(np.minimum(_knee(sx - (fe + GUARD_CEILING), GUARD_KNEE), GUARD_MOST), CEIL_ATTACK, CEIL_RELEASE)
        non = non * (10 ** (-curve(ci, over, n) / 20))[None, :]
        out = ch.copy()
        out[4:8] = non + keep
        return out


def follow_dynamics(ch, src):
    """Makes the surround mix as loud and quiet, section by section, as the stereo original `src` is: without this the loud sections came out about
    2 dB more emphasised than in the original. One gain for all channels (so the balance stays), at most 4 dB either way, over about 1.5 s."""
    idx, out_db = env_db(np.sqrt((ch ** 2).sum(0)), 1.0)
    _, src_db = env_db(np.sqrt((src ** 2).sum(0)), 1.0)
    diff = src_db - out_db
    loud = src_db > np.percentile(src_db, 15)                         # the usual difference between the two is judged where there is real sound
    corr = np.clip(diff - np.median(diff[loud]), -4, 4)
    corr = mavg(np.where(src_db > -45, corr, 0.0), 30)                # near-silence is left alone
    return ch * (10 ** (curve(idx, corr, ch.shape[1]) / 20)).astype(np.float32)[None, :]


def make(src, out, mode, progress=None, cancel=None):
    """Writes the pseudo `mode` ('5.1' | '7.1') 16-bit WAV `out` from the stereo file `src`. Raises EngineError (Cancelled when stopped)."""
    if mode not in ('5.1', '7.1'):
        raise EngineError('Choose 5.1 or 7.1.')
    ok, why = available()
    if not ok:
        raise EngineError(why)
    say = progress or (lambda step, frac: None)
    stop = lambda: cancel is not None and cancel.is_set()
    t0 = time.time()
    tmp = out + '.work'
    os.makedirs(tmp, exist_ok=True)
    try:
        say('reading', 0.02)
        wav = os.path.join(tmp, 'src.wav')
        _run(['-y', '-i', src, '-vn', '-ac', '2', '-ar', str(RATE), '-c:a', 'pcm_s16le', wav])
        if not os.path.isfile(wav) or os.path.getsize(wav) < 1000:
            raise EngineError('The file could not be read.')
        if stop():
            raise Cancelled('Cancelled.')
        say('analysing', 0.06)
        di, dx, front = upmix_driver(wav, os.path.join(tmp, 'up.wav'))
        mix = read_wav(wav)
        lead_step = bool(kara_file()) and mix.shape[1] <= BACKING_MAX
        part = (lambda step, f: say(step, 0.08 + (f - 0.1) / 0.8 * 0.22)) if lead_step else say      # separating is then only the first third of the wait
        say('separating', 0.08 if lead_step else 0.1)
        S = separate(wav, part, cancel)
        if stop():
            raise Cancelled('Cancelled.')
        backing = None
        if lead_step:
            say('backing', 0.30)
            try:
                backing = backing_voices(mix, S['vocals'], say, cancel)
            except MemoryError:
                backing = None                                        # placed without it rather than not at all
            if stop():
                raise Cancelled('Cancelled.')
        say('placing', 0.93 if lead_step else 0.9)
        ch = Mix(S, (di, dx)).final()
        if stop():
            raise Cancelled('Cancelled.')
        if backing is not None:                                       # where there are clear backing voices, fade over to the placement that puts them behind
            idx, there = backing_presence(S['vocals'], backing)
            if stop():
                raise Cancelled('Cancelled.')
            if there.max() > 0.01:
                w = curve(idx, there, ch.shape[1])
                ch = ch * (1 - w)[None, :] + Mix(S, (di, dx), backing).final() * w[None, :]
        if stop():
            raise Cancelled('Cancelled.')
        if mode == '5.1':                                             # fold the sides into the backs, then set the back pair to the same level as the 7.1 rears
            ch = np.stack([ch[0], ch[1], ch[2], ch[3], ch[4] + 0.8 * ch[6], ch[5] + 0.8 * ch[7]]).astype(np.float32)
            f = 10 * np.log10((10 ** (rmsdb(ch[0]) / 10) + 10 ** (rmsdb(ch[1]) / 10)) / 2)
            for i in (4, 5):
                ch[i] *= 10 ** ((f - 6.0 - rmsdb(ch[i])) / 20)
        ch = follow_dynamics(ch, sum(S.values()))                     # the parts add up to the original
        if stop():
            raise Cancelled('Cancelled.')
        cur = 10 * np.log10((10 ** (rmsdb(ch[0]) / 10) + 10 ** (rmsdb(ch[1]) / 10)) / 2)
        ch = ch * 10 ** ((front - cur) / 20)                          # the fronts as loud as the plain upmix's fronts
        pk = float(np.abs(ch).max())
        if pk > PEAK:
            ch = ch * (PEAK / pk)
        if stop():
            raise Cancelled('Cancelled.')
        say('writing', 0.97 if lead_step else 0.95)
        raw = os.path.join(tmp, 'mix.f32')
        ch.T.astype('<f4').tofile(raw)
        r = _run(['-y', '-f', 'f32le', '-ar', str(RATE), '-ac', str(ch.shape[0]), '-channel_layout', mode, '-i', raw, '-c:a', 'pcm_s16le', '-f', 'wav', out])
        if r.returncode:
            raise EngineError('The surround file could not be written: %s' % r.stderr.decode('utf-8', 'replace')[-200:])
        return {'seconds': round(time.time() - t0, 1), 'channels': int(ch.shape[0]), 'layout': mode}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':                                            # development: python smart_engine.py <src> <out.wav> <5.1|7.1>
    if len(sys.argv) < 4:
        sys.exit('Usage: smart_engine.py <src> <out.wav> <5.1|7.1>')
    print(make(sys.argv[1], sys.argv[2], sys.argv[3], lambda s, f: print('  %s %.0f%%' % (s, 100 * f), flush=True)))
