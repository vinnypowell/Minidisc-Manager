"""The waveform in a track's window (click the track's slice on the disc picture). TrackWaveMixin is mixed into himd_app.Api.

Reads the track from the disc into a temporary folder, measures it and deletes it again: nothing is kept and nothing on the disc changes.
Progress goes through the same messages as the split editor (onEditProgress), and edit_cancel stops it."""
import array
import os
import shutil
import subprocess
import sys
import tempfile

from mdm_common import wav_data_bytes


class TrackWaveMixin:
    def play_peaks(self, url, seconds=0, start=0, buckets=700):
        """The narrow waveform under the Visualiser: the loudest point in each slice of the track that plays on this PC. `url` is the address
        play_prepare gave. `seconds` is the track's length: while the track is still being read from the disc, the part read so far is drawn
        and the rest is flat ({peaks, partial: True}). `start`: where the track begins inside the file, when one file holds several tracks (an album video). Returns {peaks: [0..1]}, {pending: True} when nothing can be drawn yet, or {error}.
        Reads the PC's temporary copy only (decoded at 4 kHz mono; nothing is kept)."""
        name = str(url or '').split('?')[0].rstrip('/').rsplit('/', 1)[-1]
        st = self._streams.get(name)
        if st is None:
            return {'error': 'That track is no longer playing.'}
        if st.get('failed') or st.get('cancelled'):
            return {'error': 'The track could not be read.'}
        path = st.get('path')
        try:
            seconds, start = float(seconds or 0), max(0.0, float(start or 0))
        except (TypeError, ValueError):
            seconds, start = 0, 0.0
        done = bool(st.get('done'))
        if not path or not os.path.isfile(path) or (not done and (seconds <= 0 or os.path.getsize(path) < 200000)):
            return {'pending': True}
        cache = getattr(self, '_wave_cache', None)
        if cache is None:
            cache = self._wave_cache = {}
        key = (name, os.path.getsize(path), start, seconds)
        if done and key in cache:
            return {'peaks': cache[key]}
        exe = getattr(sys.modules.get('save_pc'), 'FFMPEG_EXE', None) or os.path.join(os.path.dirname(os.path.abspath(__file__)), 'runtime', 'ffmpeg.exe')
        if not os.path.exists(exe):
            return {'error': 'The bundled decoder is missing.'}
        try:
            r = subprocess.run([exe, '-hide_banner', '-loglevel', 'error'] + (['-ss', '%.2f' % start] if start > 0 else []) + ['-i', path] + (['-t', '%.2f' % seconds] if seconds > 0 else []) + ['-vn', '-ac', '1', '-ar', '4000', '-f', 's16le', 'pipe:1'],
                               capture_output=True, timeout=180, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        except (OSError, subprocess.SubprocessError) as exc:
            return {'error': str(exc)}
        a = array.array('h')
        a.frombytes(r.stdout[:len(r.stdout) // 2 * 2])
        if not a:
            return {'pending': True} if not done else {'error': 'No sound could be read.'}
        buckets = max(50, min(2000, int(buckets)))
        per = (seconds * 4000.0 if not done and seconds > 0 else float(len(a))) / buckets
        out = []
        for i in range(buckets):
            s0, s1 = int(i * per), max(int(i * per) + 1, int((i + 1) * per))
            out.append(max(map(abs, a[s0:s1])) if s0 < len(a) else 0)
        top = max(out) or 1
        peaks = [round(v / top, 3) for v in out]
        if not done:
            return {'peaks': peaks, 'partial': True}
        if len(cache) > 6:
            cache.clear()
        cache[key] = peaks
        return {'peaks': peaks}

    def track_wave(self, index, number, use_exploit=False):
        """Returns {peaks: [0..1], exploitUsed} for one track, or {error} / {cancelled}. `use_exploit`: the firmware-patch download, for a
        standard disc in a recorder that cannot send audio back by itself."""
        netmd = self._is_netmd(index)
        t = next((x for x in self._tracks if x['number'] == int(number)), None)
        if t is None:
            return {'error': 'That track is no longer on the disc. Reload it.'}
        how = self._netmd_can_read(index, t, bool(use_exploit)) if netmd else 'himd'
        if how is None:
            return {'error': 'This recorder cannot send audio back, and the app has no saved copy of this track, so its waveform cannot be drawn.'}
        label = t['title'] if t['title'] != '(untitled)' else 'Track %d' % t['number']
        self._edit_cancel = False
        tmp = tempfile.mkdtemp(prefix='mdm-wave-')
        try:
            if shutil.disk_usage(tmp).free < t['seconds'] * 176400 * 2.2 + 50 * 1000 * 1000:
                return {'error': 'There is not enough free space on this PC’s temporary drive to hold the track.'}
            self._edit_tell(phase='reading', n=0, count=1, name=label, done=0, total=0)
            if netmd:
                self._fresh, self._kept = False, False
                try:
                    wav, err = self._netmd_read_wav(index, t, tmp, bool(use_exploit), 0, 1)
                finally:
                    self._release_devices()
                if err:
                    return {'cancelled': True} if err == 'cancelled' else {'error': err}
            else:
                src = os.path.join(tmp, 'read.mp3' if t['codec'] == 'MP3' else 'read.wav')
                with self._lock:
                    res = self._run_helper('dump', {'index': t['number'] - 1, 'out': src, 'exact': True}, lambda m: self._edit_tell(
                        phase='reading', n=0, count=1, name=label, done=m.get('done', 0), total=m.get('total', 0)) if m.get('event') == 'progress' else None)
                if self._edit_cancel:
                    return {'cancelled': True}
                if 'error' in res:
                    return {'error': 'Reading “%s” from the disc failed: %s' % (label, res['error'])}
                wav = os.path.join(tmp, 'wave.wav')
                self._ffmpeg(['-i', src, '-vn', '-ar', '44100', '-ac', '2', '-c:a', 'pcm_s16le', '-map_metadata', '-1', '-fflags', '+bitexact', '-flags:a', '+bitexact', wav])
            peaks, _top = self._peaks(wav, wav_data_bytes(wav))
            return {'peaks': peaks, 'exploitUsed': how == 'patch'}
        except (RuntimeError, OSError) as exc:
            return {'error': str(exc)}
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
