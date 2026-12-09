r"""Natural-sounding offline voices for the spoken prompts.

The system voices (on Windows David, Mark and Zira) are the old robotic kind. This uses Piper, a small open-source neural speech engine run as its own
program (a separate process), with a voice file, entirely on this computer: nothing is sent anywhere. Everything is inside the program: the engine and the
voices are in the "tts" folder next to the program files:
    tts\piper\piper(.exe) with its libraries and espeak-ng-data        tts\voices\<name>.onnx + <name>.onnx.json
(When the program runs from source, the same layout in  %LOCALAPPDATA%\MiniDiscManager\tts  or ~/Library/Application Support/MiniDiscManager/tts is used.)
The page asks for a prompt with nv_speak(text, voice) and plays the WAV it gets back; a prompt already made is kept in a cache, so the second time it is instant.
If anything is missing or fails, the page falls back to the system voice.
Licences and credits: THIRD-PARTY-NOTICES.txt and LICENSES\voices.txt (Piper MIT / GPL-3.0, espeak-ng GPL-3.0, onnxruntime MIT, each voice's own licence)."""
import base64
import hashlib
import os
import subprocess
import sys
import threading

from mdm_paths import HERE

EXE = '.exe' if sys.platform == 'win32' else ''
if sys.platform == 'win32':
    NV_DIR = os.path.join(os.environ.get('LOCALAPPDATA') or os.path.expanduser('~'), 'MiniDiscManager', 'tts')
elif sys.platform == 'darwin':
    NV_DIR = os.path.expanduser('~/Library/Application Support/MiniDiscManager/tts')
else:
    NV_DIR = os.path.join(os.environ.get('XDG_DATA_HOME') or os.path.expanduser('~/.local/share'), 'MiniDiscManager', 'tts')
NV_DIR = os.environ.get('MDM_TTS_DIR') or NV_DIR
BUNDLE = os.path.join(HERE, 'tts')                                # inside the program
CACHE = os.path.join(os.path.dirname(NV_DIR), 'tts-cache')        # always writable: prompts already made
MAX_TEXT = 500
DEFAULT = {'en': 'en_GB-jenny_dioco-medium', 'fr': 'fr_FR-siwis-medium', 'de': 'de_DE-thorsten-medium', 'nl': 'nl_NL-pim-medium', 'es': 'es_ES-davefx-medium'}
CATALOG = {                                                      # id -> (language, name shown, credit shown)
    'en_GB-jenny_dioco-medium': ('en', 'Jenny (British, female)', 'Jenny (Dioco): attribution required, commercial use permitted'),
    'en_GB-alba-medium': ('en', 'Alba (British, female)', 'Alba: CC BY 4.0'),
    'en_GB-northern_english_male-medium': ('en', 'Northern English (British, male)', 'Northern English male: CC BY-SA 4.0'),
    'fr_FR-siwis-medium': ('fr', 'Siwis (French, female)', 'SIWIS: CC BY 4.0'),
    'de_DE-thorsten-medium': ('de', 'Thorsten (German, male)', 'Thorsten Müller: CC0'),
    'de_DE-thorsten_emotional-medium': ('de', 'Thorsten, expressive (German, male)', 'Thorsten Müller: CC0'),
    'nl_NL-pim-medium': ('nl', 'Pim (Dutch, male)', 'Pim: CC0'),
    'nl_NL-ronnie-medium': ('nl', 'Ronnie (Dutch, male)', 'Ronnie: CC0'),
    'nl_BE-nathalie-medium': ('nl', 'Nathalie (Flemish, female)', 'Nathalie: CC0'),
    'es_ES-davefx-medium': ('es', 'Davefx (Spanish, male)', 'Davefx: CC0'),
    'es_ES-sharvard-medium': ('es', 'Sharvard (Spanish)', 'Sharvard: CC BY 3.0'),
}


def _engine():
    for base in (BUNDLE, NV_DIR):
        p = os.path.join(base, 'piper', 'piper' + EXE)
        if os.path.exists(p):
            return p
    return ''


def _voice_file(voice):
    for base in (BUNDLE, NV_DIR):
        p = os.path.join(base, 'voices', voice + '.onnx')
        if os.path.exists(p) and os.path.exists(p + '.json'):
            return p
    return ''


class NaturalVoiceMixin:
    _nv_lock = threading.Lock()

    def _nv_installed(self):
        return {k for k in CATALOG if _voice_file(k)} if _engine() else set()

    def nv_status(self):
        """{ready, default, voices: [{id, name, lang, credit}]}: the voices that are in the program (with the engine)."""
        have = self._nv_installed()
        return {'ready': bool(have), 'default': DEFAULT,
                'voices': [{'id': k, 'lang': v[0], 'name': v[1], 'credit': v[2]} for k, v in CATALOG.items() if k in have]}

    def nv_speak(self, text, voice):
        """Makes `text` in `voice` (an id from nv_status). Returns {audio: 'data:audio/wav;base64,...'} or {error}."""
        text = ' '.join(str(text or '').split())[:MAX_TEXT]
        if not text:
            return {'error': 'Nothing to say.'}
        have = self._nv_installed()
        if voice not in have:
            voice = next((k for k in DEFAULT.values() if k in have), next(iter(sorted(have)), ''))
        if not voice:
            return {'error': 'No natural voice is installed.'}
        key = hashlib.sha1((voice + '|' + text).encode('utf-8')).hexdigest()
        path = os.path.join(CACHE, key + '.wav')
        try:
            if not os.path.exists(path):
                os.makedirs(CACHE, exist_ok=True)
                engine = _engine()
                with self._nv_lock:                                         # one at a time: each loads the voice into memory
                    tmp = path + '.part'
                    r = subprocess.run([engine, '-m', _voice_file(voice), '-f', tmp], input=text.encode('utf-8'),
                                       capture_output=True, cwd=os.path.dirname(engine), timeout=60,
                                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                    if r.returncode != 0 or not os.path.exists(tmp) or os.path.getsize(tmp) < 1000:
                        try:
                            os.remove(tmp)
                        except OSError:
                            pass
                        return {'error': 'The natural voice could not make that: %s' % (r.stderr or b'')[-200:].decode('utf-8', 'replace')}
                    os.replace(tmp, path)
                self._nv_prune()
            with open(path, 'rb') as f:
                return {'audio': 'data:audio/wav;base64,' + base64.b64encode(f.read()).decode('ascii')}
        except (OSError, subprocess.SubprocessError) as exc:
            return {'error': 'The natural voice failed: %s' % exc}

    def _nv_prune(self, keep=400):
        """Keeps the newest `keep` prompts (titles make every one different)."""
        try:
            files = sorted((os.path.join(CACHE, f) for f in os.listdir(CACHE) if f.endswith('.wav')), key=os.path.getmtime)
            for f in files[:-keep]:
                os.remove(f)
        except OSError:
            pass
