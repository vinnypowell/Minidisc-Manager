"""Album library, joining and serving, on short dummy tracks. No speaker is played to."""
import shutil, sys, tempfile, threading, urllib.request
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import numpy as np, soundfile as sf
import player

work = Path(tempfile.mkdtemp())
album = work / "music" / "Artist" / "Album"
for folder, ch in ((album, 2), (album / "7.1", 8), (album / "5.1", 6)):
    folder.mkdir(parents=True, exist_ok=True)
    for n, sec in ((1, 3), (2, 4)):
        t = np.arange(96000 * sec) / 96000
        sf.write(folder / f"0{n} Track.flac", np.tile(0.2 * np.sin(2 * np.pi * 300 * t)[:, None], (1, ch)), 96000, subtype="PCM_24")
(album / "01 Track (2).wav").write_bytes(b"")
lib = player.library(work / "music")
assert lib[0]["versions"] == ["Stereo", "7.1", "5.1"] and lib[0]["tracks"]["Stereo"] == ["01 Track", "02 Track"], lib
p = player.Player()
for version in ("Stereo", "5.1", "7.1"):
    out = work / version; out.mkdir()
    path, mime, marks, total = player.join(player.track_files(player.version_dir(album, version)), version, out, threading.Event())
    assert marks == [0.0, 3.0] and abs(total - 7) < 0.01 and path.stat().st_size > 1000
    print("  ", version, path.name, mime, path.stat().st_size, "bytes")
p._serve("127.0.0.1")
p._streams[path.name] = {"path": str(path), "total": path.stat().st_size, "mime": mime, "done": True, "failed": False}
url = f"http://127.0.0.1:{p.server.server_port}/{p._token}/{path.name}"
for attempt in range(5):
    try:
        r = urllib.request.urlopen(urllib.request.Request(url, headers={"Range": "bytes=10-29"}), timeout=10); break
    except OSError:
        if attempt == 4: raise
assert r.status == 206 and r.read() == path.read_bytes()[10:30]
p.server.shutdown(); p.server.server_close()
shutil.rmtree(work)
print("PLAYER PASSED")

# surround on Sonos goes track by track: a pretend speaker that moves on to the queued track
import time, mutagen
class Speaker:
    def __init__(self): self.uri = self.next = ""; self.ticks = 0; self.log = []
    def play_url(self, url, title, mime): self.uri, self.next, self.ticks = url, "", 0; self.log.append(("play", title))
    def set_next(self, url, title, mime): self.next = url; self.log.append(("queue", title))
    def current_uri(self): return self.uri
    def volume(self): return 20
    def status(self):
        self.ticks += 1
        if self.ticks > 2:
            if self.next: self.uri, self.next, self.ticks = self.next, "", 0
            else: return {"state": "ready", "seconds": 0}
        return {"state": "playing", "seconds": self.ticks}
work = Path(tempfile.mkdtemp()); album = work / "Artist" / "Album"; (album / "7.1").mkdir(parents=True)
for n in (1, 2, 3):
    sf.write(album / "7.1" / f"0{n} T{n}.flac", np.zeros((96000, 8)) + 0.01, 96000, subtype="PCM_24")
p = player.Player(); speaker = Speaker()
player.sonos.local_ip_towards = lambda ip: "127.0.0.1"
player.is_soundbar = lambda ip: True
p.found = [{"id": "sonos:1", "name": "x"}]
p._device = lambda ident: ("sonos", "1", speaker)
p.play(album, "7.1", "sonos:1", 0)
for _ in range(200):
    time.sleep(0.2)
    if p.now["state"] in ("stopped", "error"): break
assert p.now["state"] == "stopped", p.now
assert speaker.log == [("play", "Artist - 01 T1"), ("queue", "Artist - 02 T2"), ("queue", "Artist - 03 T3")], speaker.log
p.close(); p.server.shutdown(); p.server.server_close(); shutil.rmtree(work)
print("QUEUE PASSED")

# a TV's volume goes to the soundbar chosen for it
p = player.Player(); p.found = [{"id": "cast:1", "name": "TV (Cast)"}, {"id": "sonos:2", "name": "TV"}]
p.soundbar = lambda: "tv"
tv = object()
assert isinstance(p._volume("cast", tv), player.sonos.Speaker) and p._volume("sonos", tv) is tv
p.soundbar = lambda: ""
assert p._volume("cast", tv) is tv
print("VOLUME PASSED")

# surround on a TV: a growing stream that can be played before it is finished
work = Path(tempfile.mkdtemp()); album = work / "Artist" / "Album"
for v, ch in (("7.1", 8), ("5.1", 6)):
    (album / v).mkdir(parents=True)
    for n in (1, 2, 3):
        t = np.arange(48000 * 20) / 48000
        sf.write(album / v / f"0{n} T{n}.flac", np.tile(0.1 * np.sin(2 * np.pi * 300 * t)[:, None], (1, ch)), 48000, subtype="PCM_24")
class TV:
    url = ""
    def play_url(self, url, title, mime, *a, **k):
        assert mime == "application/x-mpegurl" and k.get("video")
        playlist = urllib.request.urlopen(url, timeout=10).read().decode()
        assert "seg00000.ts" in playlist
        import subprocess
        info = subprocess.run([player.spatial.FFMPEG, "-hide_banner", "-i", url.replace("index.m3u8", "seg00000.ts")], capture_output=True, text=True).stderr
        assert "h264" in info and "eac3" in info, info
        TV.url = url
        # until the TV is playing there is only a short head start, so it cannot begin part-way in
        time.sleep(3)
        lines = urllib.request.urlopen(url, timeout=10).read().decode().splitlines()
        made = sum(float(x[8:].rstrip(",")) for x in lines if x.startswith("#EXTINF:"))
        assert "#EXT-X-START:TIME-OFFSET=0,PRECISE=YES" in lines and made <= 24, (made, lines[:6])
        print("   waiting for the TV:", round(made, 1), "s made")
    def status(self): return {"state": "playing", "seconds": 25}
    def volume(self): return 30
    def control(self, *a): TV.url = ""
player.sonos.local_ip_towards = lambda ip: "127.0.0.1"
for version in ("7.1", "5.1"):
    p = player.Player(); tv = TV(); p.found = [{"id": "cast:1", "name": "x"}]
    p._device = lambda ident: ("cast", "1", tv)
    began = time.time(); p.play(album, version, "cast:1", 1)
    while p.now["state"] == "preparing" and time.time() - began < 60: time.sleep(0.2)
    time.sleep(3)
    assert p.now["state"] == "playing" and p.now["index"] == 2, p.now      # started at track 2, 25 s in = track 3
    print("  ", version, "stream playing after", round(time.time() - began - 3, 1), "s")
    folder = p._lv["job"].dir
    p.stop(); time.sleep(0.5)
    assert not Path(folder).exists(), "stream files left behind"
    p.close(); p.server.shutdown(); p.server.server_close()
shutil.rmtree(work)
print("STREAM PASSED")
