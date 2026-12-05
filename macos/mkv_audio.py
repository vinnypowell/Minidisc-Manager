"""Audio from a video file you already have (MKV, M2TS ...): look at its audio streams and chapters, take the chosen stream out as one FLAC per chapter
(or one file), name the tracks from an online release, and hand the files to the normal Add tracks screen (which makes the stereo version for the recorder
and keeps a surround original as the spatial copy on a Hi-MD disc). Uses only the bundled ffmpeg; nothing is written to a disc here."""
import atexit
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time

import webview

from mdm_paths import HERE, MKV_WORK
import saved_data

FFMPEG = os.path.join(HERE, 'runtime', 'ffmpeg' + ('.exe' if sys.platform == 'win32' else ''))
NOWIN = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
RATE = 1000                                                                 # of the throwaway copy that measures the progress
_running = set()                                                            # the extractions in progress, so closing the program can stop them


def stop_all():
    """Stops every extraction: ffmpeg must not carry on by itself after the program is closed."""
    for p in list(_running):
        try:
            p.kill()
        except OSError:
            pass


atexit.register(stop_all)


class RipError(Exception):
    pass


def _ff(args, capture=True):
    if not os.path.exists(FFMPEG):
        raise RipError('The bundled decoder is missing (%s).' % FFMPEG)
    return subprocess.run([FFMPEG, '-hide_banner'] + args, capture_output=capture, creationflags=NOWIN, encoding='utf-8', errors='replace')


def mkv_info(path):
    """{seconds, chapters: [{start, end, title}], audio: [{ordinal, codec, channels, layout, label}]} read from the MKV by the bundled ffmpeg."""
    r = _ff(['-i', path])
    text = r.stderr or ''
    secs = 0.0
    m = re.search(r'Duration:\s*(\d+):(\d+):([\d.]+)', text)
    if m:
        secs = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    chapters = []
    for m in re.finditer(r'Chapter #\d+:\d+: start ([\d.]+), end ([\d.]+)(?:\s*\n\s*Metadata:\s*\n\s*title\s*:\s*([^\n]*))?', text):
        chapters.append({'start': float(m.group(1)), 'end': float(m.group(2)), 'title': (m.group(3) or '').strip()})
    audio = []
    for m in re.finditer(r'Stream #\d+:(\d+)(?:\((\w+)\))?[^:]*: Audio: ([^\n]*)', text):
        d = m.group(3)
        ch = 0
        lay = ''
        mm = re.search(r',\s*(mono|stereo|\d\.\d(?:\([a-z]+\))?|\d+ channels)\b', d)
        if mm:
            lay = mm.group(1)
            ch = {'mono': 1, 'stereo': 2}.get(lay) or (int(lay[0]) + int(lay[2]) if re.match(r'\d\.\d', lay) else int(re.match(r'\d+', lay).group(0)))
        audio.append({'ordinal': len(audio), 'index': int(m.group(1)), 'lang': m.group(2) or '', 'codec': d.split(',')[0].strip(), 'channels': ch, 'layout': lay,
                      'lossless': bool(re.search(r'truehd|flac|pcm|mlp|dts-hd ma|\bMA\b|alac', d, re.I))})
    return {'seconds': secs, 'chapters': chapters, 'audio': audio}


def _safe(name):
    return re.sub(r'[\\/:*?"<>|]+', '_', name).strip(' .') or 'Track'


def extract(mkv, ordinal, spans, folder, tags, progress=None, cancel=None):
    """One ffmpeg run decodes the audio stream once and writes one FLAC per span.
    spans: [{start, end, title}] (seconds); tags: {artist, album, year}. Returns [{path, title, number, seconds}]."""
    os.makedirs(folder, exist_ok=True)
    total = sum(s['end'] - s['start'] for s in spans) or 1
    args, outs = ['-y', '-nostdin', '-loglevel', 'error', '-i', mkv], []
    for i, s in enumerate(spans, 1):
        title = s.get('title') or 'Track %02d' % i
        path = os.path.join(folder, '%02d - %s.flac' % (i, _safe(title)))
        meta = ['-metadata', 'title=' + title, '-metadata', 'track=%d/%d' % (i, len(spans))]
        for k in ('artist', 'album', 'date'):
            if tags.get(k):
                meta += ['-metadata', '%s=%s' % (k, tags[k])]
        if tags.get('artist'):
            meta += ['-metadata', 'album_artist=' + tags['artist']]
        args += ['-map', '0:a:%d' % ordinal, '-ss', '%.3f' % s['start'], '-t', '%.3f' % (s['end'] - s['start']), '-map_metadata', '-1', '-map_chapters', '-1',
                 '-c:a', 'flac', '-compression_level', '5'] + meta + [path]
        outs.append({'path': path, 'title': title, 'number': i, 'seconds': s['end'] - s['start']})
    # ffmpeg's own progress report only reaches the length of one track when there is an output per track. So one more output sends a tiny
    # mono copy of the whole job back here (RATE samples a second, 2 bytes each) and the bytes counted give the real position. It is thrown away.
    end = max(s['end'] for s in spans) or total
    args += ['-map', '0:a:%d' % ordinal, '-t', '%.3f' % end, '-ac', '1', '-ar', str(RATE), '-c:a', 'pcm_s16le', '-flush_packets', '1', '-f', 's16le', 'pipe:1']
    p = subprocess.Popen([FFMPEG, '-hide_banner'] + args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=NOWIN)
    err = []
    t = threading.Thread(target=lambda: err.append(p.stderr.read().decode('utf-8', 'replace')), daemon=True)
    t.start()
    _running.add(p)
    got, last = 0, 0.0
    for block in iter(lambda: p.stdout.read1(65536), b''):
        if cancel is not None and cancel.is_set():
            p.kill()
            _running.discard(p)
            raise RipError('Cancelled.')
        got += len(block)
        done = min(1.0, got / (2 * RATE) / end)
        if progress and done - last >= 0.002:
            last = done
            progress(done, '')
    p.wait()
    _running.discard(p)
    t.join(timeout=2)
    if p.returncode != 0:
        raise RipError('Could not take the audio out of the MKV: %s' % ((err[0] if err else '').strip().splitlines() or ['ffmpeg failed'])[-1])
    return outs


def guess_artist_album(disc_name):
    """("Trevor Horn", "Echoes Ancient and Modern") from "Trevor Horn - Echoes Ancient and Modern"; ("", name) when there is no separator."""
    n = (disc_name or '').strip()
    for sep in (' - ', ' – ', ' — ', '  ', ': '):
        if sep in n:
            a, b = n.split(sep, 1)
            return a.strip(), b.strip()
    return '', n


def _align(chapters, tracks):
    """Matches the chapters (lengths in seconds, in order) to a release's tracks (in order) by length, skipping chapters or tracks that have no partner
    (a bonus track, a hidden track, an intro that is its own chapter). Returns a list with, for each chapter, the matching track number (0-based) or None."""
    n, m = len(chapters), len(tracks)
    def ok(c, t):
        return t > 0 and abs(c - t) <= max(6.0, 0.05 * c)
    best = [[0] * (m + 1) for _ in range(n + 1)]
    for a in range(n - 1, -1, -1):
        for b in range(m - 1, -1, -1):
            best[a][b] = max(best[a + 1][b], best[a][b + 1], (1 + best[a + 1][b + 1]) if ok(chapters[a], tracks[b]) else 0)
    out, a, b = [None] * n, 0, 0
    while a < n and b < m:
        if ok(chapters[a], tracks[b]) and best[a][b] == 1 + best[a + 1][b + 1]:
            out[a] = b
            a += 1
            b += 1
        elif best[a][b] == best[a + 1][b]:
            a += 1
        else:
            b += 1
    return out


def names_from_release(rel, count, durations=None):
    """{artist, album, year, titles: [one per chapter, '' where nothing matched], matched, tracks, exact} from a release the lookup or the user chose."""
    tracks = rel.get('tracks') or []
    info = {'artist': rel.get('artist') or '', 'album': rel.get('title') or '', 'year': (rel.get('date') or '')[:4], 'tracks': len(tracks)}
    if len(tracks) == count:
        info.update({'titles': [t.get('title') or '' for t in tracks], 'matched': count, 'exact': True})
        return info
    titles, matched = [''] * count, 0
    if durations and len(durations) == count and any(t.get('seconds') for t in tracks):
        for i, k in enumerate(_align(durations, [t.get('seconds') or 0 for t in tracks])):
            if k is not None:
                titles[i], matched = tracks[k].get('title') or '', matched + 1
    else:                                                                    # no lengths to go by: by position, as far as the release goes
        for i in range(min(count, len(tracks))):
            titles[i], matched = tracks[i].get('title') or '', matched + 1
    info.update({'titles': titles, 'matched': matched, 'exact': False})
    return info


def _search(artist, album, count):
    """The releases found for an artist and album (those with `count` tracks first). MusicBrainz limits how fast it answers, so an empty answer is tried once more."""
    import disc_lookup
    for attempt in (0, 1):
        try:
            found, _notes = disc_lookup.search_releases(artist, album, count)
            if found:
                return found
        except Exception:
            pass
        if attempt == 0:
            time.sleep(1.5)
    return []


def lookup_names(artist, album, count, durations=None):
    """Track titles from MusicBrainz / Discogs. First a release with exactly this many tracks. If there is none (a deluxe or bonus-track edition, a video
    with extra chapters), the releases of that artist and album with any number of tracks are compared by track length when the chapter lengths are known:
    {artist, album, year, titles, matched, tracks, exact} or None."""
    import disc_lookup
    found = _search(artist, album, count)
    if not found:
        return None
    for c in found[:6]:
        if c.get('trackCount') not in (None, count):
            continue
        try:
            rel = disc_lookup.fetch_release(c.get('source') or 'musicbrainz', c['id'])
        except Exception:
            continue
        if len(rel.get('tracks') or []) == count:
            r = names_from_release(rel, count)
            r['trackArtists'] = [t.get('artist') or '' for t in rel['tracks']]
            return r
    if not durations:
        return None
    best = None
    for c in found[:8]:
        try:
            rel = disc_lookup.fetch_release(c.get('source') or 'musicbrainz', c['id'])
        except Exception:
            continue
        r = names_from_release(rel, count, durations)
        if best is None or r['matched'] > best['matched']:
            best = r
    return best if best and best['matched'] >= max(2, int(0.3 * count)) else None


def candidates(artist, album, count):
    """Releases to choose from by hand: [{source, id, title, artist, date, trackCount, country}], those with this many tracks first."""
    found = _search(artist, album, count)
    return [{'source': c.get('source') or 'musicbrainz', 'id': c['id'], 'title': c.get('title') or '', 'artist': c.get('artist') or '', 'date': c.get('date') or '',
             'trackCount': c.get('trackCount'), 'country': c.get('country') or ''} for c in found[:15] if c.get('id')]


def release_names(source, rid, count, durations=None):
    import disc_lookup
    return names_from_release(disc_lookup.fetch_release(source, rid), count, durations)


def best_stream(audio):
    """The ordinal of the best surround stream: most channels first, lossless before lossy, English (or untagged) before others, earlier before later."""
    def score(a):
        return (min(a['channels'], 8), 1 if a.get('lossless') else 0, 1 if a.get('lang') in ('eng', 'en', '') else 0, -a['ordinal'])
    cands = [a for a in audio if a['channels'] >= 3] or audio
    return max(cands, key=score)['ordinal'] if cands else 0


def guess_from_file(path):
    """(artist, album) guessed from a file name such as "Artist - Album_t00.mkv" or "Album.mkv"."""
    name = os.path.splitext(os.path.basename(path))[0]
    name = re.sub(r'[_\s]*t\d{2}$', '', name).replace('_', ' ').strip()
    return guess_artist_album(name)


class MkvAudioMixin:
    _mk_cancel = None

    def _mk_state(self):
        if self._mk_cancel is None:
            self._mk_cancel = threading.Event()

    def _mk_say(self, **msg):
        if getattr(self, '_window', None):
            try:
                self._window.evaluate_js('window.onMkvProgress && window.onMkvProgress(%s)' % json.dumps(msg))
            except Exception:
                pass

    def mkv_probe(self, path):
        """What is in the file: {name, seconds, chapters: [{start, end, title}], audio: [{ordinal, codec, channels, layout, lang, lossless}], best, artist, album}."""
        try:
            info = mkv_info(path)
        except RipError as exc:
            return {'error': str(exc)}
        if not info['audio']:
            return {'error': 'No audio was found in this file.'}
        art, alb = guess_from_file(path)
        info.update({'name': os.path.basename(path), 'best': best_stream(info['audio']), 'artist': art, 'album': alb})
        return info

    def mkv_names(self, artist, album, count, durations=None):
        try:
            return {'found': lookup_names(artist, album, int(count), durations)}
        except Exception as exc:
            return {'error': str(exc)}

    def mkv_candidates(self, artist, album, count):
        try:
            return {'releases': candidates(artist, album, int(count))}
        except Exception as exc:
            return {'error': str(exc)}

    def mkv_release_names(self, source, rid, count, durations=None):
        try:
            return {'found': release_names(source, rid, int(count), durations)}
        except Exception as exc:
            return {'error': str(exc)}

    def mkv_pick_folder(self):
        kind = getattr(getattr(webview, 'FileDialog', None), 'FOLDER', None) or webview.FOLDER_DIALOG
        r = self._window.create_file_dialog(kind)
        return {'path': (r[0] if isinstance(r, (list, tuple)) and r else r) or ''}

    def mkv_space(self, folder):
        try:
            target = folder or MKV_WORK
            while target and not os.path.isdir(target):
                parent = os.path.dirname(target)
                if parent == target:
                    break
                target = parent
            return {'free': shutil.disk_usage(target or os.path.expanduser('~')).free}
        except OSError as exc:
            return {'error': str(exc)}

    def mkv_cancel(self):
        self._mk_state()
        self._mk_cancel.set()
        return {'ok': True}

    def mkv_extract(self, opts):
        """opts: {path, ordinal, perChapter, artist, album, year, titles: [names], folder (optional: keep the audio files there)}. Returns {files: [{path, title, number, seconds}], channels}."""
        self._mk_state()
        self._mk_cancel.clear()
        for old in (os.listdir(MKV_WORK) if os.path.isdir(MKV_WORK) else []):       # earlier extractions go, unless ticked Keep
            if 'video:' + old not in saved_data.kept():
                shutil.rmtree(os.path.join(MKV_WORK, old), ignore_errors=True)
        mine = bool(opts.get('folder'))
        folder = os.path.join(opts['folder'], _safe(opts.get('album') or 'Audio from video')) if mine else os.path.join(MKV_WORK, time.strftime('%Y%m%d-%H%M%S'))
        try:
            info = mkv_info(opts['path'])
            ordinal = int(opts.get('ordinal') or 0)
            if ordinal >= len(info['audio']):
                raise RipError('That audio stream is not in the file.')
            chapters, titles = info['chapters'], opts.get('titles') or []
            if opts.get('perChapter') and len(chapters) > 1:
                spans = [{'start': c['start'], 'end': c['end'], 'title': (titles[i] if i < len(titles) and titles[i] else '')} for i, c in enumerate(chapters)]
            else:
                spans = [{'start': 0.0, 'end': info['seconds'], 'title': opts.get('album') or os.path.splitext(os.path.basename(opts['path']))[0]}]
            for i, s in enumerate(spans):
                if not s['title'] and i < len(chapters) and chapters[i].get('title') and not re.match(r'(?i)chapter\s*\d+', chapters[i]['title']):
                    s['title'] = chapters[i]['title']
            self._mk_say(fraction=0)
            files = extract(opts['path'], ordinal, spans, os.path.join(folder, 'audio'), {'artist': opts.get('artist') or '', 'album': opts.get('album') or '', 'date': opts.get('year') or ''},
                            lambda f, t: self._mk_say(fraction=f), self._mk_cancel)
        except RipError as exc:
            if not mine:
                shutil.rmtree(folder, ignore_errors=True)
            return {'error': str(exc)}
        except Exception as exc:
            if not mine:
                shutil.rmtree(folder, ignore_errors=True)
            return {'error': 'Could not take the audio out of the file: %s' % exc}
        return {'files': files, 'folder': folder, 'channels': info['audio'][ordinal]['channels']}
