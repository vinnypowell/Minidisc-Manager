"""The waveform in a track's window (click the track's slice on the disc picture). TrackWaveMixin is mixed into himd_app.Api.

Reads the track from the disc into a temporary folder, measures it and deletes it again: nothing is kept and nothing on the disc changes.
Progress goes through the same messages as the split editor (onEditProgress), and edit_cancel stops it."""
import os
import shutil
import tempfile

from mdm_common import wav_data_bytes


class TrackWaveMixin:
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
