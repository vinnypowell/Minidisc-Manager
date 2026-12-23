"""The few parts of MiniDisc Manager's spatial.py that smart_engine.py uses (copied unchanged)."""
import math
import os
import re
import subprocess
import sys

HERE = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
FFMPEG = os.path.join(HERE, 'runtime', 'ffmpeg.exe')
if not os.path.exists(FFMPEG):                       # running from source
    FFMPEG = os.path.join(HERE, '..', 'HiMD-Manager', 'runtime', 'ffmpeg.exe')
NOWIN = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
LAYOUTS = {                                              # ffmpeg's layout names
    '5.1': 'FL FR FC LFE BL BR', '5.1(side)': 'FL FR FC LFE SL SR', '7.1': 'FL FR FC LFE BL BR SL SR', '5.1.2': 'FL FR FC LFE SL SR TFL TFR',
    '5.1.4': 'FL FR FC LFE SL SR TFL TFR TBL TBR', '7.1.2': 'FL FR FC LFE BL BR SL SR TFL TFR', '7.1.4': 'FL FR FC LFE BL BR SL SR TFL TFR TBL TBR',
    '9.1.4': 'FL FR FC LFE BL BR FLC FRC SL SR TFL TFR TBL TBR', '9.1.6': 'FL FR FC LFE BL BR FLC FRC SL SR TFL TFR TBL TBR TSL TSR',
}
LAYOUTS = {k: v.split() for k, v in LAYOUTS.items()}


UPMIX_MODES = {'5.1': 6, '7.1': 8}
REAR_TARGET_DB = -11.0                                  # automatic: the rear channels sit this far below the front pair (a plain upmix leaves them about 17 dB below on pop / dance mixes; +6 dB, which sounded right, makes 11)
REAR_AUTO_RANGE = (-6.0, 12.0)                          # the automatic boost stays within this many dB


class SpatialError(RuntimeError):
    pass


def _run(args, stdin=None, capture=True, timeout=None):
    if not os.path.exists(FFMPEG):
        raise SpatialError('The bundled decoder is missing (%s).' % FFMPEG)
    return subprocess.run([FFMPEG, '-hide_banner'] + args, capture_output=capture, stdin=stdin, timeout=timeout, creationflags=NOWIN)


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


