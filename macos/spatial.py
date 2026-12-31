"""Spatial (multichannel / Dolby Atmos bed) sidecars: the "HMSA" container (Hi-MD Spatial Audio), its lossless (WavPack) / Opus encoding, and the binaural renderer.

A spatial track on a Hi-MD disc is TWO things: an ordinary stereo downmix track (which the recorder plays by itself) and one hidden file in the
disc's root folder (SPnnnnnn.HMS) that holds every channel of the original mix. The recorder ignores the file; this program plays it.

Container (all numbers little-endian):
    'HMSA' | version u8 (=1) | codec u8 (1 lossless WavPack, 2 Opus) | channels u8 | 0 | sample rate u32 | duration in ms u32 | JSON length u32 | JSON | payload
The JSON holds the channel names in file order (FL FR FC LFE ...), the layout name, the title, the bit rate and the source name. The payload is
a complete .wv (WavPack) file or Ogg Opus file made by the bundled ffmpeg, so playing back is just "ffmpeg -i payload".

Only channel-based mixes are handled (a bed of 5.1 / 7.1 / 5.1.4 / 7.1.4 / 9.1.6 channels). Dolby's object metadata and its encrypted streams are
not touched: a file this program cannot decode with its own ffmpeg is simply refused.

SpatialMixin is mixed into himd_app.Api; the rest is plain functions so they can be tested alone."""
import json
import math
import os
import re
import struct
import subprocess
import threading

try:
    import numpy as np
except Exception:                                   # numpy failed to load: the app still starts, only the level display / binaural play are off
    np = None

from mdm_paths import FFMPEG_EXE

MAGIC = b'HMSA'                                   # what new files start with
OLD_MAGIC = b'HMSP'                               # the first test files were written with this name; they are still read
VERSION = 1
CODEC_LOSSLESS, CODEC_OPUS = 1, 2                     # lossless is WavPack: FLAC cannot hold more than 8 channels, WavPack can hold the 12 of a 7.1.4 mix
CODEC_NAMES = {CODEC_LOSSLESS: 'lossless', CODEC_OPUS: 'opus'}
FFMPEG = FFMPEG_EXE
NOWIN = getattr(subprocess, 'CREATE_NO_WINDOW', 0)

# Channel names in the order ffmpeg (and a WAV file's channel mask) store them.
ORDER = ['FL', 'FR', 'FC', 'LFE', 'BL', 'BR', 'FLC', 'FRC', 'BC', 'SL', 'SR', 'TC', 'TFL', 'TFC', 'TFR', 'TBL', 'TBC', 'TBR', 'WL', 'WR', 'TSL', 'TSR']
LAYOUTS = {                                              # ffmpeg's layout names
    '5.1': 'FL FR FC LFE BL BR', '5.1(side)': 'FL FR FC LFE SL SR', '7.1': 'FL FR FC LFE BL BR SL SR', '5.1.2': 'FL FR FC LFE SL SR TFL TFR',
    '5.1.4': 'FL FR FC LFE SL SR TFL TFR TBL TBR', '7.1.2': 'FL FR FC LFE BL BR SL SR TFL TFR', '7.1.4': 'FL FR FC LFE BL BR SL SR TFL TFR TBL TBR',
    '9.1.4': 'FL FR FC LFE BL BR FLC FRC SL SR TFL TFR TBL TBR', '9.1.6': 'FL FR FC LFE BL BR FLC FRC SL SR TFL TFR TBL TBR TSL TSR',
}
LAYOUTS = {k: v.split() for k, v in LAYOUTS.items()}
DEFAULT_BY_COUNT = {6: '5.1', 8: '7.1', 10: '7.1.2', 12: '7.1.4', 14: '9.1.4', 16: '9.1.6'}      # when a file does not say which layout it is
OPUS_KBPS = {'low': 256, 'medium': 512, 'high': 768}        # total for all channels; ~21 / 43 / 64 kbps per channel for 12 channels
MAX_CHANNELS = 16
SPATIAL_MIN_CHANNELS = 6


class SpatialError(RuntimeError):
    pass


def _run(args, stdin=None, capture=True, timeout=None):
    if not os.path.exists(FFMPEG):
        raise SpatialError('The bundled decoder is missing (%s).' % FFMPEG)
    return subprocess.run([FFMPEG, '-hide_banner'] + args, capture_output=capture, stdin=stdin, timeout=timeout, creationflags=NOWIN)


# ---------------------------------------------------------------------------------------------------------------------------------------
# Looking at a source file
# ---------------------------------------------------------------------------------------------------------------------------------------
def probe(path):
    """{'channels', 'layout' (a name from LAYOUTS or ''), 'rate', 'seconds', 'spatial': True when it has 6+ channels}, or {'error': ...}."""
    try:
        r = _run(['-i', path], timeout=60)
    except (OSError, subprocess.SubprocessError) as exc:
        return {'error': str(exc)}
    text = (r.stderr or b'').decode('utf-8', 'replace')
    m = re.search(r'Stream #\d+:\d+[^:]*: Audio: ([^,]+), (\d+) Hz, ([^,]+)', text)
    if not m:
        return {'error': 'No audio was found in this file.'}
    rate, lay = int(m.group(2)), m.group(3).strip()
    n = _channel_count(lay)
    d = re.search(r'Duration: (\d+):(\d+):(\d+(?:\.\d+)?)', text)
    secs = int(d.group(1)) * 3600 + int(d.group(2)) * 60 + float(d.group(3)) if d else 0.0
    name = lay if lay in LAYOUTS else ''
    if not name and n in DEFAULT_BY_COUNT:
        name = DEFAULT_BY_COUNT[n]
    if lay == '5.1(side)' or lay == '5.1':
        name = '5.1'                                                 # always default to 5.1; 5.1(side) stays selectable in 'choices'
    return {'channels': n, 'layout': name, 'declared': lay in LAYOUTS or lay in ('stereo', 'mono'), 'rate': rate, 'seconds': round(secs, 2),
            'spatial': n >= SPATIAL_MIN_CHANNELS and n <= MAX_CHANNELS, 'codec': m.group(1).split()[0],
            'choices': [k for k, v in LAYOUTS.items() if len(v) == n]}


def _channel_count(lay):
    m = re.match(r'(\d+) channels', lay)
    if m:
        return int(m.group(1))
    if lay in LAYOUTS:
        return len(LAYOUTS[lay])
    if lay == 'mono':
        return 1
    if lay == 'stereo':
        return 2
    m = re.match(r'(\d+)\.(\d)(?:\.(\d+))?', lay)                    # an unlisted "x.y.z" name
    return int(m.group(1)) + int(m.group(2)) + int(m.group(3) or 0) if m else 0


def channel_names(layout):
    if layout not in LAYOUTS:
        raise SpatialError('The channel layout "%s" is not one this program can handle.' % layout)
    return sorted(LAYOUTS[layout], key=ORDER.index)


# ---------------------------------------------------------------------------------------------------------------------------------------
# The container
# ---------------------------------------------------------------------------------------------------------------------------------------
def peek(path):
    """The header of a spatial file (no payload): codec, channels, rate, seconds, names, layout, quality."""
    return unpack(path, want_payload=False)[0]


def pack(payload, codec, names, rate, seconds, meta):
    head = dict(meta or {})
    head['names'] = names
    js = json.dumps(head, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    return MAGIC + struct.pack('<BBBBIII', VERSION, codec, len(names), 0, int(rate), int(round(seconds * 1000)), len(js)) + js + payload


def unpack(data_or_path, want_payload=True):
    """Returns (info dict, payload bytes). info: codec ('lossless'|'opus'), channels, rate, seconds, names, plus whatever the JSON holds."""
    if isinstance(data_or_path, (bytes, bytearray)):
        data = bytes(data_or_path)
    else:
        with open(data_or_path, 'rb') as f:
            data = f.read() if want_payload else f.read(1 << 16)
    if data[:4] not in (MAGIC, OLD_MAGIC) or len(data) < 24:
        raise SpatialError('This is not a spatial audio file.')
    ver, codec, ch, _, rate, ms, jl = struct.unpack('<BBBBIII', data[4:20])
    if ver != VERSION or codec not in CODEC_NAMES:
        raise SpatialError('This spatial file was made by a newer version of the program.')
    head = json.loads(data[20:20 + jl].decode('utf-8'))
    info = dict(head)
    info.update({'codec': CODEC_NAMES[codec], 'channels': ch, 'rate': rate, 'seconds': ms / 1000.0, 'payloadOffset': 20 + jl})
    return info, (data[20 + jl:] if want_payload else b'')


# ---------------------------------------------------------------------------------------------------------------------------------------
# Making one
# ---------------------------------------------------------------------------------------------------------------------------------------
DOWNMIX_L = {'FL': 1.0, 'FC': .707, 'BL': .707, 'SL': .707, 'TFL': .5, 'TBL': .5, 'TSL': .5, 'FLC': .707, 'TC': .35, 'BC': .5, 'LFE': .5, 'WL': .707}
DOWNMIX_R = {'FR': 1.0, 'FC': .707, 'BR': .707, 'SR': .707, 'TFR': .5, 'TBR': .5, 'TSR': .5, 'FRC': .707, 'TC': .35, 'BC': .5, 'LFE': .5, 'WR': .707}


def downmix_filter(names):
    """An ffmpeg pan filter that folds the channels to stereo (heights into the sides and fronts, LFE kept low), scaled so a full mix cannot clip."""
    def side(table):
        terms = [(table[n], i) for i, n in enumerate(names) if n in table]
        norm = 1.0 / max(1.0, sum(c for c, _ in terms) * 0.55)
        return '+'.join('%.4f*c%d' % (c * norm, i) for c, i in terms)
    return 'pan=stereo|c0=%s|c1=%s' % (side(DOWNMIX_L), side(DOWNMIX_R))


UPMIX_MODES = {'5.1': 6, '7.1': 8}


REAR_TARGET_DB = -11.0                                  # automatic: the rear channels sit this far below the front pair (a plain upmix leaves them about 17 dB below on pop / dance mixes; +6 dB, which sounded right, makes 11)
REAR_AUTO_RANGE = (-6.0, 12.0)                          # the automatic boost stays within this many dB


def _channel_rms(path):
    """The RMS level in dB of each channel of a WAV, in order (None for a silent channel)."""
    r = _run(['-nostats', '-i', path, '-vn', '-af', 'astats=metadata=0:reset=0', '-f', 'null', '-'], timeout=3600)
    out, ch = [], None
    for line in (r.stderr or b'').decode('utf-8', 'replace').splitlines():
        if 'Overall' in line:
            break
        m = re.search(r'Channel: (\d+)', line)
        if m:
            ch = int(m.group(1))
            continue
        m = re.search(r'RMS level dB: (\S+)', line)
        if m and ch:
            try:
                v = float(m.group(1))
            except ValueError:
                v = None
            out.append(None if v is None or v != v or v < -120 else v)
            ch = None
    return out


def _pow_mean_db(values):
    vals = [10 ** (v / 10.0) for v in values if v is not None]
    return 10 * math.log10(sum(vals) / len(values)) if vals and len(values) else None


def upmix(src, out, mode='5.1', rear_db='auto'):
    """A PSEUDO surround version of a stereo file: ffmpeg's `surround` upmix (it separates the front, centre and rear sound by how the left and
    right channels relate), the rear channels raised, bass channel 20-140 Hz. Writes the 16-bit multichannel WAV `out`.
    rear_db: a number of dB, or 'auto' = look at THIS track: make the upmix, measure how loud the rear channels came out against the front pair
    and set them to REAR_TARGET_DB below it (within REAR_AUTO_RANGE). Returns {'rear_db', 'gap_db' (auto only: how far below the fronts they were)}.
    It is an estimate of surround, not a real surround recording."""
    if mode not in UPMIX_MODES:
        raise SpatialError('Choose 5.1 or 7.1.')
    names = LAYOUTS[mode]
    rears = [i for i, n in enumerate(names) if n in ('BL', 'BR', 'SL', 'SR')]
    surround = 'surround=chl_out=%s:chl_in=stereo:lfe_low=20:lfe_high=140:angle=90:focus=0.5' % mode

    def pan(db):
        g = 10 ** (db / 20.0)
        return 'pan=%s|' % mode + '|'.join('%s=%s%s' % (n, ('%.4f*' % g) if n in ('BL', 'BR', 'SL', 'SR') else '', n) for n in names)

    def render(src_file, af):
        r = _run(['-y', '-loglevel', 'error', '-i', src_file, '-vn', '-map', '0:a:0', '-map_metadata', '-1', '-af', af, '-c:a', 'pcm_s16le', '-f', 'wav', out + '.tmp'], timeout=3600)
        if r.returncode:
            raise SpatialError('Could not make the surround version: %s' % (r.stderr.decode('utf-8', 'replace').strip()[-300:] or 'unknown error'))
    info = {}
    try:
        if rear_db == 'auto' or rear_db is None:
            render(src, surround)                                          # plain upmix first, to see what this track does
            lv = _channel_rms(out + '.tmp')
            front = _pow_mean_db(lv[0:2]) if len(lv) >= 2 else None
            rear = _pow_mean_db([lv[i] for i in rears]) if len(lv) == len(names) else None
            if front is None:
                db, info = 0.0, {'gap_db': None}
            elif rear is None:                                              # no sound at all in the rear: the most it may get
                db, info = REAR_AUTO_RANGE[1], {'gap_db': None}
            else:
                gap = front - rear
                db, info = max(REAR_AUTO_RANGE[0], min(REAR_AUTO_RANGE[1], gap + REAR_TARGET_DB)), {'gap_db': round(gap, 1)}
            tmp1 = out + '.pass1.wav'
            os.replace(out + '.tmp', tmp1)
            try:
                render(tmp1, pan(db) + ',alimiter=limit=0.98')
            finally:
                try:
                    os.remove(tmp1)
                except OSError:
                    pass
        else:
            db = max(-12.0, min(12.0, float(rear_db)))
            render(src, '%s,%s,alimiter=limit=0.98' % (surround, pan(db)))
        os.replace(out + '.tmp', out)
    finally:
        for f in (out + '.tmp',):
            if os.path.exists(f):
                try:
                    os.remove(f)
                except OSError:
                    pass
    info['rear_db'] = round(db, 1)
    return info


def stereo_copy(src, out):
    """The stereo 16-bit 44.1 kHz WAV the recorder plays, from a stereo file (a plain conversion)."""
    r = _run(['-y', '-loglevel', 'error', '-i', src, '-vn', '-map', '0:a:0', '-map_metadata', '-1', '-ar', '44100', '-ac', '2', '-c:a', 'pcm_s16le', '-f', 'wav', out], timeout=3600)
    if r.returncode:
        raise SpatialError('Could not convert the file: %s' % (r.stderr.decode('utf-8', 'replace').strip()[-300:] or 'unknown error'))


def downmix(src, out, layout, cancel=None):
    """Writes the stereo 16-bit 44.1 kHz WAV `out` (the part of a spatial track the recorder plays) from the multichannel file `src`."""
    names = channel_names(layout)
    r = _run(['-y', '-loglevel', 'error', '-i', src, '-vn', '-map', '0:a:0', '-map_metadata', '-1', '-af', downmix_filter(names), '-ar', '44100',
              '-c:a', 'pcm_s16le', '-f', 'wav', out], timeout=3600)
    if r.returncode:
        raise SpatialError('Could not make the stereo version: %s' % (r.stderr.decode('utf-8', 'replace').strip()[-300:] or 'unknown error'))


SURROUND_FOLD = {                                         # output channel -> {input channel: gain}: floor channels pass, heights are folded in
    'FL': {'FL': 1.0, 'FLC': .707, 'TFL': .707, 'WL': .5}, 'FR': {'FR': 1.0, 'FRC': .707, 'TFR': .707, 'WR': .5},
    'FC': {'FC': 1.0, 'TFC': .707, 'TC': .5}, 'LFE': {'LFE': 1.0},
    'SL': {'SL': 1.0, 'TSL': .707}, 'SR': {'SR': 1.0, 'TSR': .707},
    'BL': {'BL': 1.0, 'TBL': .707, 'BC': .707}, 'BR': {'BR': 1.0, 'TBR': .707, 'BC': .707},
}


CHANNEL_GAINS = {}                                       # channel name -> dB; set by the Channels window, used by the TV mix and the headphone mix (never by "save as a file")


def set_channel_gains(gains):
    """Takes {channel name: dB} (clamped to -24..+12, zero entries dropped). Returns True when it differs from what was set before."""
    new = {}
    for k, v in (gains or {}).items():
        try:
            db = max(-24.0, min(12.0, round(float(v) * 2) / 2.0))
        except (TypeError, ValueError):
            continue
        if db:
            new[str(k)] = db
    changed = new != CHANNEL_GAINS
    CHANNEL_GAINS.clear()
    CHANNEL_GAINS.update(new)
    return changed


def _lin(name):
    return 10.0 ** (CHANNEL_GAINS.get(name, 0.0) / 20.0)


def gain_vector(names):
    """One linear gain per channel in `names`, or None when no channel is changed."""
    if not any(CHANNEL_GAINS.get(n) for n in names):
        return None
    return [_lin(n) for n in names]


def gain_sig():
    """'' when nothing is changed, otherwise a short text that names the setting (part of the names of the files made with it, so they are remade when it changes)."""
    return '' if not CHANNEL_GAINS else '|g:' + ','.join('%s=%g' % kv for kv in sorted(CHANNEL_GAINS.items()))


def surround_filter(names, mode, gains=False):
    """An ffmpeg pan filter that mixes the channels down to a 5.1 or 7.1 bed for a TV (heights folded into the floor channels, since a TV cannot take
    more than 7.1 from an app). Returns (filter, mode actually used, channel count); a source without both side and back pairs can only give 5.1."""
    has = set(names)
    if mode == '7.1' and not ({'SL', 'SR'} <= has and {'BL', 'BR'} <= has):
        mode = '5.1'
    outs = ['FL', 'FR', 'FC', 'LFE', 'BL', 'BR', 'SL', 'SR'] if mode == '7.1' else ['FL', 'FR', 'FC', 'LFE', 'BL', 'BR']
    terms = []
    for o in outs:
        src = dict(SURROUND_FOLD[o])
        if mode == '5.1' and o in ('BL', 'BR'):                # the side and back channels share the two rear speakers
            src.update(SURROUND_FOLD['SL' if o == 'BL' else 'SR'])
        pairs = [(g, names.index(n)) for n, g in src.items() if n in has]
        if not pairs:
            terms.append('%s=0*c0' % o)
            continue
        norm = 1.0 / max(1.0, 0.75 * sum(g for g, _ in pairs))
        terms.append('%s=%s' % (o, '+'.join('%.4f*c%d' % (g * norm * (_lin(names[i]) if gains else 1.0), i) for g, i in pairs)))
    return 'pan=%s|%s' % (mode, '|'.join(terms)), mode, len(outs)


def unpack_audio(hms_path, out_path):
    """Writes the audio inside a spatial file (an Ogg Opus or WavPack file) to out_path, for ffmpeg to read. Returns the file's info dict."""
    info, payload = unpack(hms_path)
    with open(out_path, 'wb') as f:
        f.write(payload)
    return info


def levels(hms_path, hz=20, cancel=None):
    """How loud each channel of a spatial file is, `hz` times a second (for the "Surround channels" display). The audio is decoded here at a low sample rate (the levels need no
    detail) and the RMS level of every channel in every 1/hz second is measured. Returns {'names', 'hz', 'frames', 'seconds', 'data'}: data is `frames` x channels bytes,
    row by row, each byte the level 0..255 on a -60 dB .. 0 dB scale. Nothing is written except a temporary copy of the audio, which is removed."""
    if np is None:
        raise SpatialError('The surround display needs numpy, which could not be loaded on this computer.')
    info = peek(hms_path)
    names, n = info['names'], info['channels']
    ext = '.opus' if info['codec'] == 'opus' else '.wv'
    tmp = hms_path + '.lvl' + ext
    unpack_audio(hms_path, tmp)
    rate = 12000
    win = max(1, rate // hz)
    out = bytearray()
    try:
        p = subprocess.Popen([FFMPEG, '-hide_banner', '-loglevel', 'error', '-i', tmp, '-vn', '-f', 'f32le', '-acodec', 'pcm_f32le', '-ar', str(rate), '-ac', str(n), 'pipe:1'],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=NOWIN)
        try:
            carry = b''
            row = win * n * 4
            while True:
                if cancel is not None and cancel.is_set():
                    raise SpatialError('Cancelled.')
                raw = p.stdout.read(row * 100)
                if not raw:
                    break
                raw = carry + raw
                whole = len(raw) // row * row
                carry = raw[whole:]
                if whole:
                    x = np.frombuffer(raw[:whole], dtype='<f4').reshape(-1, win, n)
                    rms = np.sqrt((x.astype(np.float64) ** 2).mean(axis=1))
                    db = 20.0 * np.log10(rms + 1e-9)
                    out += np.clip((db + 60.0) / 60.0 * 255.0, 0, 255).astype(np.uint8).tobytes()
            if len(carry) >= row // 2:                                      # the last, shorter window
                x = np.frombuffer(carry[:len(carry) // (4 * n) * 4 * n], dtype='<f4').reshape(-1, n)
                rms = np.sqrt((x.astype(np.float64) ** 2).mean(axis=0))
                out += np.clip((20.0 * np.log10(rms + 1e-9) + 60.0) / 60.0 * 255.0, 0, 255).astype(np.uint8).tobytes()
        finally:
            try:
                p.kill()
            except OSError:
                pass
            p.wait()
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
    return {'names': list(names), 'hz': hz, 'frames': len(out) // n, 'seconds': info['seconds'], 'data': bytes(out)}


def encode(src, out, codec='opus', quality='medium', layout='', title='', progress=None, cancel=None):
    """Writes the spatial container `out` from the multichannel file `src`. codec 'lossless' | 'opus'; quality 'low' | 'medium' | 'high' (Opus only).
    Returns {'bytes', 'seconds', 'channels', 'layout', 'codec'}."""
    info = probe(src)
    if 'error' in info:
        raise SpatialError(info['error'])
    if not info['spatial']:
        raise SpatialError('This file has %d channel(s); spatial audio needs 6 to %d (5.1, 7.1, 5.1.4, 7.1.4, ...).' % (info['channels'], MAX_CHANNELS))
    layout = layout or info['layout']
    names = channel_names(layout)
    if len(names) != info['channels']:
        raise SpatialError('The layout %s has %d channels but the file has %d.' % (layout, len(names), info['channels']))
    codec = 'lossless' if codec in ('lossless', 'flac', 'wavpack') else 'opus'
    tmp = out + '.part'
    rate = 48000 if codec == 'opus' else (info['rate'] if info['rate'] in (44100, 48000, 88200, 96000) else 48000)
    args = ['-y', '-loglevel', 'error', '-i', src, '-vn', '-map', '0:a:0', '-map_metadata', '-1', '-ar', str(rate)]
    if codec == 'lossless':
        args += ['-c:a', 'wavpack', '-compression_level', '3', '-f', 'wv']
        kbps = 0
    else:
        kbps = OPUS_KBPS.get(quality, OPUS_KBPS['medium']) * len(names) // 12
        args += ['-c:a', 'libopus', '-b:a', '%dk' % kbps, '-vbr', 'on', '-application', 'audio', '-mapping_family', '255', '-f', 'opus']
    args += [tmp]
    try:
        p = subprocess.Popen([FFMPEG, '-hide_banner'] + args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=NOWIN)
        err = []
        t = threading.Thread(target=lambda: err.append(p.stderr.read()), daemon=True)
        t.start()
        while p.poll() is None:
            if cancel is not None and cancel.is_set():
                p.kill()
                raise SpatialError('Cancelled.')
            try:
                p.wait(0.3)
            except subprocess.TimeoutExpired:
                pass
        t.join(2)
        if p.returncode:
            msg = (err[0] if err else b'').decode('utf-8', 'replace').strip()[-300:] or 'unknown error'
            if codec == 'opus' and ("Unrecognized option 'vbr'" in msg or 'libopus' in msg):
                raise SpatialError('This copy of the app has no Opus encoder built in. Choose "Lossless" for the spatial audio instead, or update to a newer build.')
            raise SpatialError('Could not encode the spatial audio: %s' % msg)
        with open(tmp, 'rb') as f:
            payload = f.read()
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
    data = pack(payload, CODEC_OPUS if codec == 'opus' else CODEC_LOSSLESS, names, rate, info['seconds'],
                {'layout': layout, 'title': title, 'kbps': kbps, 'quality': quality if codec == 'opus' else 'lossless', 'source': os.path.basename(src)})
    with open(out, 'wb') as f:
        f.write(data)
    return {'bytes': len(data), 'seconds': info['seconds'], 'channels': len(names), 'layout': layout, 'codec': codec}


def cut(src_hms, out_hms, start, duration=None, title=''):
    """Writes a new spatial file holding the part of `src_hms` from `start` seconds for `duration` seconds (None: to the end), for Split.
    Lossless (WavPack) parts are cut sample-exactly and stay lossless. Opus parts are cut on the 20 ms packet boundaries WITHOUT re-encoding, so there is no
    second generation of quality loss (the first 80 ms of a part may sound very slightly different because the decoder has no earlier packets to start from).
    Returns {'bytes', 'seconds', 'channels', 'layout', 'codec', 'quality'}."""
    info, payload = unpack(src_hms)
    ext = '.opus' if info['codec'] == 'opus' else '.wv'
    audio, tmp = out_hms + '.src' + ext, out_hms + '.cut' + ext
    try:
        with open(audio, 'wb') as f:
            f.write(payload)
        total = float(info['seconds'])
        dur = float(duration) if duration is not None and start + float(duration) < total - 0.05 else max(0.1, total - start)
        if info['codec'] == 'opus':                                 # -ss AFTER -i: read from the start and drop packets before `start`, so the cut is exact to 20 ms
            args = ['-y', '-loglevel', 'error', '-i', audio, '-ss', '%.3f' % start, '-t', '%.3f' % dur, '-vn', '-map', '0:a:0', '-map_metadata', '-1', '-c:a', 'copy', '-f', 'opus']
        else:
            args = ['-y', '-loglevel', 'error', '-ss', '%.3f' % start, '-i', audio, '-t', '%.3f' % dur, '-vn', '-map', '0:a:0', '-map_metadata', '-1',
                    '-c:a', 'wavpack', '-compression_level', '3', '-f', 'wv']
        r = _run(args + [tmp], timeout=3600)
        if r.returncode or not os.path.exists(tmp):
            raise SpatialError('Could not cut the spatial audio: %s' % ((r.stderr or b'').decode('utf-8', 'replace').strip()[-300:] or 'unknown error'))
        with open(tmp, 'rb') as f:
            part = f.read()
        meta = {k: info[k] for k in ('layout', 'kbps', 'quality') if k in info}
        meta['title'] = title or info.get('title', '')
        meta['source'] = info.get('source', '')
        data = pack(part, CODEC_OPUS if info['codec'] == 'opus' else CODEC_LOSSLESS, info['names'], info['rate'], dur, meta)
        with open(out_hms, 'wb') as f:
            f.write(data)
        return {'bytes': len(data), 'seconds': dur, 'channels': info['channels'], 'layout': info.get('layout', ''), 'codec': info['codec'], 'quality': info.get('quality', '')}
    finally:
        for p in (audio, tmp):
            try:
                os.remove(p)
            except OSError:
                pass


def estimate_bytes(seconds, channels, codec, quality='medium'):
    """A rough size of the spatial file, for the "does it fit" line."""
    if codec != 'opus':
        return int(seconds * channels * 48000 * 2 * 0.55)           # about 55 % of 16-bit PCM
    return int(seconds * OPUS_KBPS.get(quality, 512) * 1000 / 8 * channels / 12)


# ---------------------------------------------------------------------------------------------------------------------------------------
# Binaural rendering: every channel is placed at its speaker position round the listener's head and filtered for the two ears (a spherical-head
# model: the delay between the ears, the head's shadow for the far ear, a little shelf for sounds from behind and a lift for sounds from above).
# It is an approximation, not a measured head response, and it is made for headphones.
# ---------------------------------------------------------------------------------------------------------------------------------------
POSITIONS = {'FL': (30, 0), 'FR': (-30, 0), 'FC': (0, 0), 'FLC': (15, 0), 'FRC': (-15, 0), 'SL': (90, 0), 'SR': (-90, 0), 'BC': (180, 0),
             'TC': (0, 90), 'TFL': (45, 45), 'TFR': (-45, 45), 'TFC': (0, 45), 'TBL': (135, 45), 'TBR': (-135, 45), 'TBC': (180, 45),
             'TSL': (90, 45), 'TSR': (-90, 45), 'WL': (60, 0), 'WR': (-60, 0)}
HEAD_RADIUS, SOUND_SPEED = 0.0875, 343.0


def _ear_filters(names, rate, nfft):
    """For each channel the two complex responses (left ear, right ear) on the rfft grid of `nfft` points, and a gain."""
    f = np.fft.rfftfreq(nfft, 1.0 / rate)
    w = 2 * np.pi * f
    w0 = SOUND_SPEED / HEAD_RADIUS
    out = []
    has_side = 'SL' in names
    for n in names:
        if n == 'LFE':
            lp = 1.0 / np.sqrt(1.0 + (f / 120.0) ** 4)                # a low-pass at 120 Hz, the same in both ears
            h = lp.astype(np.complex128) * 0.7
            out.append((h, h))
            continue
        az, el = POSITIONS.get(n, (0, 0))
        if n in ('BL', 'BR'):
            az = (150 if has_side else 110) * (1 if n == 'BL' else -1)
        a, e = math.radians(az), math.radians(el)
        x, y = math.cos(e) * math.cos(a), math.cos(e) * math.sin(a)                          # x forward, y left
        resp = []
        for side in (1.0, -1.0):                                                            # the left ear sits at +y, the right at -y
            toward = side * y                                                               # > 0: the sound is on this ear's side of the head
            axis = (math.cos(math.radians(100)), side * math.sin(math.radians(100)), 0.0)  # the ear's own axis, a little behind the middle
            theta = math.acos(max(-1.0, min(1.0, x * axis[0] + y * axis[1])))             # the angle between the sound's direction and that axis
            delay = 0.0
            if toward < 0:                                                                  # the far ear hears it later (Woodworth's spherical head)
                lat = math.asin(min(1.0, -toward))
                delay = HEAD_RADIUS / SOUND_SPEED * (lat + math.sin(lat))
            alpha = 1.05 + 0.95 * math.cos(theta / math.radians(150) * math.pi)          # Brown & Duda's head shadow: 2 on the near side, 0.1 far behind the head
            shadow = (1.0 + 1j * alpha * w / (2 * w0)) / (1.0 + 1j * w / (2 * w0))
            g = shadow * np.exp(-1j * w * delay)
            if abs(az) > 90:                                                                # behind: the ear flap takes off some top
                g = g * (1.0 / (1.0 + (f / 9000.0) ** 2)) ** (0.25 * (abs(az) - 90) / 90.0)
            if el > 0:                                                                       # above: a lift around 7 kHz
                g = g * (1.0 + 0.5 * math.sin(e) * np.exp(-((np.log2(np.maximum(f, 1.0) / 7000.0)) ** 2) / 0.5))
            resp.append(g)
        out.append((resp[0], resp[1]))
    return out


def render_speakers(src_hms, out_wav, speakers):
    """The spatial file as a 16-bit multichannel WAV for surround speakers on this computer (5.1, or 7.1 when there are 8 speakers and the source has
    side and back pairs). Returns {'channels', 'mode'}."""
    info, payload = unpack(src_hms)
    want = '7.1' if speakers >= 8 else '5.1'
    filt, mode, count = surround_filter(info['names'], want, gains=True)
    tmp_in = out_wav + '.in' + ('.opus' if info['codec'] == 'opus' else '.wv')
    with open(tmp_in, 'wb') as f:
        f.write(payload)
    try:
        r = subprocess.run([FFMPEG, '-hide_banner', '-loglevel', 'error', '-y', '-i', tmp_in, '-vn', '-af', filt, '-c:a', 'pcm_s16le', '-f', 'wav', out_wav],
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=NOWIN)
        if r.returncode:
            raise SpatialError('The surround sound could not be made: %s' % r.stderr.decode('utf-8', 'replace').strip()[-200:])
    finally:
        try:
            os.remove(tmp_in)
        except OSError:
            pass
    return {'channels': count, 'mode': mode}


def render_binaural(src_hms, out_wav, progress=None, cancel=None, gain=0.55):
    """Decodes the spatial file and writes a stereo 16-bit WAV for headphones. Returns {'seconds'}. Streams in blocks, so long files are fine."""
    if np is None:
        raise SpatialError('Binaural playback needs numpy, which could not be loaded on this computer.')
    info, payload = unpack(src_hms)
    names, n, rate = info['names'], info['channels'], info['rate']
    ext = '.opus' if info['codec'] == 'opus' else '.wv'
    tmp_in = out_wav + '.in' + ext
    with open(tmp_in, 'wb') as f:
        f.write(payload)
    gv = gain_vector(names)
    gvec = np.array(gv, dtype=np.float64) if gv else None
    nfft = 1 << 16
    block = nfft - 4096
    filt = _ear_filters(names, rate, nfft)
    tail_l = np.zeros(nfft, dtype=np.float64)
    tail_r = np.zeros(nfft, dtype=np.float64)
    total = 0
    p = subprocess.Popen([FFMPEG, '-hide_banner', '-loglevel', 'error', '-i', tmp_in, '-vn', '-f', 'f32le', '-acodec', 'pcm_f32le', '-ac', str(n), 'pipe:1'],
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=NOWIN)
    try:
        with open(out_wav, 'wb') as w:
            w.write(b'\0' * 44)
            want = block * n * 4
            while True:
                if cancel is not None and cancel.is_set():
                    raise SpatialError('Cancelled.')
                raw = p.stdout.read(want)
                while len(raw) < want:
                    more = p.stdout.read(want - len(raw))
                    if not more:
                        break
                    raw += more
                if not raw:
                    break
                frames = len(raw) // (n * 4)
                x = np.frombuffer(raw[:frames * n * 4], dtype='<f4').reshape(frames, n).astype(np.float64)
                if gvec is not None:
                    x = x * gvec
                yl = np.zeros(nfft // 2 + 1, dtype=np.complex128)
                yr = np.zeros(nfft // 2 + 1, dtype=np.complex128)
                for c in range(n):
                    X = np.fft.rfft(x[:, c], nfft)
                    yl += X * filt[c][0]
                    yr += X * filt[c][1]
                bl, br = np.fft.irfft(yl, nfft) + tail_l, np.fft.irfft(yr, nfft) + tail_r
                tail_l = np.concatenate([bl[frames:], np.zeros(frames)])[:nfft]
                tail_r = np.concatenate([br[frames:], np.zeros(frames)])[:nfft]
                st = np.stack([bl[:frames], br[:frames]], axis=1) * gain
                st = np.tanh(st * 0.9) / 0.9 if np.abs(st).max() > 0.8 else st                # a soft limiter only when it would otherwise clip
                w.write((np.clip(st, -1, 1) * 32767).astype('<i2').tobytes())
                total += frames
                if progress:
                    progress(total / float(rate))
                if frames < block:
                    break
            tail = np.stack([tail_l[:2048], tail_r[:2048]], axis=1) * gain
            w.write((np.clip(tail, -1, 1) * 32767).astype('<i2').tobytes())
            total += 2048
            data_len = total * 4
            w.seek(0)
            w.write(b'RIFF' + struct.pack('<I', 36 + data_len) + b'WAVEfmt ' + struct.pack('<IHHIIHH', 16, 1, 2, rate, rate * 4, 4, 16) + b'data' + struct.pack('<I', data_len))
    finally:
        try:
            p.kill()
        except OSError:
            pass
        try:
            os.remove(tmp_in)
        except OSError:
            pass
    return {'seconds': total / float(rate), 'rate': rate}
