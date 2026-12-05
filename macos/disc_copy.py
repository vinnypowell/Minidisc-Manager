"""Copy chosen tracks from the disc in one recorder to the end of the disc in another, in one step: Hi-MD to Hi-MD, or standard disc to standard disc.

Mixed into himd_app.Api. The audio passes through a private temporary folder on this PC and that folder is removed when the job ends, however it ends.
Hi-MD audio and LP2 / LP4 arrive exactly as stored; SP is decoded and the destination recorder encodes it as SP again (the only way to write SP). The source disc is only read. Nothing on the destination disc is erased or replaced: the tracks
are added after the ones already there, which are checked to be unchanged afterwards.
"""
import math
import os
import shutil
import tempfile

import usb.core

import himd_dev
import himd_disc
import himd_fs
from mdm_common import UNITS_PER_SECOND, own_copy
from mdm_paths import BACKUP_DIR, DISCCOPY_DIR, NETMD_HELPER

_FAILURES = (usb.core.USBError, himd_dev.HiMDError, himd_fs.FatError, RuntimeError, OSError)


class DiscCopyMixin:
    def _disc_copy_init(self):
        shutil.rmtree(DISCCOPY_DIR, ignore_errors=True)          # anything left by a program that was closed or crashed in the middle of a copy

    def disc_copy_targets(self, index):
        """The other recorders holding the same kind of disc as the loaded one."""
        index = int(index)
        names = [self._device_name(i) for i in range(len(self._devices))]
        out = []
        for i, d in enumerate(self._devices):
            if i != index and self._is_netmd(i) == self._is_netmd(index):
                name = names[i]
                if names.count(name) > 1:
                    name += ' · USB port %s' % himd_dev.usb_port(d).split(':', 1)[1]
                out.append({'index': i, 'name': name})
        return {'targets': out, 'netmd': self._is_netmd(index)}

    def _disc_copy_peek(self, index):
        """Reads the destination disc without making it the loaded one: {'title', 'tracks', 'free'}."""
        with self._lock:
            try:
                self._release_devices()
                dev = himd_dev.Device(self._devices[index])
                if not dev.capacity():
                    raise himd_dev.HiMDError('There is no disc in the other recorder.')
                fs = himd_fs.Fat16(dev)
                disc = himd_disc.Disc(fs)
                return {'title': disc.disc_title(), 'tracks': disc.track_count(), 'free': fs.free_clusters() * fs.cluster_bytes}
            finally:
                self._release_devices()

    def disc_copy_plan(self, index, dest, numbers):
        """What copying would do. Reads only."""
        index, dest = int(index), int(dest)
        if not (0 <= index < len(self._devices) and 0 <= dest < len(self._devices)) or index == dest:
            return {'error': 'Those recorders are not both connected. Press rescan.'}
        if self._is_netmd(index) != self._is_netmd(dest):
            return {'error': 'Both recorders need the same kind of disc: two Hi-MD discs or two standard discs.'}
        if self._target != himd_dev.usb_port(self._devices[index]):
            return {'error': 'The source recorder is not the one loaded. Press rescan.'}
        if self._is_netmd(index):
            return self._disc_copy_plan_netmd(index, dest, numbers)
        try:
            tracks = self._clone_wanted(numbers if numbers is not None else None)
            if any(self._clone_kind(t) is None for t in tracks):
                return {'error': 'One of those tracks is in a format that cannot be copied.'}
            there = self._disc_copy_peek(dest)
        except _FAILURES as exc:
            return {'error': 'The other disc could not be read: %s' % exc}
        spatial = sum((t.get('spatial') or {}).get('bytes', 0) for t in tracks)
        need = sum(t['blocks'] for t in tracks) * 16384 + spatial + 2 * 16384 * len(tracks) + 1000 * 1000
        os.makedirs(DISCCOPY_DIR, exist_ok=True)
        return {'tracks': len(tracks), 'seconds': sum(t['seconds'] for t in tracks), 'need': need, 'free': there['free'], 'fits': need < there['free'] * 0.98,
                'pcFits': shutil.disk_usage(DISCCOPY_DIR).free > need + 200 * 1000 * 1000, 'title': there['title'], 'there': there['tracks']}

    def disc_copy_run(self, index, dest, numbers, use_exploit=False):
        """WRITES TO THE DESTINATION DISC. Returns {'ok', 'tracks', 'verified'} or {'error', 'wrote'} ('wrote': the destination may hold part of the copy)."""
        index, dest = int(index), int(dest)
        if not numbers:
            return {'error': 'Tick at least one track.', 'wrote': False}
        plan = self.disc_copy_plan(index, dest, numbers)
        if 'error' in plan:
            return dict(plan, wrote=False)
        if not plan['fits']:
            return {'error': 'The tracks do not fit on the other disc. Nothing was written.', 'wrote': False}
        if not plan['pcFits']:
            return {'error': 'This PC does not have enough free space to pass the tracks through. Nothing was written.', 'wrote': False}
        self._clone_cancel = False
        self._drop_cache()
        os.makedirs(DISCCOPY_DIR, exist_ok=True)
        folder = tempfile.mkdtemp(dir=DISCCOPY_DIR)
        state = {'wrote': False, 'allowExploit': bool(use_exploit)}
        netmd = self._is_netmd(index)
        try:
            job = self._disc_copy_job_netmd if netmd else self._disc_copy_job
            out = job(index, dest, numbers, folder, state)
        except _FAILURES as exc:
            out = {'error': str(exc)}
        except Exception as exc:                                  # anything unexpected still has to reach the page, and the folder still has to go
            self.log('disc copy unexpected error: %r' % (exc,))
            out = {'error': 'Copying stopped unexpectedly: %s' % exc}
        finally:
            saved = os.path.join(folder, 'index')
            if state['wrote'] and not state.get('done') and os.path.isdir(saved):       # a write went wrong: keep the other disc's old track index (no audio in it)
                try:
                    shutil.copytree(saved, os.path.join(BACKUP_DIR, 'disccopy_' + os.path.basename(folder)))
                except OSError as exc:
                    self.log('disc copy: the index backup could not be kept: %s' % exc)
            shutil.rmtree(folder, ignore_errors=True)
            if hasattr(himd_dev, 'discard_staged'):              # macOS: the service's staged reads go too
                himd_dev.discard_staged()
            self._release_devices()
        if not state.get('patched'):                              # a patched source recorder is left alone until it has been replugged
            back = self.load(index)                               # the page's recorder is the source again
            self._release_devices()
            if 'error' in back:
                self.log('disc copy: could not return to the source recorder: %s' % back['error'])
        out['replug'] = bool(state.get('patched'))
        out['wrote'] = state['wrote']
        out['deleted'] = not os.path.exists(folder)
        return out

    def _disc_copy_job(self, index, dest, numbers, folder, state):
        tell = self._clone_tell
        tracks = [dict(t) for t in self._clone_wanted(numbers)]
        with self._lock:                                          # the source disc is still the one the page listed
            self._release_devices()
            now = himd_disc.Disc(himd_fs.Fat16(himd_dev.Device(self._devices[index]))).tracks()
            self._release_devices()
        if [(t['number'], t['codec'], t['seconds']) for t in now] != [(t['number'], t['codec'], t['seconds']) for t in self._tracks]:
            return {'error': 'The disc has changed since it was loaded. Press rescan and try again. Nothing was written.'}

        items = []
        for i, t in enumerate(tracks):                            # 1. read, exactly as stored
            kind = self._clone_kind(t)
            label = t['title'] if t['title'] != '(untitled)' else 'Track %d' % t['number']
            path = os.path.join(folder, '%03d.%s' % (i + 1, {'pcm': 'wav', 'atrac': 'oma', 'mp3': 'mp3'}[kind]))
            tell(phase='reading', n=i, count=len(tracks), name=label, done=0, total=0)
            with self._lock:
                res = self._run_helper('dump', {'index': t['number'] - 1, 'out': path, 'exact': True, 'raw': kind == 'atrac'}, lambda m, i=i, label=label: tell(
                    phase='reading', n=i, count=len(tracks), name=label, done=m.get('done', 0), total=m.get('total', 0)) if m.get('event') == 'progress' else None)
            if self._clone_cancel:
                return {'cancelled': True}
            if 'error' in res:
                return {'error': 'Reading “%s” failed: %s Nothing was written.' % (label, res['error'])}
            own_copy(path)                                  # macOS: keep a real file; the service's staging folder holds only the 5 newest
            if kind == 'atrac':
                self._oma_frames(path, t)
            skip, nbytes, sha = self._clone_core(path, kind)
            if kind == 'pcm' and nbytes % 64:
                return {'error': '“%s” cannot be stored back exactly. Nothing was written.' % label}
            item = {'kind': kind, 'path': path, 'skip': skip, 'bytes': nbytes, 'sha': sha, 'label': label, 'codec': t['codec'], 'codecId': t['codecId'], 'ci': t['ci'],
                    'seconds': t['seconds'], 'title': '' if t['title'] == '(untitled)' else t['title'], 'artist': t['artist'], 'album': t['album']}
            sp = t.get('spatial')
            if sp:
                tell(phase='reading', n=i, count=len(tracks), name=label + ' (spatial)', done=0, total=0)
                sp_path = os.path.join(folder, 'sp%03d.hms' % (i + 1))
                with self._lock:
                    res = self._run_helper('spatial_get', {'name': sp['file'], 'out': sp_path})
                if self._clone_cancel:
                    return {'cancelled': True}
                if 'error' not in res and os.path.isfile(sp_path):
                    own_copy(sp_path)
                if 'error' in res or not os.path.isfile(sp_path) or os.path.getsize(sp_path) != sp['bytes']:
                    return {'error': 'The spatial version of “%s” could not be read. Nothing was written.' % label}
                item['spatial'] = {'hms': sp_path, 'bytes': sp['bytes'], 'codec': sp['codec'], 'channels': sp['channels'], 'layout': sp['layout'], 'quality': sp['quality']}
            items.append(item)

        r = self.load(dest)                                       # 2. add them to the other disc
        if 'error' in r or r.get('discState') != 'ok':
            return {'error': 'The other disc could not be read: %s Nothing was written.' % (r.get('error') or r.get('discMessage') or 'no disc.')}
        same = lambda t: (t['title'], t['codec'], t['seconds'], t['key'])
        before = [same(t) for t in self._tracks]
        count = len(items)
        with self._lock:
            res = self._run_helper('backup', {'dir': os.path.join(folder, 'index')})
        if 'error' in res:
            return {'error': 'The other disc’s track index could not be backed up: %s Nothing was written.' % res['error']}
        if self._clone_cancel:
            return {'cancelled': True}
        runs = []
        for it in items:
            if runs and runs[-1][0] == it['kind']:
                runs[-1][1].append(it)
            else:
                runs.append((it['kind'], [it]))
        pos = 0
        for kind, group in runs:
            if pos:
                self._reconnect(dest)
                self._release_devices()
            tell(phase='writing', n=pos, count=count, name=group[0]['label'], done=0, total=0)
            specs = []
            for it in group:
                s = {'title': it['title'], 'artist': it['artist'], 'album': it['album']}
                if kind == 'atrac':
                    s.update(frames=it['path'], skip=it['skip'], codecId=it['codecId'], codecInfo=it['ci'])
                else:
                    s['path'] = it['path']
                specs.append(s)
            cmd, args = ('upload_frames', {'files': specs}) if kind == 'atrac' else ('upload', {'files': specs, 'format': kind})
            state['wrote'] = True
            with self._lock:
                res = self._run_helper(cmd, args, lambda e, first=pos: tell(phase='writing', n=first + e.get('file', 0), count=count, name=e.get('name', ''),
                                                                            done=e.get('done', 0), total=e.get('total', 0)) if e.get('event') == 'progress' else None)
            if 'error' in res:
                return {'error': 'Writing failed: %s Check the other disc before using it.' % res['error']}
            pos += len(group)

        tell(phase='checking', n=0, count=count, name='', done=0, total=0)        # 3. check: old tracks as they were, new ones as asked
        self._reconnect(dest)
        self._release_devices()
        r = self.load(dest)
        if 'error' in r or r.get('discState') != 'ok':
            return {'error': 'The tracks were written, but the other disc could not be read back to check them.'}
        after = self._tracks
        if len(after) != len(before) + count or [same(t) for t in after[:len(before)]] != before:
            return {'error': 'The other disc does not list what was expected. Check it before using it.'}
        for it, t in zip(items, after[len(before):]):
            if not (t['title'] == (it['title'] or '(untitled)') and t['artist'] == it['artist'] and t['album'] == it['album'] and t['codec'] == it['codec']
                    and abs(t['seconds'] - it['seconds']) <= 1 and (it['kind'] != 'atrac' or (t['codecId'] == it['codecId'] and t['ci'] == it['ci']))):
                return {'error': '“%s” on the other disc is not as expected. Check it before using it.' % it['label']}
        numbers_there = [t['number'] for t in after[len(before):]]
        verify = not bool(self._app_setting('skipWriteCheck'))
        for k, it in enumerate(items if verify else []):
            tell(phase='verifying', n=k, count=count, name=it['label'], done=0, total=0)
            back = os.path.join(folder, 'back.%s' % it['path'].rsplit('.', 1)[1])
            with self._lock:
                res = self._run_helper('dump', {'index': numbers_there[k] - 1, 'out': back, 'exact': True, 'raw': it['kind'] == 'atrac'}, lambda e, k=k, label=it['label']: tell(
                    phase='verifying', n=k, count=count, name=label, done=e.get('done', 0), total=e.get('total', 0)) if e.get('event') == 'progress' else None)
            if 'error' in res:
                return {'error': '“%s” was written but could not be read back to check it: %s' % (it['label'], res['error'])}
            got = self._clone_core(back, it['kind'])[1:]
            os.remove(back)
            if got != (it['bytes'], it['sha']):
                return {'error': '“%s” on the other disc does not match the original. Do not rely on that copy.' % it['label']}
        parts = [dict(it['spatial'], number=numbers_there[k]) for k, it in enumerate(items) if it.get('spatial')]
        if parts:
            att = self._sp_attach(dest, parts, tell, may_skip=True)
            if 'error' in att:
                return {'error': 'The tracks are on the other disc, but the spatial files are not complete: %s' % att['error']}
        state['done'] = True
        return {'ok': True, 'tracks': count, 'verified': verify, 'spatial': len(parts)}

    # -- standard discs (NetMD) -------------------------------------------------------------------------------------------
    @staticmethod
    def _disc_copy_units(codec, seconds):
        """Room a track takes on a standard disc, in SP units. A mono SP track arrives as stereo SP."""
        return math.ceil(seconds * UNITS_PER_SECOND / {'LP2': 2, 'LP4': 4}.get(codec.split(' ')[0], 1))

    def _disc_copy_list(self, index):
        """The helper's own listing of the standard disc in recorder `index`; the loaded recorder stays the loaded one."""
        keep = self._target
        self._target = himd_dev.usb_port(self._devices[index])
        try:
            with self._lock:
                return self._run_helper('list', {}, helper=NETMD_HELPER)
        finally:
            self._target = keep

    def _disc_copy_plan_netmd(self, index, dest, numbers):
        try:
            tracks = self._clone_wanted(numbers)
        except RuntimeError as exc:
            return {'error': str(exc)}
        can = self._can_fetch(index)
        patch = (not can) and self._exploit_possible(index)
        if not (can or patch):
            return {'error': 'This recorder cannot send audio back to the PC, so it cannot be the one you copy from. Use an MZ-RH1, or an MZ-NH700 / NH800 with the firmware patch allowed in Settings.'}
        if any(t['codec'].split(' ')[0] not in ('SP', 'LP2', 'LP4') or (t['codec'] != 'SP' and t['codec'].startswith('LP') and t['codec'].endswith('mono')) for t in tracks):
            return {'error': 'One of those tracks is in a format that cannot be copied.'}
        res = self._disc_copy_list(dest)
        if 'error' in res:
            return {'error': 'The other disc could not be read: %s' % res['error']}
        d = res['result']
        if not d['status'].get('discPresent'):
            return {'error': 'There is no disc in the other recorder.'}
        if d.get('writeProtected') or d.get('writable') is False:
            return {'error': 'The other disc is write-protected or cannot be recorded on.'}
        need = sum(self._disc_copy_units(t['codec'], t['seconds']) for t in tracks)
        os.makedirs(DISCCOPY_DIR, exist_ok=True)
        return {'netmd': True, 'tracks': len(tracks), 'seconds': sum(t['seconds'] for t in tracks), 'need': need, 'free': d['left'], 'perSecond': UNITS_PER_SECOND,
                'fits': need * 1.01 + 2 * UNITS_PER_SECOND <= d['left'], 'pcFits': shutil.disk_usage(DISCCOPY_DIR).free > sum(t['seconds'] for t in tracks) * 37000 * 6 + 200 * 1000 * 1000,
                'title': d.get('discTitle') or '', 'there': d['trackCount'], 'needsExploit': patch, 'sp': sum(1 for t in tracks if t['codec'].startswith('SP'))}

    @staticmethod
    def _disc_copy_rows(d):
        return sorted((t for g in d['groups'] for t in g['tracks']), key=lambda t: t['index'])

    def _disc_copy_job_netmd(self, index, dest, numbers, folder, state):
        tell = self._clone_tell
        exploit = not self._can_fetch(index)
        if exploit and not state['allowExploit']:
            return {'error': 'This recorder can only be read with the firmware patch. Tick the box to allow it. Nothing was written.'}
        with self._lock:
            res = self._run_helper('list', {}, helper=NETMD_HELPER)
        if 'error' in res:
            return {'error': 'The disc could not be read: %s Nothing was written.' % res['error']}
        everything = self._disc_copy_rows(res['result'])
        if [(t['index'] + 1, t['seconds']) for t in everything] != [(t['number'], t['seconds']) for t in self._tracks]:
            return {'error': 'The disc has changed since it was loaded. Press rescan and try again. Nothing was written.'}
        wanted = {int(n) for n in numbers}
        tracks = [t for t in everything if t['index'] + 1 in wanted]
        specs = []
        for i, t in enumerate(tracks):                            # 1. read
            label = t['title'] or 'Track %d' % (t['index'] + 1)
            tell(phase='reading', n=i, count=len(tracks), name=label, done=0, total=0)
            state['patched'] = exploit
            with self._lock:
                res = self._run_helper('fetch', {'index': t['index'], 'out': os.path.join(folder, '%03d' % (i + 1)), 'raw': True, 'exploit': exploit},
                                       lambda m, i=i, label=label: tell(phase='reading', n=i, count=len(tracks), name=label, done=m.get('done', 0), total=m.get('total', 0)) if m.get('event') == 'progress' else None,
                                       helper=NETMD_HELPER)
            if self._clone_cancel:
                return {'cancelled': True}
            if 'error' in res:
                return {'error': 'Reading “%s” failed: %s Nothing was written.' % (label, res['error'])}
            got = res['result']
            ours = os.path.join(folder, '%03d%s' % (i + 1, '.aea' if got['kind'] == 'aea' else '.atrac3.wav'))
            if os.path.normcase(got['file']) != os.path.normcase(ours):     # macOS: the background service staged it; take our own copy
                shutil.copyfile(got['file'], ours)
                got = dict(got, file=ours)
            if got['kind'] == 'aea':
                if t['codec'] != 'SP' or os.path.getsize(got['file']) <= 2048:
                    return {'error': '“%s” came back in an unexpected format. Nothing was written.' % label}
                secs = self._probe_seconds(got['file'])
            else:
                if t['codec'] not in self.LP_FRAME:
                    return {'error': '“%s” came back in an unexpected format. Nothing was written.' % label}
                secs = self._atrac3_seconds(got['file'], self.LP_FRAME[t['codec']])
            if abs(secs - t['seconds']) > 3:
                return {'error': '“%s” was read as %d s of audio but the disc says %d s. Nothing was written.' % (label, round(secs), t['seconds'])}
            specs.append({'title': t['title'] or '', 'codec': t['codec'], 'file': got['file'], 'kind': got['kind'], 'seconds': t['seconds']})

        self._target = himd_dev.usb_port(self._devices[dest])     # 2. add them to the other disc
        with self._lock:
            res = self._run_helper('list', {}, helper=NETMD_HELPER)
        if 'error' in res:
            return {'error': 'The other disc could not be read: %s Nothing was written.' % res['error']}
        same = lambda t: (t['title'], t['codec'], t['seconds'])
        d = res['result']
        before = [same(t) for t in self._disc_copy_rows(d)]
        if sum(self._disc_copy_units(s['codec'], s['seconds']) for s in specs) * 1.01 + 2 * UNITS_PER_SECOND > d['left']:
            return {'error': 'The tracks do not fit on the other disc. Nothing was written.'}
        if self._clone_cancel:
            return {'cancelled': True}
        count = len(specs)
        tell(phase='writing', n=0, count=count, name=specs[0]['title'], done=0, total=0)
        state['wrote'] = True
        with self._lock:
            res = self._run_helper('upload_clone', {'tracks': specs, 'append': True}, lambda e: tell(
                phase='writing', n=e.get('file', 0), count=count, name=e.get('name', ''), done=e.get('done', 0), total=e.get('total', 0)) if e.get('event') == 'progress' else None,
                helper=NETMD_HELPER)
        if 'error' in res:
            return {'error': 'Writing failed: %s Check the other disc before using it.' % res['error']}

        tell(phase='checking', n=0, count=count, name='', done=0, total=0)        # 3. check the track list (a standard disc cannot be compared byte for byte)
        with self._lock:
            res = self._run_helper('list', {}, helper=NETMD_HELPER)
        if 'error' in res:
            return {'error': 'The tracks were written, but the other disc could not be read back to check them: %s' % res['error']}
        after = self._disc_copy_rows(res['result'])
        if len(after) != len(before) + count or [same(t) for t in after[:len(before)]] != before:
            return {'error': 'The other disc does not list what was expected. Check it before using it.'}
        for s, t in zip(specs, after[len(before):]):
            if self._md_clean(t['title']) != self._md_clean(s['title']) or t['codec'] != s['codec'].split(' ')[0] or abs(t['seconds'] - s['seconds']) > 2:
                return {'error': '“%s” on the other disc is not as expected. Check it before using it.' % (s['title'] or 'A track')}
        state['done'] = True
        return {'ok': True, 'tracks': count, 'verified': True, 'netmd': True}
