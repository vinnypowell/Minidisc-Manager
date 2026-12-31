"""Re-encoding one track that is already on a disc into another recording format, in its own place. ReencodeMixin is mixed into himd_app.Api
(the page calls these methods on it). Its spatial version, if it has one, stays on the disc and stays linked to it:
on a Hi-MD disc the line in SPATIAL.JSN is pointed at the new track (the spatial file itself is not rewritten); on a standard disc the data
track is matched by title and length, which do not change, so it is left alone.

Steps (the page calls them in this order):
  1. reencode_plan: reads the track list only. Says what the audio can be made from.
  2. reencode_prepare: gets the audio onto this PC (the disc's own track, or a file the user chose). Writes nothing to the disc.
  3. reencode_run: WRITES TO THE DISC. The new track is written next to the old one, checked, moved into its place, and only then is the old
     one deleted. When there is not room for both, the old one is deleted first and the copy on this PC is kept until the new one is there."""
import os
import shutil
import time

import himd_disc
from mdm_paths import COPIES_DIR, NETMD_HELPER, RESCUE_DIR

RE_STAGE = os.path.join(os.path.dirname(RESCUE_DIR), 'reencode')
RE_HIMD = {'pcm': 180000, 'mp3': 0, 'lp2': 17000, 'lp4': 8500, 'hisp': 32000, 'hilp': 8000, 'hi48': 6000, 'at3p': 44000}      # bytes of disc a second ('mp3': from the bit rate)
RE_HIMD_CODEC = {'pcm': 'PCM', 'mp3': 'MP3', 'lp2': 'AT3', 'lp4': 'AT3', 'hisp': 'A3+', 'hilp': 'A3+', 'hi48': 'A3+', 'at3p': 'A3+'}
RE_SP_RATIO = {'sp': 1, 'lp2': 2, 'lp4': 4}


class ReencodeMixin:
    _re_job = None

    def _re_load(self, index):
        """The disc read again; a recorder can stay busy for a moment after a write."""
        res = {'error': 'Could not read the disc.'}
        for attempt in range(4):
            if attempt:
                time.sleep(2.5)
            res = self.load(index)
            if 'error' not in res and res.get('disc'):
                return res
        return {'error': res.get('error') or res.get('discMessage') or 'Could not read the disc.'}

    def _re_netmd_list(self):
        with self._lock:
            ls = self._run_helper('list', {}, helper=NETMD_HELPER)
        if 'error' in ls:
            return None, ls['error']
        return ls['result'], ''

    # -- before anything is written ------------------------------------------------------------------------------------
    def reencode_plan(self, index, number):
        """Reads only."""
        try:
            index, number = int(index), int(number)
            self._devices[index]
        except (IndexError, TypeError, ValueError):
            return {'error': 'That recorder is no longer connected. Press rescan.'}
        t = next((x for x in (self._tracks or []) if x['number'] == number), None)
        if not t:
            return {'error': 'That track is no longer on the disc. Reload it.'}
        netmd = self._is_netmd(index)
        out = {'netmd': netmd, 'spatial': bool(t.get('spatial')), 'source': 'disc'}
        if netmd:
            listed, err = self._re_netmd_list()
            if err:
                return {'error': err}
            if listed.get('writeProtected'):
                return {'error': 'The disc is write-protected. Slide its tab so the small hole is closed, reload the disc and try again.'}
            if any(g.get('title') for g in listed.get('groups', [])):
                return {'error': 'This disc has named track groups. Re-encoding needs to move tracks, which this app cannot do on a grouped standard disc yet.'}
            if self._find_copy(t['title'], t['seconds'], codec=t['codec']):
                out['source'] = 'copy'
            elif self._can_fetch(index):
                out['source'] = 'direct'
            elif self._exploit_possible(index):
                out['source'] = 'patch'
            else:
                out['source'] = None
        return out

    def reencode_pick(self):
        import webview
        kind = getattr(getattr(webview, 'FileDialog', None), 'OPEN', None) or webview.OPEN_DIALOG
        paths = self._window.create_file_dialog(kind, allow_multiple=False, file_types=('Audio files (*.wav;*.flac;*.mp3;*.m4a;*.ogg;*.opus;*.aac;*.wma;*.oma;*.aif;*.aiff)', 'All files (*.*)'))
        if not paths:
            return {'cancelled': True}
        path = list(paths)[0]
        try:
            seconds = self._probe_seconds(path)
        except Exception:
            return {'error': 'That file could not be read as audio.'}
        if not seconds:
            return {'error': 'That file holds no audio this app can read.'}
        return {'path': path, 'name': os.path.basename(path), 'seconds': seconds, 'bytes': os.path.getsize(path), 'mp3': path.lower().endswith('.mp3')}

    def reencode_discard(self):
        self._re_job = None
        shutil.rmtree(RE_STAGE, ignore_errors=True)
        return {'ok': True}

    def reencode_prepare(self, index, number, path='', use_exploit=False):
        """Gets the audio the new track will be made from. WRITES NOTHING TO THE DISC."""
        plan = self.reencode_plan(index, number)
        if 'error' in plan:
            return plan
        index = int(index)
        t = next(x for x in self._tracks if x['number'] == int(number))
        self.reencode_discard()
        used = False
        if path:
            if not os.path.isfile(path):
                return {'error': 'That file is no longer there.'}
            seconds = self._probe_seconds(path)
            allow = 2 if plan['netmd'] else 4
            if abs(seconds - t['seconds']) > allow:
                return {'error': 'That file is %d:%02d long but the track is %d:%02d. It has to be the same recording as the track.' % (
                    seconds // 60, seconds % 60, t['seconds'] // 60, t['seconds'] % 60)}
            src = path
        else:
            if plan['source'] is None:
                return {'error': 'This recorder cannot send audio back, and the app has no saved copy of this track. Choose the file on this PC instead.'}
            if plan['source'] == 'patch' and not use_exploit:
                return {'error': 'This track can only be read with the patch download. Tick the box to allow it.'}
            os.makedirs(RE_STAGE, exist_ok=True)
            saved = self.save_tracks(index, [t['number']], RE_STAGE, 'wav', False, 'v0', bool(use_exploit))
            if saved.get('error') or saved.get('failed') or saved.get('cancelled') or not saved.get('saved'):
                self.reencode_discard()
                if saved.get('cancelled'):
                    return {'cancelled': True}
                return {'error': 'The track could not be read from the disc: %s Nothing was changed.' % (saved.get('error') or (saved.get('failed') or [{}])[0].get('error') or '')}
            src = saved['saved'][0]['file']
            used = bool(saved.get('exploitUsed'))
            try:
                heard = self._probe_seconds(src)
            except RuntimeError:
                heard = 0
            if abs(heard - t['seconds']) > 3:
                self.reencode_discard()
                return {'error': 'The track was read as %d s of audio but the disc says %d s. Nothing was changed.' % (round(heard), t['seconds'])}
        self._re_job = {'netmd': plan['netmd'], 'number': t['number'], 'title': t['title'], 'seconds': t['seconds'], 'codec': t['codec'],
                        'src': src, 'fromDisc': not path}
        return {'ok': True, 'exploitUsed': used}

    # -- writing -------------------------------------------------------------------------------------------------------
    def _re_rescue(self, job):
        """The old track is gone and the new one is not there: keep the audio where nothing sweeps it. Returns where it is."""
        if not job['fromDisc']:
            return job['src']
        dest = os.path.join(RESCUE_DIR, 're-encode-' + time.strftime('%Y%m%d-%H%M%S'))
        try:
            os.makedirs(dest, exist_ok=True)
            return shutil.move(job['src'], os.path.join(dest, os.path.basename(job['src'])))
        except OSError:
            return job['src']

    def reencode_run(self, index, fmt, mp3_kbps=192):
        """WRITES TO THE DISC. Returns {ok, number, note} or {error}."""
        job = self._re_job
        if not job or not os.path.isfile(job['src']):
            return {'error': 'There is nothing prepared. Start again.'}
        index = int(index)
        if self._is_netmd(index) != job['netmd']:
            return {'error': 'The disc in the recorder changed. Nothing was changed; start again.'}
        keep = False
        try:
            res = self._re_netmd(index, job, fmt) if job['netmd'] else self._re_himd(index, job, fmt, mp3_kbps)
            keep = bool(res.get('keepStage'))
            return res
        except Exception as exc:
            self.log('re-encode failed: %s: %s' % (type(exc).__name__, exc))
            keep = True
            return {'error': 'Re-encoding stopped: %s. Reload the disc and check the track list. The audio is still in %s.' % (exc, job['src'])}
        finally:
            self._re_job = None
            self._release_devices()
            if not keep:
                shutil.rmtree(RE_STAGE, ignore_errors=True)

    def _re_himd(self, index, job, fmt, mp3_kbps):
        if fmt not in RE_HIMD:
            return {'error': 'Choose a format.'}
        kbps = int(mp3_kbps) if int(mp3_kbps) in (128, 192, 256, 320) else 192
        loaded = self._re_load(index)
        if 'error' in loaded:
            return loaded
        n, count = job['number'], len(self._tracks)
        t = next((x for x in self._tracks if x['number'] == n), None)
        if not t or t['title'] != job['title'] or t['seconds'] != job['seconds'] or t['codec'] != job['codec']:
            return {'error': 'The disc has changed since the list was shown. Nothing was written.'}
        free, freed = loaded['disc']['free'], t['blocks'] * 16384
        if fmt == 'mp3' and job['src'].lower().endswith('.mp3'):
            need = os.path.getsize(job['src']) * 1.03 + 65536                    # an MP3 file goes on as it is
        else:
            need = t['seconds'] * (RE_HIMD[fmt] or kbps * 125 * 1.03) + 65536
        beside = need < free * 0.97
        if not beside and need >= (free + freed) * 0.97:
            return {'error': 'There is not enough room on the disc for this track in that format, even without the old one. Nothing was changed.'}

        groups = {}                                                            # as they are now: put back exactly at the end
        for x in self._tracks:
            if x.get('groupIndex'):
                g = groups.setdefault(x['groupIndex'], [x['number'], x['number'], x.get('groupTitle') or ''])
                g[1] = x['number']
        groups = sorted(tuple(g) for g in groups.values())
        stamp = self._re_record(index, n)                                      # when the old track was added
        if isinstance(stamp, dict):
            return stamp
        entry = None
        if t.get('spatial'):
            mine = t['spatial']['file'].upper()
            entry = next((dict(e) for e in self._sp_entries if str(e.get('file', '')).upper() == mine), None)

        name = t['title'] if t['title'] != '(untitled)' else ''
        item = {'path': job['src'], 'title': name, 'artist': t.get('artist') or '', 'album': t.get('album') or ''}

        def gone(msg):
            return {'error': '%s The old track had already been deleted; its new audio is in %s (add it with Add tracks from PC).' % (msg, self._re_rescue(job)), 'keepStage': True}

        deleted = False
        if not beside:
            self._edit_tell(phase='deleting', name=name)
            r = self._delete_tracks_core(index, [n])
            if 'error' in r:
                again = self._re_load(index)
                if 'error' not in again and len(self._tracks) == count:
                    return {'error': '%s Nothing was changed.' % r['error']}
                return gone(r['error'])
            deleted = True
            count -= 1

        self._edit_tell(phase='writing', name=name)
        res = self.upload([item], fmt, kbps)
        if 'error' in res:
            msg = 'Writing the new track failed: %s.' % res['error']
            return gone(msg) if deleted else {'error': msg + ' The old track was not touched. Check the disc: part of the new one may be on it.'}
        self._edit_tell(phase='checking', name=name)
        back = self._re_load(index)
        new = self._tracks[-1] if 'error' not in back and len(self._tracks) == count + 1 else None
        if not new or new['codec'] != RE_HIMD_CODEC[fmt] or abs(new['seconds'] - t['seconds']) > 4:
            msg = 'After writing, the disc does not show the new track as expected.'
            return gone(msg) if deleted else {'error': msg + ' The old track was not deleted. Check the track list.'}
        new_seconds = new['seconds']

        if count + 1 != n:                                                     # into the old track's place (just in front of it when it is still there)
            r = self.move_track(index, count + 1, n)
            if 'error' in r:
                msg = 'The new track is at the end of the disc but could not be moved into place: %s' % r['error']
                return {'error': msg + ('' if deleted else ' The old track was not deleted, so both are on the disc.')}
        if not deleted:
            back = self._re_load(index)
            if 'error' in back:
                return {'error': 'The new track is on the disc, but the disc could not be read again, so the old one was not deleted. Delete the old one yourself (it follows the new one).'}
            self._edit_tell(phase='deleting', name=name)
            r = self._delete_tracks_core(index, [n + 1])
            if 'error' in r:
                return {'error': 'The new track is on the disc, but deleting the old one failed: %s Check the track list.' % r['error']}

        notes = []
        self._edit_tell(phase='finishing', name=name)
        back = self._re_load(index)
        if 'error' in back:
            return {'error': 'The track was re-encoded, but the disc could not be read again to finish: %s' % back['error']}

        def finish(disc):
            slot = himd_disc.u16(disc.tif, 0x102 + 2 * (n - 1))
            if stamp is not None:
                o = 0x8000 + 0x50 * slot
                disc.tif[o:o + 4] = stamp
            if [(g['first'], g['last'], g['title']) for g in disc.groups()] != groups:
                disc.set_groups(groups)
        r = self._edit(index, 're-encode track %d: date and groups' % n, finish)
        if 'error' in r:
            notes.append('The groups or the date added could not be put back: %s' % r['error'])
        if entry is not None:
            back = self._re_load(index)
            new = next((x for x in self._tracks if x['number'] == n), None) if 'error' not in back else None
            if new is None:
                notes.append('The spatial version could not be linked again: the disc could not be read. Reload it and check the track.')
            else:
                file = str(entry['file']).upper()
                entries = [dict(e) for e in self._sp_entries if str(e.get('file', '')).upper() != file]
                entries.append(dict(entry, key=new['key'], number=n, title=new['title'], seconds=new_seconds))
                w = self._sp_write_index(entries)
                if 'error' in w:
                    notes.append('The spatial version is still on the disc, but its link could not be updated: %s' % w['error'])
        return {'ok': True, 'number': n, 'note': ' '.join(notes)}

    def _re_record(self, index, number):
        """The first four bytes of a Hi-MD track's entry (when it was added). Reads only."""
        got = []

        def look(disc):
            o = 0x8000 + 0x50 * himd_disc.u16(disc.tif, 0x102 + 2 * (number - 1))
            got.append(bytes(disc.tif[o:o + 4]))
        r = self._edit(index, 'read track %d' % number, look)                 # changes nothing, so nothing is written
        if 'error' in r:
            return {'error': r['error']}
        return got[0] if got else None

    def _re_netmd(self, index, job, fmt):
        if fmt not in RE_SP_RATIO:
            return {'error': 'Choose SP, LP2 or LP4.'}
        loaded = self._re_load(index)
        if 'error' in loaded:
            return loaded
        n = job['number']
        t = next((x for x in self._tracks if x['number'] == n), None)
        if not t or t['title'] != job['title'] or abs(t['seconds'] - job['seconds']) > 1 or t['codec'] != job['codec']:
            return {'error': 'The disc has changed since the list was shown. Nothing was written.'}
        details = {x['number']: (x.get('artist') or '', x.get('album') or '') for x in self._tracks}
        listed, err = self._re_netmd_list()
        if err:
            return {'error': err}
        if listed.get('writeProtected') or any(g.get('title') for g in listed.get('groups', [])):
            return {'error': 'The disc is write-protected or has named groups. Nothing was changed.'}
        with self._lock:
            pl = self._run_helper('plan', {'files': []}, helper=NETMD_HELPER)
        if 'error' in pl:
            return pl
        left, before = pl['result']['leftSeconds']['sp'], pl['result']['trackCountNow']
        need = t['seconds'] / RE_SP_RATIO[fmt] * 1.01 + 2
        freed = t['seconds'] / {'SP mono': 2, 'LP2': 2, 'LP4': 4}.get(t['codec'], 1)
        beside = need < left
        if not beside and need >= left + freed:
            return {'error': 'There is not enough room on the disc for this track in %s, even without the old one. Nothing was changed.' % fmt.upper()}
        name = t['title'] if t['title'] != '(untitled)' else ''
        deleted = False

        def gone(msg):
            return {'error': '%s The old track had already been deleted; its new audio is in %s (add it with Add tracks from PC).' % (msg, self._re_rescue(job)), 'keepStage': True}

        if not beside:
            self._edit_tell(phase='deleting', name=name)
            self._drop_cache()
            with self._lock:
                d = self._run_helper('delete', {'indexes': [n - 1]}, helper=NETMD_HELPER)
            if 'error' in d:
                return {'error': 'Deleting the old track failed: %s Nothing else was changed.' % d['error']}
            deleted = True
            before -= 1

        def progress(msg):
            if self._window and msg.get('event') in ('progress', 'encoding'):
                self._edit_tell(phase='writing' if msg['event'] == 'progress' else 'preparing', name=name, done=msg.get('done', 0), total=msg.get('total', 0))

        self._drop_cache()
        self._edit_tell(phase='writing', name=name)
        with self._lock:
            res = self._run_helper('upload', {'files': [{'path': job['src'], 'title': name or 'Track %d' % n}], 'copyDir': COPIES_DIR, 'format': fmt}, progress, helper=NETMD_HELPER)
        if 'error' in res:
            msg = 'Writing the new track failed: %s.' % res['error']
            return gone(msg) if deleted else {'error': msg + ' The old track was not touched. Check the disc: part of the new one may be on it.'}
        try:
            self._save_copies((res.get('result') or {}).get('copies'), fmt)
        except OSError:
            pass
        self._edit_tell(phase='checking', name=name)
        listed, err = self._re_netmd_list()
        tracks = sorted((x for g in (listed or {}).get('groups', []) for x in g['tracks']), key=lambda x: x['index'])
        new = tracks[before] if not err and len(tracks) == before + 1 else None
        if not new or not str(new['codec']).startswith(fmt.upper()) or abs(new['seconds'] - t['seconds']) > 3:
            msg = 'After writing, the disc does not show the new track as expected.'
            return gone(msg) if deleted else {'error': msg + ' The old track was not deleted. Check the track list.'}
        if (new['title'] or '') != name:                                       # the title as it was (an untitled track stays untitled)
            with self._lock:
                self._run_helper('rename', {'index': before, 'title': name}, helper=NETMD_HELPER)
        target = n - 1 if deleted else n                                       # the old track's place, or right after it
        if before != target:
            with self._lock:
                mv = self._run_helper('move', {'from': before, 'to': target}, helper=NETMD_HELPER)
            if 'error' in mv:
                return {'error': 'The new track is at the end of the disc but could not be moved into place: %s%s' % (mv['error'], '' if deleted else ' The old track was not deleted, so both are on the disc.')}
        if not deleted:
            self._edit_tell(phase='deleting', name=name)
            with self._lock:
                d = self._run_helper('delete', {'indexes': [n - 1]}, helper=NETMD_HELPER)
            if 'error' in d:
                return {'error': 'The new track is on the disc, but deleting the old one failed: %s Both are on the disc; delete the old one yourself.' % d['error']}
        self._drop_cache()
        self._edit_tell(phase='finishing', name=name)
        self._fin_details(index, details)                                      # artist / album kept on this PC, under the new lengths
        return {'ok': True, 'number': n, 'note': ''}
