"""Needledrop: a window talking straight to the recorder (the web server is for tests only)."""
import base64
import ctypes
import io
import json
import logging
import time
import wave
import os
import re
import secrets
import shutil
import sys
import tempfile
import threading
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import albums
import analysis
import asio
import barcode
import crate
import engine
import discogs
import links
import export
import player
import surround
import voice
import winpos
import winput

HERE = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
DATA = Path(os.environ.get("NEEDLEDROP_DATA") or Path(os.environ["LOCALAPPDATA"]) / "Needledrop")
TOKEN = secrets.token_hex(16)


def music_folder():
    buf = ctypes.create_unicode_buffer(260)
    ctypes.windll.shell32.SHGetFolderPathW(None, 13, None, 0, buf)
    return Path(buf.value or Path.home() / "Music") / "Needledrop"


def to_recycle_bin(path):
    """Move a folder to the Recycle Bin. Windows asks first if it is too big to go there."""
    class Operation(ctypes.Structure):
        _fields_ = [("hwnd", ctypes.c_void_p), ("func", ctypes.c_uint), ("source", ctypes.c_void_p),
                    ("target", ctypes.c_void_p), ("flags", ctypes.c_ushort), ("aborted", ctypes.c_int),
                    ("mappings", ctypes.c_void_p), ("title", ctypes.c_wchar_p)]
    source = ctypes.create_unicode_buffer(str(Path(path).resolve()) + "\0")       # the list ends with two nulls
    # delete, undoable, no "are you sure" (the window has asked), but do warn before destroying anything for good
    op = Operation(func=3, source=ctypes.addressof(source), flags=0x40 | 0x10 | 0x4000)
    if ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op)) or op.aborted or Path(path).exists():
        raise RuntimeError("A recording could not be moved to the Recycle Bin. It has been left where it is.")


class App:
    DEFAULTS = {"format": "pcm96", "input": "auto", "kind": "flac", "auto_stop": 30, "min_gap": 1.2,
                "folder": "", "auto_next": True, "surround": "", "level": "", "theme": "dark",
                "speaker": "", "scanner": "phone",
                "voice_on": True, "voice": "", "voice_volume": 100,
                "soundbar": "auto", "tv_deck": "flamingo",
                "play_album": "", "play_version": "", "pc_volume": 80, "language": "", "mdm_language": ""}

    def __init__(self):
        DATA.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.state = {"settings": dict(self.DEFAULTS), "album": self._blank(), "sides": []}
        try:
            saved = json.loads((DATA / "state.json").read_text("utf-8"))
            self.state["settings"].update(saved.get("settings", {}))
            self.state["album"].update(saved.get("album", {}))
            self.state["sides"] = [s for s in saved.get("sides", [])
                                   if (DATA / "captures" / s / "meta.json").exists()]
        except (OSError, ValueError):
            pass
        self.version = 0
        self.job = None                      # the save in progress (or its result)
        self.cancel = threading.Event()
        self.player = player.Player(DATA / "speakers.json")
        self.player.soundbar = self._soundbar
        self.voice = voice.Voice(DATA)
        self.webcam = barcode.Webcam()
        self.scanned = set()                 # photos already looked at
        self.seeking = None                  # the listing whose track times are being fetched
        self.tracking = None                 # (side id, track lengths, gap) -> live tracker
        self.track_lock = threading.Lock()
        self.recorder = engine.Recorder(DATA / "captures", self._side_done, self._capture,
                                        expect=self._expected)
        self.window = None
        self.pages = None          # the small window for Discogs and Wikipedia
        self.crate_window = None   # the record crate's own window
        self.quitting = False
        self.sent = None           # the saved album last sent to a speaker
        self.spoken = threading.Event()      # set once the window has finished speaking, before a hand-over

    @staticmethod
    def _blank():
        return {"artist": "", "title": "", "year": "", "release": "", "sides": [], "flat": False, "info": {}, "skip": []}

    def _save(self):
        self.version += 1
        tmp = DATA / "state.tmp"
        tmp.write_text(json.dumps(self.state), "utf-8")
        tmp.replace(DATA / "state.json")

    def side(self, sid):
        if sid not in self.state["sides"]:
            raise KeyError("No such recording.")
        return engine.Side.load(DATA / "captures", sid)

    def _listing(self, index):
        """The tracks expected on side number index (all that remain, if sides are unknown)."""
        sides = self.state["album"]["sides"]
        if self.state["album"].get("flat"):
            return sides[0]["tracks"][self._used(index):]
        return sides[index]["tracks"] if index < len(sides) else []

    def _expected(self):
        """(seconds, tracks) listed for the side now playing, for the recorder's run-out check.
        Zeros when unknown. Runs on the audio thread, so it takes no lock."""
        album = self.state["album"]
        if album.get("flat"):            # sides unknown: no telling what is on this one
            return 0, 0
        tracks = self._listing(self._next())
        lengths = [t["length"] for t in tracks]
        return (sum(lengths) if all(lengths) else 0), len(tracks)

    # ---- which side of the record each recording is: not every side need be recorded
    def _at(self, index):
        """The side of the listing (0 is A) that the recording at this place in the album is."""
        if self.state["album"].get("flat"):          # sides unknown: they can only be taken in turn
            return index
        side = self.side(self.state["sides"][index])
        if "position" not in side.meta:              # recorded before sides could be left out
            side.meta["position"] = index
            side.save()
        return side.meta["position"]

    def _next(self):
        """The side to be recorded now: the first ticked one not yet recorded."""
        album = self.state["album"]
        if album.get("flat"):
            return len(self.state["sides"])
        done = {self._at(i) for i in range(len(self.state["sides"]))}
        skip = set(album.get("skip", []))
        for i in range(len(album["sides"])):
            if i not in done and i not in skip:
                return i
        return next(i for i in range(len(done) + 1) if i not in done)     # none ticked is left

    def _side_name(self, position):
        album = self.state["album"]
        if position < len(album["sides"]) and not album.get("flat"):
            return album["sides"][position]["name"]
        return chr(65 + position)

    def api_want_side(self, index, wanted):
        """A side's tick box: unticked sides are passed over when recording."""
        with self.lock:
            if self.recorder.status()["state"] == "recording":
                raise RuntimeError("Stop recording first.")
            skip = set(self.state["album"].get("skip", []))
            skip.discard(int(index))
            if not wanted:
                skip.add(int(index))
            self.state["album"]["skip"] = sorted(skip)
            self._save()

    def _used(self, index):
        return sum(len(self.side(s).meta["cuts"]) + 1 for s in self.state["sides"][:index])

    def _apply(self, side, index):
        """Detect tracks, using the looked-up lengths and names when there are any."""
        tracks = self._listing(index)
        if self.state["album"].get("flat"):
            first, last = analysis.music_bounds(analysis.np.asarray(side.meta["env"]))
            tracks = tracks[:analysis.tracks_on_side([t["length"] for t in tracks],
                                                     (last - first) / analysis.FPS)]
        side.meta["names"] = [t["title"] for t in tracks]
        side.detect([t["length"] for t in tracks], self.state["settings"]["min_gap"])
        if self.state["album"].get("flat") and len(tracks) == 1:
            side.meta["cuts"] = []
            side.save()

    def _side_done(self, side):
        with self.lock:
            album = self.state["album"]
            position = self._next()
            after = sum(self._at(i) < position for i in range(len(self.state["sides"])))
            side.meta["position"] = position
            self._apply(side, position)
            self.state["sides"].insert(after, side.id)      # kept in the record's own order
            self._save()
            if album.get("flat"):
                more = self._used(len(self.state["sides"])) < len(album["sides"][0]["tracks"])
            else:
                position = self._next()
                more = (position < len(album["sides"]) and position not in album.get("skip", [])
                        if album["sides"] else len(self.state["sides"]) < 8)
            return self.state["settings"]["auto_next"] and more

    def _mismatch(self, side, index):
        """Say so when the looked-up listing does not agree with what was recorded."""
        tracks = self._listing(index)
        lengths = [t["length"] for t in tracks]
        if self.state["album"].get("flat") or not lengths or not all(lengths):
            return ""
        music = side.meta["end"] - side.meta["start"]
        found = len(side.meta["cuts"]) + 1
        if found == len(tracks) and analysis.lengths_fit(lengths, music):
            return ""
        clock = lambda s: f"{int(s) // 60}:{int(s) % 60:02d}"
        return (f"The listing for this side has {len(tracks)} tracks lasting {clock(sum(lengths))}; "
                f"{found} were found in {clock(music)} of music. Check the splits and names.")

    def cover_path(self):
        return DATA / "cover.img"

    # ---- recorded albums, filed so they can be opened again -------------
    # An entry holds the album details, the sleeve and which recordings are its sides; splits and names stay with each recording.
    def _file_album(self):
        sides = self.state["sides"]
        if not sides:
            return
        entry, binned = DATA / "albums" / sides[0], {}
        for folder, data in self._entries():
            if set(sides) & {*data["sides"], *data.get("binned", {})}:
                entry, binned = folder, data.get("binned", {})
                break
        entry.mkdir(parents=True, exist_ok=True)
        (entry / "album.json").write_text(
            json.dumps({"album": self.state["album"], "sides": sides, "binned": binned}), "utf-8")
        if self.cover_path().exists():
            shutil.copyfile(self.cover_path(), entry / "cover.img")
        else:
            (entry / "cover.img").unlink(missing_ok=True)

    def _entries(self):
        for entry in sorted((DATA / "albums").glob("*"), reverse=True):
            try:
                data = json.loads((entry / "album.json").read_text("utf-8"))
                data["sides"], data["album"]
            except (OSError, ValueError, KeyError):
                continue
            yield entry, data

    def _filed(self):
        """(folder, album, sides) for every filed album with recordings still there."""
        there = lambda s: (DATA / "captures" / s / "meta.json").exists()
        for entry, data in self._entries():
            sides = [s for s in data["sides"] if there(s)]
            for sid, at in sorted(data.get("binned", {}).items(), key=lambda x: x[1]):
                if there(sid) and sid not in sides:          # restored from the Recycle Bin
                    sides.insert(at, sid)
            if sides:
                yield entry, data["album"], sides

    # ---- the raw recordings on disk, and clearing out the ones no longer wanted
    def _saved_tracks(self, album):
        root = Path(self.state["settings"]["folder"] or music_folder())
        root = root / export.safe(album.get("artist", "").strip() or "Unknown artist") \
                    / export.safe(album.get("title", "").strip() or "Unknown album")
        return player.version_dir(root, "Stereo").is_dir() and bool(player.track_files(player.version_dir(root, "Stereo")))

    def api_recordings(self):
        with self.lock:
            self._file_album()
            owner = {}
            for album, sides in [(self.state["album"], self.state["sides"]), *((a, s) for _, a, s in self._filed())]:
                for number, sid in enumerate(sides):
                    try:
                        number = engine.Side.load(DATA / "captures", sid).meta.get("position", number)
                    except (OSError, ValueError, KeyError):
                        pass
                    owner.setdefault(sid, (album, number))
            busy_with = self.recorder.side.id if self.recorder.status()["state"] == "recording" else ""
            out = []
            for folder in sorted((DATA / "captures").glob("*"), reverse=True):
                if not folder.is_dir() or folder.name == busy_with:
                    continue
                try:
                    seconds = engine.Side.load(DATA / "captures", folder.name).seconds
                except (OSError, ValueError, KeyError):
                    seconds = None                            # cut off before it was finished
                album, number = owner.get(folder.name, ({}, 0))
                day, clock = folder.name[:8], folder.name[9:15]
                named = f'{album.get("artist") or "Unknown artist"} \u2013 {album.get("title") or "Unknown album"}'
                out.append({"id": folder.name, "album": named if folder.name in owner else "",
                            "side": chr(65 + number) if folder.name in owner else "",
                            "open": folder.name in self.state["sides"],
                            "saved": folder.name in owner and self._saved_tracks(album),
                            "date": f"{day[6:8]}/{day[4:6]}/{day[:4]} {clock[:2]}:{clock[2:4]}", "seconds": seconds,
                            "bytes": sum(f.stat().st_size for f in folder.rglob("*") if f.is_file())})
            return out

    def api_remove_recordings(self, ids):
        self._idle_only()
        if self.recorder.status()["state"] != "idle":
            raise RuntimeError("Stop recording first.")
        with self.lock:
            self._file_album()
            there = {f.name for f in (DATA / "captures").glob("*") if f.is_dir()}
            for i in range(len(self.state["sides"])):
                self._at(i)
            chosen = [sid for sid in ids if sid in there]              # only names that are really recordings
            gone = []
            try:
                for sid in chosen:
                    to_recycle_bin(DATA / "captures" / sid)
                    gone.append(sid)
            finally:                                                    # whatever did go is taken off its albums
                for entry, data in list(self._entries()):
                    binned = data.get("binned", {})
                    for sid in [s for s in data["sides"] if s in gone]:
                        binned[sid] = data["sides"].index(sid)
                    if any(s in gone for s in data["sides"]):
                        data.update(sides=[s for s in data["sides"] if s not in gone], binned=binned)
                        (entry / "album.json").write_text(json.dumps(data), "utf-8")
                self.state["sides"] = [s for s in self.state["sides"] if s not in gone]
                self._save()
            return len(gone)

    def api_albums(self):
        with self.lock:
            self._file_album()                       # the one open now is listed too
            out = []
            for entry, album, sides in self._filed():
                tracks = sum(len(engine.Side.load(DATA / "captures", s).meta["cuts"]) + 1 for s in sides)
                day = sides[0][:8]                   # recording names begin with the date
                out.append({"id": entry.name, "artist": album.get("artist", ""), "title": album.get("title", ""),
                            "sides": len(sides), "tracks": tracks, "date": f"{day[6:8]}/{day[4:6]}/{day[:4]}",
                            "current": sides == self.state["sides"]})
            return out

    def api_open_album(self, id):
        self._idle_only()
        if self.recorder.status()["state"] != "idle":
            raise RuntimeError("Stop recording first.")
        with self.lock:
            self._file_album()
            found = next((f for f in self._filed() if f[0].name == id), None)
            if not found:
                raise RuntimeError("The recordings of that album are no longer there.")
            entry, album, sides = found
            self.state["album"] = {**self._blank(), **album}
            self.state["sides"] = list(sides)
            if (entry / "cover.img").exists():
                shutil.copyfile(entry / "cover.img", self.cover_path())
            else:
                self.cover_path().unlink(missing_ok=True)
            self._save()

    # ---- API ------------------------------------------------------------
    def _follow_mdm(self):
        """Take up MiniDisc Manager's language when it is open, and again when it is changed there. A
        language picked here afterwards stays until then."""
        try:
            path = DATA / "mdm-host.json"
            if time.time() - path.stat().st_mtime >= 8:
                return
            language = json.loads(path.read_text("utf-8")).get("language")
        except (OSError, ValueError, AttributeError):
            return
        if language in ("en", "fr", "de", "nl", "es") and language != self.state["settings"]["mdm_language"]:
            with self.lock:
                self.state["settings"].update(language=language, mdm_language=language)
                self._save()

    def api_status(self, since=0, take=""):
        self._follow_mdm()
        s = self.recorder.status()
        s["version"] = self.version
        s["job"] = dict(self.job) if self.job else None
        s["live"] = self._live(int(since), take)
        s["player"] = self.player.status()
        s["sent"] = self.sent
        s["mdm"] = self._mdm_there()
        s["next_side"] = ""
        if s["state"] == "waiting":
            with self.lock:
                album = self.state["album"]
                if album["sides"] and not album.get("flat") and self._next() < len(album["sides"]):
                    s["next_side"] = self._side_name(self._next())
        return s

    def _live(self, since, take):
        """The recording in progress: new waveform points, the track log and what is due next."""
        data = self.recorder.take(since)
        if not data:
            return None
        sid, env, left, right = data
        if sid != take:                       # a new side: send it from the beginning
            data = self.recorder.take(0)
            if not data:
                return None
            sid, env, left, right = data
            since = 0
        with self.lock:
            index = self._next()
            album = self.state["album"]
            listing = self._listing(index)
            names = [t["title"] for t in listing]
            lengths = [t["length"] for t in listing]
            gap = self.state["settings"]["min_gap"]
            flat = album.get("flat")
            side_name = self._side_name(index)
        with self.track_lock:
            key = (sid, tuple(lengths), gap)
            if not self.tracking or self.tracking[0] != key:
                self.tracking = (key, analysis.LiveTracker())
            tracker = self.tracking[1]
            tracker.update(env, lengths, gap)
            start, breaks, expected = tracker.start, list(tracker.breaks), list(tracker.expected)
            fits = tracker.fits

        fps = analysis.FPS
        title = lambda n: f"Track {n + 1}" + (f" \u201c{names[n]}\u201d" if n < len(names) else "")
        log, nxt = [], ""
        if start is None:
            nxt = "Waiting for the music to start."
        else:
            log.append([0, f"{title(0)} started", ""])
            for n, (frame, _) in enumerate(breaks, 1):
                log.append([(frame - start) / fps, f"{title(n)} started", "silence heard"])
            if not fits:
                nxt = "The listed lengths don't match this record: splitting on the silences."
            elif expected:
                wait = (expected[0] - len(env)) / fps
                nxt = f"Next: {title(len(breaks) + 1)} " + (
                    f"due in about {int(wait) // 60}:{int(wait) % 60:02d}" if wait >= 1
                    else "was due, no silence heard yet (joins are sorted out at the end)")
            elif lengths and all(lengths) and len(breaks) >= len(lengths) - 1:
                nxt = "Last track on this side."
            else:
                nxt = "Listening for the next gap."
        total = sum(lengths) if lengths and all(lengths) and not flat else 0
        return {"start": (start or 0) / fps, "take": sid, "from": since, "left": left, "right": right, "side": side_name,
                "log": log, "next": nxt, "lengths": bool(lengths) and all(lengths),
                "span": (start or 0) / fps + total + 10 if total else 0,
                "breaks": [f / fps for f, _ in breaks], "expected": [f / fps for f in expected]}

    def api_state(self):
        with self.lock:
            sides = []
            for sid in self.state["sides"]:
                side = self.side(sid)
                m = side.meta
                position = self._at(len(sides))
                sides.append({"id": sid, "position": position, "seconds": side.seconds, "dsd": m["dsd"],
                              "format": m["format"], "start": m["start"], "end": m["end"],
                              "cuts": m["cuts"], "names": m["names"], "off": m.get("off", []),
                              "note": self._mismatch(side, position),
                              "left": m.get("left") or m["peak"], "right": m.get("right") or m["peak"]})
            settings = dict(self.state["settings"])
            settings["folder"] = settings["folder"] or str(music_folder())
            return {"settings": settings, "album": self.state["album"], "sides": sides,
                    "cover": self.cover_path().exists(), "version": self.version,
                    "seeking": bool(self.seeking) and self.seeking == self.state["album"]["release"],
                    "saved": self._saved_as(sum(map(self._ticked, sides)))}

    def api_level(self):
        """The gain suggested for this album's recordings."""
        with self.lock:
            return export.suggest([self.side(sid) for sid in self.state["sides"]])

    def api_cover(self):
        if not self.cover_path().exists():
            return ""
        data = self.cover_path().read_bytes()
        kind = "png" if data.startswith(b"\x89PNG") else "jpeg"
        return f"data:image/{kind};base64," + base64.b64encode(data).decode()

    def api_clip(self, id, start, seconds=60):
        """A piece of a recording to listen to, as a WAV in base64."""
        with self.lock:
            self.side(id)
        out = io.BytesIO()
        with wave.open(str(DATA / "captures" / id / "preview.wav"), "rb") as src, wave.open(out, "wb") as dst:
            rate = src.getframerate()
            src.setpos(min(max(0, int(float(start) * rate)), src.getnframes()))
            dst.setparams(src.getparams())
            dst.writeframes(src.readframes(int(min(float(seconds), 60) * rate)))
        return base64.b64encode(out.getvalue()).decode()

    @staticmethod
    def _ticked(meta):
        """How many tracks of a side are ticked to be saved."""
        off = meta.get("off", [])
        return sum(not (i < len(off) and off[i]) for i in range(len(meta["cuts"]) + 1))

    def _saved_as(self, count):
        """Where this album has been saved and in which versions, if all its tracks are there."""
        album = self.state["album"]
        name = (f'{export.safe(album["artist"].strip() or "Unknown artist")}/'
                f'{export.safe(album["title"].strip() or "Unknown album")}')
        root = Path(self.state["settings"]["folder"] or music_folder()) / name
        versions = [v for v in ("Stereo", "7.1", "5.1") if player.version_dir(root, v).is_dir()
                    and len(player.track_files(player.version_dir(root, v))) == count]
        return {"folder": name, "versions": versions} if count and "Stereo" in versions else None

    def api_settings(self, changes):
        with self.lock:
            for k, v in changes.items():
                if k in self.DEFAULTS:
                    self.state["settings"][k] = type(self.DEFAULTS[k])(v)
            self._save()
        if "tv_deck" in changes:
            self.player.set_deck(self.state["settings"]["tv_deck"])

    def busy(self):
        return bool(self.job and not self.job["done"])

    def _idle_only(self):
        if self.busy():
            raise RuntimeError("Wait for the tracks to finish saving, or press Cancel.")

    # ---- which turntable: the Sony through its own driver, anything else (experimental) through Windows
    def _input(self, names=None):
        """winput.SONY, the name of a Windows recording input, or "" when there is nothing to record from."""
        chosen = self.state["settings"]["input"]
        sony = winput.sony_installed()
        if chosen == winput.SONY and sony:
            return winput.SONY
        names = winput.inputs() if names is None else names
        if chosen in names:
            return chosen
        if sony:
            return winput.SONY
        usb = [n for n in names if "usb" in n.lower() or "turntable" in n.lower() or "phono" in n.lower()]
        return (usb or names or [""])[0]

    def _capture(self, fmt, rate, on_block):
        using = self._input()
        if using == winput.SONY:
            return asio.Capture(fmt, rate, on_block)
        if not using:
            raise asio.AsioError("No turntable was found. Connect it, switch it on and try again.")
        if fmt == asio.DSD:
            raise asio.AsioError("DSD recording needs the Sony PS-HX500. Choose another quality.")
        return winput.Capture(using, rate, on_block)

    def api_inputs(self, refresh=False):
        """The turntables to choose from, the one in use, and the qualities it can record (null: all of them)."""
        if refresh and self.recorder.state == "idle" and not self.recorder.capture:
            try:
                winput.refresh()                       # something may have been plugged in since
            except Exception:
                logging.exception("reading the inputs again")
        names = winput.inputs()
        using = self._input(names)
        found = [{"id": winput.SONY, "label": "Sony PS-HX500"}] if winput.sony_installed() else []
        found += [{"id": n, "label": n + " (experimental)"} for n in names]
        formats = None
        if using != winput.SONY:
            can = winput.rates(using) if using and self.recorder.state == "idle" else []
            formats = [k for k, (fmt, rate) in engine.FORMATS.items() if fmt == asio.PCM and rate in can]
        return {"list": found, "using": using, "formats": formats}

    def api_arm(self):
        self._idle_only()
        s = self.state["settings"]
        if self._input() != winput.SONY:
            can = self.api_inputs()["formats"]
            if can and s["format"] not in can:         # this turntable cannot do the chosen quality
                s["format"] = can[-1] if s["format"] not in ("pcm44_16", "pcm48_16") else can[0]
                self.version += 1
        logging.info("turntable: %s", self._input())
        self.recorder.arm(s["format"], s["auto_stop"])

    def api_start(self):
        self.recorder.start_now()

    def api_stop(self):
        self.recorder.stop()

    def api_scan(self, since=0):
        """Wait for a photo from the phone: call first with 0, then with the time it returns."""
        if not since:
            if not barcode.photo_folders():
                raise RuntimeError("No phone photos folder was found. Link your phone with Phone Link first.")
            self.scanned = set()
            return {"since": time.time() - 5}
        for path in barcode.new_photos(float(since)):
            if path in self.scanned:
                continue
            try:
                code = barcode.read(path)
            except OSError:
                continue                     # still arriving: try again next time
            self.scanned.add(path)
            logging.info("barcode photo %s: %s", Path(path).name, code or "nothing found")
            return {"code": code}
        return {}

    def _soundbar(self):
        """The Settings choice; "auto" means whatever MiniDisc Manager is set to."""
        name = self.state["settings"]["soundbar"]
        if name != "auto":
            return name
        local = Path(os.environ.get("LOCALAPPDATA", ""))
        for path in (local / "MiniDiscManager" / "app-settings.json",
                     Path.home() / "OneDrive" / "Documents" / "HiMD-Manager" / "app-settings.json"):
            try:
                found = json.loads(path.read_text("utf-8")).get("tvSoundbar")
                if found:
                    return str(found)
            except (OSError, ValueError, AttributeError):
                continue
        return ""

    def api_soundbar(self):
        return self._soundbar()

    def api_voices(self):
        s = self.state["settings"]
        return {"list": self.voice.choices(s["language"]), "using": self.voice.pick(s["voice"], s["language"])}

    def api_speak(self, text):
        s = self.state["settings"]
        return self.voice.speak(text, self.voice.pick(s["voice"], s["language"])) if s["voice_on"] else ""

    def api_webcam(self, action, index=0):
        if action == "start":
            self.webcam.start(index)
        elif action == "stop":
            self.webcam.stop()
        return {"frame": base64.b64encode(self.webcam.frame).decode(), "code": self.webcam.code, "dark": self.webcam.dark,
                "error": self.webcam.error}

    def api_search(self, text, source="discogs", size=""):
        return albums.search(text, source, size)

    def _lengths(self, info, before):
        """Track lengths a Discogs listing lacks, fetched without holding anyone up. Sides edited meanwhile are left alone."""
        try:
            albums.borrow_lengths(info)
        except (OSError, ValueError) as e:
            logging.info("track lengths not fetched: %s", e)
            return
        finally:
            with self.lock:
                if self.seeking == info["id"]:
                    self.seeking = None
                    self.version += 1        # so the window looks again, found or not
        with self.lock:
            album = self.state["album"]
            if album["release"] != info["id"] or not any(t["length"] for s in info["sides"] for t in s["tracks"]):
                return
            for old, new in zip(album["sides"], info["sides"]):       # times typed while these were being fetched stay
                for had, got in zip(old["tracks"], new["tracks"]):
                    if had.get("typed"):
                        got.update(length=had["length"], typed=True)
            album["sides"] = info["sides"]
            for i, sid in enumerate(self.state["sides"]):
                if sid in before and not self.busy():
                    side = self.side(sid)
                    if self._splits(side) == before[sid]:
                        self._apply(side, self._at(i))
            self._save()

    def _splits(self, side):
        return json.dumps([side.meta.get(k) for k in ("start", "end", "cuts", "names")])

    def api_choose(self, id):
        self._idle_only()
        info = albums.release(id)
        image = albums.cover(info)
        with self.lock:
            self.state["album"] = {"artist": info["artist"], "title": info["title"],
                                   "year": info["year"], "release": info["id"],
                                   "sides": info["sides"], "flat": info["flat"],
                                   "info": info.get("info", {})}
            if image:
                self.cover_path().write_bytes(image)
            else:
                self.cover_path().unlink(missing_ok=True)
            for i, sid in enumerate(self.state["sides"]):
                position = self._at(i)
                self._apply(self.side(sid), position)
            seek = id.startswith("d:") and any(t["length"] is None for s in info["sides"] for t in s["tracks"])
            self.seeking = info["id"] if seek else None
            self._save()
            before = {sid: self._splits(self.side(sid)) for sid in self.state["sides"]}
        if seek:
            threading.Thread(target=self._lengths, args=(json.loads(json.dumps(info)), before), daemon=True).start()

    def api_links(self):
        """Find the Discogs and Wikipedia pages of the album that is open, and keep them with it."""
        with self.lock:
            album = dict(self.state["album"])
        if not album.get("title", "").strip():
            return
        found = links.find(album)
        with self.lock:
            if links.key(self.state["album"]) == found["for"]:     # not if another album was chosen meanwhile
                self.state["album"]["links"] = found
                self._save()

    def api_link(self, kind):
        """Show one of the album's pages in a small window of its own, as MiniDisc Manager does."""
        with self.lock:
            url = links.ok((self.state["album"].get("links") or {}).get("wiki" if kind == "wiki" else "discogs"))
        if not url:
            raise RuntimeError("There is no page to open yet.")
        self._show_page(url, ("Wikipedia" if kind == "wiki" else "Discogs") + " - Needledrop")

    def _show_page(self, url, title):
        if not self.window:
            return webbrowser.open(url)
        import webview
        try:
            if self.pages:                       # the window is still open: show the new page in it
                self.pages.load_url(url)
                self.pages.set_title(title)
                return self.pages.restore()
            placed = winpos.load(DATA / "page-window.json")
            window = webview.create_window(title, url=url, width=900, height=720)

            def closing():
                winpos.save(window, DATA / "page-window.json")
                self.pages = None
            window.events.closing += closing
            if placed:
                window.events.shown += lambda: winpos.restore(window, placed)
            self.pages = window
        except Exception:
            logging.exception("page window")
            webbrowser.open(url)

    # ---- the record crate in a window of its own
    def api_crate_window(self):
        """Open the crate's window, or bring it back. False where there are no windows (a browser)."""
        if not self.window:
            return False
        import webview
        window = self.crate_window
        if window:
            window.show()
            hwnd = winpos._handle(window)
            if ctypes.windll.user32.IsIconic(hwnd):
                ctypes.windll.user32.ShowWindow(hwnd, 9)          # out of the taskbar, the same size as before
            window.evaluate_js("void Crate.open()")               # newly saved albums
            return True
        placed = winpos.load(DATA / "crate-window.json")
        window = webview.create_window("Record crate - Needledrop", html=page(crate=True), js_api=Bridge(self),
                                       width=960, height=780, min_size=(640, 520), background_color="#17151a")

        def closing():
            winpos.save(window, DATA / "crate-window.json")
            if self.quitting:
                return True
            window.hide()                  # hidden, ready to come back quickly; its record stops
            # not from here: the window is waiting on this answer, so it cannot be asked anything yet
            threading.Thread(target=window.evaluate_js, args=("void Crate.stop()",), daemon=True).start()
            return False
        window.events.closing += closing
        if placed:
            window.events.shown += lambda: winpos.restore(window, placed)
        self.crate_window = window
        return True

    def api_crate_hide(self):
        if self.crate_window:
            winpos.save(self.crate_window, DATA / "crate-window.json")
            self.crate_window.hide()

    def api_hush(self, keep=""):
        """This PC is about to play from one window (or a speaker takes over): the other falls silent."""
        if not self.crate_window:
            return
        for name, window in (("main", self.window), ("crate", self.crate_window)):
            if name != keep and window:
                try:
                    window.evaluate_js("void hush()")
                except Exception:
                    logging.exception("hush")

    def shut(self):
        """The main window has gone: close the others, so that the program ends."""
        self.quitting = True
        for window in (self.crate_window, self.pages):
            if window:
                try:
                    window.destroy()
                except Exception:
                    logging.exception("closing a window")

    def api_details(self):
        """Fetch the facts for an album chosen before they were kept. Splits are left alone."""
        rid = self.state["album"]["release"]
        if rid:
            facts = albums.release(rid).get("info", {})
            with self.lock:
                if self.state["album"]["release"] == rid and facts:
                    self.state["album"]["info"] = facts
                    self._save()

    def api_album(self, artist, title, year):
        with self.lock:
            self.state["album"].update(artist=artist, title=title, year=year)
            self._save()

    def api_length(self, side, track, seconds):
        """A track time typed from the sleeve where the look-up had none. 0 takes it away again."""
        with self.lock:
            album = self.state["album"]
            item = album["sides"][int(side)]["tracks"][int(track)]
            if item["length"] and not item.get("typed"):
                raise RuntimeError("That track already has a listed time.")
            seconds = float(seconds)
            if not 0 <= seconds <= 3600:
                raise RuntimeError("Give a time of up to an hour.")
            item.update(length=seconds or None, typed=bool(seconds))
            self._save()

    def api_edit(self, id, start, end, cuts, names, off=None):
        with self.lock:
            side = self.side(id)
            start = max(0.0, float(start))
            end = min(side.seconds, float(end))
            side.meta.update(start=start, end=end,
                             cuts=sorted(float(c) for c in cuts if start < c < end),
                             names=[str(n) for n in names])
            if off is not None:
                side.meta["off"] = [bool(x) for x in off]
            side.save()
            self._save()

    def api_redetect(self, id):
        with self.lock:
            names = self.side(id).meta["names"]
            side = self.side(id)
            self._apply(side, self._at(self.state["sides"].index(id)))
            if not side.meta["names"]:
                side.meta["names"] = names
                side.save()
            self._save()

    def api_move(self, id, step):
        with self.lock:
            sides = self.state["sides"]
            i = sides.index(id)
            j = min(len(sides) - 1, max(0, i + int(step)))
            if i != j and not self.state["album"].get("flat"):      # the two change places on the record too
                first, second = self._at(i), self._at(j)
                for sid, position in ((sides[i], second), (sides[j], first)):
                    side = self.side(sid)
                    side.meta["position"] = position
                    side.save()
            sides[i], sides[j] = sides[j], sides[i]
            self._save()

    def api_delete(self, id):
        self._idle_only()
        with self.lock:
            self.side(id)                            # it must be one of this album's sides
            for i in range(len(self.state["sides"])):
                self._at(i)                          # the others stay the sides they were
            self.state["sides"].remove(id)           # taken off the album only: raw recordings are never deleted
            self._save()

    def api_new_album(self):
        """Files the current album and starts an empty one. Raw recordings are always kept."""
        self._idle_only()
        with self.lock:
            self._file_album()
            self.state["sides"] = []
            self.state["album"] = self._blank()
            self.cover_path().unlink(missing_ok=True)
            self._save()

    # ---- MiniDisc Manager: it keeps mdm-host.json fresh while it can take an album, and reads to-md.json
    def _mdm_there(self):
        try:
            return time.time() - (DATA / "mdm-host.json").stat().st_mtime < 8
        except OSError:
            return False

    def _to_md(self, artist, album, folder, tracks, surround_files, temporary=""):
        cover = Path(folder) / "cover.jpg"
        request = {"time": time.time(), "artist": artist, "album": album, "cover": str(cover) if cover.exists() else "",
                   "tracks": [{"path": str(path), "surround": str(wide or "")} for path, wide in zip(tracks, surround_files)]}
        # the album's own Discogs and Wikipedia pages (not a search page), so they need not be looked for again
        found = self.state["album"].get("links") or {}
        if found.get("for") == links.key(self.state["album"]):
            request["links"] = {k: found[k] for k in ("discogs", "wiki") if found.get(k) and found.get(k + "_kind") != "search"}
        if temporary:
            request["temporary"] = temporary          # MiniDisc Manager removes these once they are on the disc
        if not getattr(self, "window", None):
            self._write_md(request)
            return
        self.spoken.clear()
        threading.Thread(target=self._hand_over, args=(request,), daemon=True).start()

    def api_spoken(self):
        """The window has nothing more to say: it may hand over and close."""
        self.spoken.set()

    def _write_md(self, request):
        ctypes.windll.user32.AllowSetForegroundWindow(-1)          # so that MiniDisc Manager may come to the front
        request["time"] = time.time()
        temp = DATA / "to-md.tmp"
        temp.write_text(json.dumps(request), "utf-8")
        temp.replace(DATA / "to-md.json")
        logging.info("sent to MiniDisc Manager: %d tracks of %s - %s", len(request["tracks"]), request["artist"], request["album"])

    def _hand_over(self, request):
        """Once MiniDisc Manager has taken the album: bring it to the front and close, so it is
        plain where to carry on. If it has not taken it (busy with something else), stay open."""
        self.spoken.wait(45)                          # the last spoken prompt is not cut off
        self._write_md(request)
        deadline = time.time() + 8
        while (DATA / "to-md.json").exists() or self.busy():
            if time.time() > deadline:
                return
            time.sleep(0.25)
        try:                                          # only the window in front may pass the front on
            handle = json.loads((DATA / "mdm-host.json").read_text("utf-8")).get("window")
            if handle:
                user32 = ctypes.windll.user32
                if user32.IsIconic(ctypes.c_void_p(handle)):
                    user32.ShowWindow(ctypes.c_void_p(handle), 9)
                user32.SetForegroundWindow(ctypes.c_void_p(handle))
        except (OSError, ValueError, AttributeError):
            logging.exception("bringing MiniDisc Manager forward")
        logging.info("closing: MiniDisc Manager has the album")
        self.window.destroy()

    def api_send_md(self):
        """An album that is already saved goes to MiniDisc Manager as it is."""
        with self.lock:
            self._idle_only()
            album = dict(self.state["album"])
            saved = self._saved_as(sum(self._ticked(self.side(sid).meta) for sid in self.state["sides"]))
            root = Path(self.state["settings"]["folder"] or music_folder())
        if not saved:
            raise RuntimeError("Press Save Tracks (PC) first.")
        if not self._mdm_there():
            raise RuntimeError("Open MiniDisc Manager first.")
        folder = root / saved["folder"]
        tracks = player.track_files(folder)
        wide = next((player.version_dir(folder, v) for v in ("7.1", "5.1") if v in saved["versions"]), None)
        by_name = {p.stem: p for p in player.track_files(wide)} if wide else {}
        self._to_md(album["artist"].strip() or "Unknown artist", album["title"].strip() or "Unknown album", folder,
                    tracks, [by_name.get(p.stem) for p in tracks])

    def api_export(self, md=False, only=False):
        """Start saving the tracks in the background; progress shows up in api_status."""
        with self.lock:
            self._idle_only()
            s, album = self.state["settings"], self.state["album"]
            artist = album["artist"].strip() or "Unknown artist"
            title = album["title"].strip() or "Unknown album"
            folder = Path(s["folder"] or music_folder()) / export.safe(artist) / export.safe(title)
            temporary = ""
            if only:                      # for the disc alone: nothing goes into the music folder
                if not self._mdm_there():
                    raise RuntimeError("Open MiniDisc Manager first.")
                md = True
                temporary = DATA / "md-only" / time.strftime("%Y%m%d-%H%M%S")
                for old in (DATA / "md-only").glob("*"):          # left by a write that never happened
                    if time.time() - old.stat().st_mtime > 24 * 3600:
                        shutil.rmtree(old, ignore_errors=True)
                folder = temporary / export.safe(artist) / export.safe(title)
                temporary = str(temporary)
            cover = self.cover_path().read_bytes() if self.cover_path().exists() else None
            found = (export.suggest([self.side(sid) for sid in self.state["sides"]])
                     if s["level"] in ("up", "each") else None)
            jobs, gains = [], []
            for number, sid in enumerate(self.state["sides"]):
                side = self.side(sid)
                m = side.meta
                edges = [m["start"], *m["cuts"], m["end"]]
                for i, (a, b) in enumerate(zip(edges, edges[1:])):
                    if i < len(m.get("off", [])) and m["off"][i]:   # unticked: not saved
                        continue
                    name = m["names"][i] if i < len(m["names"]) else ""
                    jobs.append((side, a, b, name))
                    gains.append(0.0 if not found else
                                 found["sides"][number]["gain"] if s["level"] == "each" else found["gain"])
            if not jobs:
                raise RuntimeError("Tick at least one track to save." if self.state["sides"] else "Record a side first.")
            tracks = [(side, a, b, {"title": name.strip() or f"Track {n}", "artist": artist,
                                    "album": title, "year": album["year"], "number": n,
                                    "total": len(jobs)})
                      for n, (side, a, b, name) in enumerate(jobs, 1)]
            self.cancel.clear()
            self.job = {"done": False, "text": "Saving…", "fraction": 0.0, "error": "",
                        "folder": str(folder), "md": bool(md), "temporary": temporary, "count": len(tracks), "surround": s["surround"], "gain": max(gains),
                        # for the progress window
                        "names": [t[3]["title"] for t in tracks], "stage": "save", "track": 0, "step": "", "part": 0.0}
            threading.Thread(target=self._save_tracks, daemon=True,
                             args=(tracks, folder, s["kind"], s["surround"], cover, export.QUALITY_16.get(s["format"]), gains)).start()

    def _save_tracks(self, tracks, folder, kind, mode, cover, rate16=None, gains=None):
        gains = gains or [0.0] * len(tracks)
        job = self.job
        try:
            files, wide = [], []
            share = 0.1 if mode else 1.0       # the surround copies take nearly all the time
            for n, (side, a, b, tags) in enumerate(tracks):
                if self.cancel.is_set():
                    raise surround.Cancelled("Cancelled.")
                job.update(text=f"Saving track {n + 1} of {len(tracks)}", fraction=share * n / len(tracks), track=n)
                gain = gains[n]
                files.append(export.export_16(side, a, b, folder, kind, rate16, tags, cover, gain) if rate16
                             else export.export_track(side, a, b, folder, kind, tags, cover, gain))
            if cover:
                (folder / "cover.jpg").write_bytes(cover)
            if mode:
                for n, ((side, a, b, tags), path) in enumerate(zip(tracks, files)):
                    def progress(step, f, n=n, name=tags["title"]):
                        key = next((k for k, v in surround.STEPS.items() if v == step), step)
                        job.update(stage="surround", track=n, step=key, part=f,
                                   text=f"Making {mode}: track {n + 1} of {len(tracks)}, {name} ({step})",
                                   fraction=share + (1 - share) * (n + f) / len(tracks))
                    progress("starting", 0.0)
                    with tempfile.TemporaryDirectory(prefix="needledrop-") as tmp:
                        if kind == "mp3" and not side.meta["dsd"]:     # work from lossless
                            path = export.export_track(side, a, b, Path(tmp), "flac", tags, gain=gains[n])
                        wide.append(surround.make(path, folder, mode, tags, cover, progress, self.cancel))
            # only now that everything is written: the earlier save of these tracks goes, and the new files take its names
            files, wide = export.replace_older(files), export.replace_older(wide)
            if not job.get("temporary"):
                self._drop_unticked(files + wide)
            if job.get("md"):
                first = tracks[0][3]
                self._to_md(first["artist"], first["album"], folder, files, wide if mode else [None] * len(files), job.get("temporary", ""))
            job.update(done=True, fraction=1.0)
            with self.lock:
                self._save()                    # so the window learns the album is now saved
        except surround.Cancelled:
            job.update(done=True, error="Cancelled. Files already saved have been kept.")
        except Exception as e:
            job.update(done=True, error=str(e) or type(e).__name__)

    def _drop_unticked(self, written):
        """After saving again with fewer tracks: the files this album wrote last time that are not part of this save are removed."""
        with self.lock:
            album = self.state["album"]
            new = {str(p) for p in written}
            folders = {str(Path(p).parent) for p in written}
            keep = []
            for old in album.get("written", []):
                if old in new:
                    continue
                if str(Path(old).parent) not in folders:       # another format or folder: left alone
                    keep.append(old)
                    continue
                try:
                    Path(old).unlink(missing_ok=True)
                except OSError:                                 # open in another program: it stays
                    keep.append(old)
            album["written"] = keep + sorted(new)

    # ---- playing on the TV or Sonos
    def _root(self):
        return Path(self.state["settings"]["folder"] or music_folder())

    def api_devices(self, refresh=False):
        return self.player.devices(refresh)

    def api_library(self):
        return player.library(self._root())

    def _saved_album(self, folder):
        root = self._root().resolve()
        album = (root / folder).resolve()
        if not album.is_dir() or not album.is_relative_to(root):
            raise RuntimeError("That album is no longer in the music folder.")
        return album

    def api_crate(self):
        """A sleeve for every saved album, for the record crate."""
        out = []
        for entry in self.api_library():
            try:
                album = self._saved_album(entry["folder"])
                out.append(crate.sleeve(entry, album, *self._side_counts(album)))
            except Exception:
                logging.exception("left out of the crate: %s", entry["folder"])
        return out

    def api_turntable(self, folder, deck):
        album = self._saved_album(folder)
        return crate.turntable(album, self._side_counts(album)[1], deck)

    def api_pc(self, folder, at=0):
        """The next stretch of a saved album, for playing on this PC."""
        files = player.track_files(self._saved_album(folder))
        if not files:
            raise RuntimeError("There are no saved tracks to play.")
        data, marks, total = player.pc_piece(files, at)
        return {"audio": base64.b64encode(data).decode(), "marks": marks, "total": total,
                "titles": [f.stem for f in files]}

    def api_play(self, folder, version, device, track=0):
        root = self._root().resolve()
        album = (root / folder).resolve()
        if not album.is_dir() or not album.is_relative_to(root) or version not in ("Stereo", "5.1", "7.1"):
            raise RuntimeError("That album is no longer in the music folder.")
        self.sent = folder
        self.api_hush()                          # nothing carries on playing on this PC
        self.player.play(album, version, device, track, *self._side_counts(album),
                         deck=self.state["settings"]["tv_deck"])

    def _side_counts(self, album):
        """(tracks on each side, release details), from the recording this saved album came from (the one open now, or a filed one)."""
        named = lambda a: (export.safe(a.get("artist", "").strip() or "Unknown artist"),
                           export.safe(a.get("title", "").strip() or "Unknown album"))
        with self.lock:
            known = [(self.state["album"], self.state["sides"]), *((a, s) for _, a, s in self._filed())]
            for details, sides in known:
                if sides and named(details) == (album.parent.name, album.name):
                    try:
                        counts = [c for c in (self._ticked(engine.Side.load(DATA / "captures", s).meta) for s in sides) if c]
                        return counts, {"Released": details.get("year", ""), **details.get("info", {})}
                    except (OSError, ValueError, KeyError):
                        break
        return [], {}

    def api_player(self, action, value=0):
        self.player.control(action, value)

    # ---- settings
    def api_info(self):
        captures = DATA / "captures"
        used = sum(f.stat().st_size for f in captures.rglob("*") if f.is_file()) if captures.is_dir() else 0
        return {"discogs": bool(discogs.token()), "all_gb": used / 1e9}

    def api_discogs_token(self, text):
        return {"user": discogs.set_token(text)}

    def api_discogs_page(self):
        webbrowser.open("https://www.discogs.com/settings/developers")

    def api_cancel(self):
        self.cancel.set()

    def api_open(self, folder):
        root = Path(self.state["settings"]["folder"] or music_folder()).resolve()
        target = Path(folder).resolve()
        if target.is_dir() and target.is_relative_to(root):
            os.startfile(target)

    def api_browse(self):
        if self.window:
            import webview
            chosen = self.window.create_file_dialog(webview.FOLDER_DIALOG)
            if chosen:
                self.api_settings({"folder": chosen[0]})


def dispatch(app, name, args):
    """Run one request from the window. Always returns {"ok": ...} or {"error": text}."""
    fn = getattr(app, "api_" + name, None)
    if name not in ("status", "state", "spoken", "clip", "cover", "scan", "webcam", "speak", "voices", "pc", "level", "crate", "hush"):
        logging.info("request %s %s", name, "" if name in ("edit", "discogs_token") else args)     # never the token
    try:
        if not fn:
            raise RuntimeError(f"Unknown request {name}")
        return {"ok": fn(**(args or {}))}
    except Exception as e:
        logging.exception("request %s failed", name)
        text = str(e.args[0] if isinstance(e, KeyError) and e.args else e)
        return {"error": text or type(e).__name__}


class Bridge:
    """What the window calls directly: no network involved."""

    def __init__(self, app):
        self._app = app

    def call(self, name, args=None):
        return dispatch(self._app, str(name), args)


def diary(app):
    """Note what the recorder is doing, so a problem can be traced afterwards."""
    last, loudest, due = None, -99.0, 0.0
    while True:
        s = app.recorder.status()
        now = time.time()
        loudest = max(loudest, s["db"])
        if (s["state"], s["message"]) != last:
            last = (s["state"], s["message"])
            logging.info("%s: %s", *last)
            due = now + 10
        elif s["state"] != "idle" and now >= due:
            logging.info("%s, loudest level in the last 10 s: %.1f dB, clipped=%s", s["state"], loudest,
                         s["clipped"])
            loudest, due = -99.0, now + 10
        time.sleep(0.25)


def page(crate=False):
    read = lambda name: (HERE / name).read_text("utf-8")
    html = (read("index.html").replace("/*__LANG__*/", read("i18n.js") + "\n" + read("lang.js") + "\n" + read("lang_help.js"))
            .replace("/*__CRATE__*/", read("crate.js")))
    if crate:                                             # the crate's own window: the same page, showing only the crate
        html = html.replace("<body>", '<body class="cratewin">', 1)
    return html.replace("__TOKEN__", TOKEN)


def serve(app, port=0):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, code, body, kind="application/json", extra=()):
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for k, v in extra:
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _local(self):
            return self.headers.get("Host", "").split(":")[0] == "127.0.0.1"

        def do_GET(self):
            path = self.path.partition("?")[0]
            if not self._local():
                return self._send(403, b"")
            if path == "/":
                return self._send(200, page().encode(), "text/html; charset=utf-8")
            self._send(404, b"")

        def do_POST(self):
            if not self._local() or self.headers.get("X-Token") != TOKEN:
                return self._send(403, b"")
            try:
                args = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            except ValueError:
                return self._send(400, b"")
            result = dispatch(app, self.path.strip("/"), args)
            self._send(200, json.dumps(result).encode())

    # Windows sometimes refuses to hand out a port of its own choosing (10013), so have others ready
    for candidate in (port, 8731, 18731, 28731, 38731, 42731):
        try:
            server = ThreadingHTTPServer(("127.0.0.1", candidate), Handler)
            break
        except OSError as e:
            failed = e
    else:
        raise failed
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def _ui_test(window, out):
    def look():
        return window.evaluate_js("[document.getElementById('msg').textContent,"
                                  "document.getElementById('go').textContent,"
                                  "document.getElementById('dL').textContent,"
                                  "document.getElementById('folder').textContent]")
    time.sleep(5)
    seen = [look()]
    window.evaluate_js("document.getElementById('go').click()")
    time.sleep(6)
    seen.append(look())
    window.evaluate_js("document.getElementById('go').click()")
    time.sleep(3)
    seen.append(look())
    out.write_text(json.dumps(seen), "utf-8")
    window.destroy()


def main():
    if sys.argv[1:2] == ["--parts-test"]:         # checks an installed build: <barcode photo> <result file>
        import cv2
        result = {"barcode": barcode.read(sys.argv[2]), "camera": cv2.__version__,
                  "voice": len(voice.Voice(Path(sys.argv[3]).parent).speak("Ready.", ""))}
        Path(sys.argv[3]).write_text(json.dumps(result), "utf-8")
        return
    if sys.argv[1:2] == ["--surround-test"]:      # checks an installed build: <stereo file> <folder>
        tags = {"title": "t", "artist": "a", "album": "b", "year": "", "number": 1, "total": 1}
        surround.make(sys.argv[2], sys.argv[3], "7.1", tags, None, lambda s, f: None, threading.Event())
        return
    ctypes.windll.kernel32.CreateMutexW(None, False, "NeedledropSingleInstance")
    if ctypes.windll.kernel32.GetLastError() == 183:
        ctypes.windll.user32.MessageBoxW(None, "Needledrop is already open.", "Needledrop", 0x40)
        return
    import webview
    DATA.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=DATA / "app.log", level=logging.INFO, encoding="utf-8",
                        format="%(asctime)s %(message)s")
    logging.info("started")
    app = App()
    if "--new" in sys.argv[1:]:                    # opened by MiniDisc Manager: an empty album (the last one is kept under Open album)
        app.api_new_album()
        app.state["settings"]["mdm_language"] = ""      # MiniDisc Manager's language applies again
    threading.Thread(target=diary, args=(app,), daemon=True).start()
    placed = winpos.load(DATA / "window.json")          # the size it was last time
    app.window = webview.create_window("Needledrop", html=page(), js_api=Bridge(app),
                                       width=1280, height=820, min_size=(980, 620), maximized=not placed,
                                       background_color="#17151a")

    def closing():
        if app.recorder.state == "recording":
            if ctypes.windll.user32.MessageBoxW(
                    None, "A side is still recording. Stop and save it, then close?",
                    "Needledrop", 0x34) != 6:
                return False
        if app.busy():
            if ctypes.windll.user32.MessageBoxW(
                    None, "Tracks are still being saved. Stop and close?", "Needledrop", 0x34) != 6:
                return False
            app.cancel.set()
        logging.info("window closed")
        winpos.save(app.window, DATA / "window.json")
        app.player.close()
        app.webcam.stop()
        app.recorder.stop(finish=True)
        return True

    app.window.events.closing += closing
    app.window.events.closed += app.shut
    if placed:
        app.window.events.shown += lambda: winpos.restore(app.window, placed)
    if sys.argv[1:2] == ["--ui-test"]:           # press the real buttons, save what the window said
        webview.start(_ui_test, (app.window, Path(sys.argv[2])))
    else:
        webview.start()


if __name__ == "__main__":
    main()
