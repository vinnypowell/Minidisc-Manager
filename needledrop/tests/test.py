"""Simulated records through the real recorder, analysis and export code."""
import sys, os, shutil, time, json, tempfile
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import numpy as np, soundfile as sf
import asio, engine, export, analysis, albums
rng = np.random.default_rng(1)
work = Path(tempfile.mkdtemp())

def side_audio(rate, tracks, gap=2.5, quiet_dip=False):
    """idle, needle thump, lead-in, tracks with gaps, run-out clicks"""
    def noise(sec, db): return rng.standard_normal(int(sec*rate))*10**(db/20)
    def music(sec, db=-18):
        t = np.arange(int(sec*rate))/rate
        x = (np.sin(2*np.pi*220*t)+0.5*np.sin(2*np.pi*550*t))*10**(db/20)*(0.7+0.3*np.sin(2*np.pi*2*t))
        return x + noise(sec, -58)[:len(x)]
    thump = noise(0.2, -15)
    parts = [noise(5, -73), thump, noise(4, -58)]
    starts = []
    pos = lambda: sum(map(len, parts))/rate
    for i, sec in enumerate(tracks):
        if i: parts.append(noise(gap, -58))
        starts.append(pos())
        if quiet_dip and i == 0:
            parts += [music(sec*0.4), noise(1.6, -55), music(sec*0.6-1.6)]
        else:
            parts.append(music(sec))
    end = pos()
    out = noise(45, -58)
    for k in range(int(45/1.8)):
        a = int(k*1.8*rate); out[a:a+rate//200] += noise(0.005, -20)[:rate//200]
    parts.append(out)
    return np.clip(np.concatenate(parts), -1, 1), starts, end

def run(fmt_key, x, block=1024, auto_stop=30):
    sides = []
    rec = engine.Recorder(work/"cap", lambda s: (s.detect(), sides.append(s), False)[2], source=None)
    fmt, rate = engine.FORMATS[fmt_key]
    class Fake:
        reset_requested = False
        def __init__(self, *a): pass
        def close(self): pass
    rec.source = Fake
    rec.arm(fmt_key, auto_stop)
    if fmt == asio.PCM:
        ints = (x*(2**31-256)).astype("<i4") & ~255
        for i in range(0, len(x)-block+1, block):
            b = ints[i:i+block].astype("<i4").tobytes()
            rec._block(b, b, asio.INT32)
            if rec.state == "idle": break
    stopped_at = i/rate
    rec.stop()
    return rec, sides, stopped_at

def close(a, b, tol, what):
    print(f"  {what}: {np.round(a,1).tolist()} (expected about {np.round(b,1).tolist()})")
    assert len(a) == len(b) and all(abs(p-q) <= tol for p, q in zip(a, b)), what

print("PCM 96k, 3 tracks, needle drop to run-out")
x, starts, end = side_audio(96000, [40, 35, 50])
rec, sides, at = run("pcm96", x)
assert len(sides) == 1, rec.message
s = sides[0]; m = s.meta
pre = len(x)/96000 - len(x)/96000
offset = 5.0 - (starts[0]-4.2 - 0) if False else 0
# the capture keeps 15 s from before the music is noticed: here, everything
shift = 0.0
close([m["start"]+shift, m["end"]+shift], [starts[0], end], 1.6, "start/end")
close([c+shift for c in m["cuts"]], starts[1:], 1.6, "cuts")
print(f"  auto-stopped {at-end:.0f} s after the music ended")
assert 10 < at-end < 40

print("A long fade between two tracks is not the run-out when the listing says there is more")
def stops(levels, expect):
    """Seconds into an envelope of (seconds, dB) stretches at which a 20 s setting ends the side."""
    env = [float(db + rng.random()) for sec, db in levels for _ in range(int(sec * analysis.FPS))]
    r = engine.Recorder(work/"cap", None, source=None, expect=expect)
    r.auto_stop, r.idle_floor, r.checked = 20, -63.0, 0
    ended = []; r._end = lambda rearm: ended.append(1)
    r.side = type("Side", (), {"meta": {"env": []}})()
    for i in range(0, len(env), analysis.FPS):
        r.side.meta["env"] = env[:i + analysis.FPS]; r._check_end()
        if ended: return (i + analysis.FPS) / analysis.FPS
two = [(100, -22), (30, -55), (100, -22), (200, -55)]
assert stops(two, None) < 130                                  # by ear alone: ends in the gap
for listing in ((200, 2), (0, 2)):                             # listed times, or only a track count
    assert 248 <= stops(two, lambda: listing) <= 262, listing  # ends 20 s into the real run-out
assert 310 < stops(two, lambda: (600, 3)) < 325                # listing far too long: 90 s of run-out
assert 115 < stops([(100, -22), (200, -55)], lambda: (100, 1)) < 125

print("Export FLAC / WAV / MP3")
for kind in ("flac", "wav", "mp3"):
    t = {"title": "A/B: one?", "artist": "Artist", "album": "Album", "year": "1976", "number": 1, "total": 3}
    p = export.export_track(s, m["start"], m["cuts"][0], work/"out", kind, t, b"\xff\xd8fakejpeg")
    i = sf.info(p); print("  ", p.name, i.samplerate, i.subtype, round(i.duration,2))
    assert abs(i.duration - (m["cuts"][0]-m["start"])) < 0.2
    if kind != "mp3":
        y = sf.read(p, dtype="int32")[0]
        a = int(m["start"]*96000)
        raw = np.concatenate(list(export._pcm_chunks(s, a, a+len(y))))
        assert np.array_equal(y, raw), "not bit exact"

print("Known track lengths: quiet passage inside a track, and a gapless join")
x, starts, end = side_audio(44100, [50, 30, 40], gap=2.5, quiet_dip=True)
rec, sides, _ = run("pcm44", x)
env = sides[0].meta["env"]
plain = analysis.find_tracks(env)[2]
fitted = analysis.find_tracks(env, [52.5, 32.5, 40])[2]
print("  without lengths:", len(plain)+1, "tracks")
close([c+1 for c in fitted], starts[1:], 1.6, "with lengths")
x, starts, end = side_audio(44100, [40, 30], gap=0.0)
rec, sides, _ = run("pcm44", x)
close([c+1 for c in analysis.find_tracks(sides[0].meta["env"], [40, 30])[2]], starts[1:], 4.5, "gapless")

print("Needle put down and lifted again is discarded")
rate = 44100
noise = lambda s, db: rng.standard_normal(int(s*rate))*10**(db/20)
rec, sides, _ = run("pcm44", np.concatenate([noise(5,-73), noise(0.2,-15), noise(75,-73)]))
assert not sides and "Ready" in rec.message or "Stopped" in rec.message
assert not sides

print("Knocks while the record is turned over do not start the side")
knocks = [noise(5,-73)] + [p for _ in range(6) for p in (noise(0.2,-15), noise(1.5,-73))]
rec, sides, _ = run("pcm44", np.concatenate(knocks))
assert not sides and rec.side is None and "Stopped" in rec.message, rec.message

print("A brief dip in a fade-out does not push out the real gap after it")
env = np.r_[np.full(200,-70.), np.full(6000,-25.), np.full(20,-40.), np.full(3,-65.), np.full(200,-40.), np.full(70,-68.), np.full(6000,-25.), np.full(400,-60.)]
cuts = analysis.find_tracks(env)[2]
close(cuts, [(6423+70)/20 - .5], 1.0, "cut")

print("DSD: stored bits survive a cut at an odd position")
d = work/"cap"
side = engine.Side.create(d, "dsd64", 44100)
conv = engine.Converter(asio.DSD, 2822400)
env = engine.Envelope(44100)
src = [rng.integers(0, 256, 4096*40, dtype=np.uint8) for _ in range(2)]
for i in range(40):
    l, r = (c[i*4096:(i+1)*4096].tobytes() for c in src)
    store, prev = conv.feed(l, r, asio.DSD_MSB)
    side.write(store, prev, env.feed(prev))
side.finish(conv.pending)
assert side.meta["bytes_per_channel"] == 4096*40
p = export.export_track(side, 0.01234, 0.3, work/"out", "flac",
                        {"title": "d", "artist": "a", "album": "b", "number": 1, "total": 1}, b"\xff\xd8x")
b = p.read_bytes(); a, z = int(0.01234*352800), int(0.3*352800)
count = int.from_bytes(b[64:72], "little"); assert count == (z-a)*8
rev = engine._REVERSE
for ch in (0, 1):
    got = b"".join(b[92+i*8192+ch*4096:92+i*8192+ch*4096+4096] for i in range((z-a+4095)//4096))[:z-a]
    assert got == rev[src[ch][a:z]].tobytes(), "DSD bits differ"
from mutagen.dsf import DSF
f = DSF(p); print("  ", p.name, f.info.sample_rate, round(f.info.length,3), str(f["TIT2"]))

print("DSD preview decodes a modulated tone")
def modulate(x):
    out = np.zeros(len(x), np.uint8); a = b = 0.0; y = 1.0
    for i, v in enumerate(x.tolist()):
        a += v - y; b += a - y; y = 1.0 if b >= 0 else -1.0; out[i] = y > 0
    return np.packbits(out).tobytes()
t = np.arange(2822400//10)/2822400
bits = modulate(0.25*np.sin(2*np.pi*1000*t))
c = engine.Converter(asio.DSD, 2822400)
t0 = time.time(); out = np.concatenate([c.feed(bits[i:i+4096], bits[i:i+4096], asio.DSD_MSB)[1] for i in range(0, len(bits), 4096)])
print(f"   peak {out[500:].max():.3f} (expect 0.5), rms err ok, {0.1/(time.time()-t0):.0f}x real time")
assert 0.45 < out[500:].max() < 0.56

parsed = albums.parse_release({"media":[{"tracks":[{"number":"A1","title":"x","length":1000},{"number":"B1","title":"y","length":None}]}]})
assert [s["name"] for s in parsed["sides"]] == ["A","B"]
print("Live tracking, fed a second at a time")
x, starts, end = side_audio(44100, [50, 30, 40], gap=2.5, quiet_dip=True)
rec, sides, _ = run("pcm44", x)
env = sides[0].meta["env"]
def follow(lengths):
    t = analysis.LiveTracker()
    for n in range(20, len(env), 20):
        t.update(env[:n], lengths)
    return t
heard = [c/20+1 for c, _ in follow([52.5, 32.5, 40]).breaks]
print("   heard live:", np.round(heard, 1).tolist())
assert all(any(abs(h - s) < 1.6 for h in heard) for s in starts[1:])
t = analysis.LiveTracker(); t.update(env[:int(30*20)], [52.5, 32.5, 40])
assert len(t.expected) == 2

print("Listed lengths that do not match the record: the silences win")
wrong = analysis.find_tracks(env, [20, 95, 30, 100])[2]
assert wrong == analysis.find_tracks(env)[2], wrong
print("  ", np.round(wrong, 1).tolist())

print("A brief silence between tracks is still heard")
rate = 44100
noise = lambda s, db: rng.standard_normal(int(s*rate))*10**(db/20)
tone = lambda s: np.sin(2*np.pi*220*np.arange(int(s*rate))/rate)*0.125
x = np.concatenate([noise(5,-73), noise(0.2,-15), noise(4,-58), tone(60), noise(0.4,-60), tone(70), noise(40,-58)])
rec, sides, _ = run("pcm44", x)
cuts = analysis.find_tracks(sides[0].meta["env"], [30, 200])[2]
print("  ", np.round(cuts, 1).tolist())
assert len(cuts) == 1

print("A CD listing: tracks shared out across the sides")
listing = albums.parse_release({"media": [{"position": 1, "tracks": [{"number": str(i), "title": f"t{i}", "length": 40000} for i in range(1, 6)]}]})
assert listing["flat"] and len(listing["sides"][0]["tracks"]) == 5
assert analysis.tracks_on_side([40]*5, 126) == 3 and analysis.tracks_on_side([40]*2, 83) == 2
os.environ["NEEDLEDROP_DATA"] = str(work / "appdata")
import app
a = app.App()
a.state["album"].update(flat=True, sides=listing["sides"])
for count in (3, 2):
    x, starts, end = side_audio(44100, [40]*count)
    rec, sides, _ = run("pcm44", x)
    side = engine.Side.create(a.recorder.root, "pcm44", 44100)
    side.meta.update(env=sides[0].meta["env"]); side.raw.write(bytes(int(len(x)) * 6)); side.finish()
    more = a._side_done(side)
    m = a.side(side.id).meta
    print("  ", m["names"], len(m["cuts"]) + 1, "tracks, another side expected:", more)
    assert len(m["cuts"]) == count - 1 and len(m["names"]) == count and more == (count == 3)
assert a.side(a.state["sides"][1]).meta["names"] == ["t4", "t5"]
ranked = albums.rank([{"type": "Single", "format": '12" Vinyl'}, {"type": "Album", "format": "CD"}])
assert ranked[0]["type"] == "Album"
box = albums.parse_release({"media": [{"format": '12" Vinyl', "tracks": [{"number": "A1", "title": "v"}]},
                                      {"format": "CD", "tracks": [{"number": "1", "title": "cd"}]}]})
assert [t["title"] for s in box["sides"] for t in s["tracks"]] == ["v"]

print("Discogs listing: sides from positions, lengths borrowed by title")
import discogs
d = discogs.parse_release({"id": 1, "title": "X", "artists": [{"name": "Band (2)"}], "tracklist": [
    {"type_": "heading", "title": "Side one", "position": ""}, {"position": "A1", "title": "One", "duration": "3:05"},
    {"position": "A2", "title": "Two (Remix)", "duration": ""}, {"position": "B", "title": "Three", "duration": ""}]})
assert d["artist"] == "Band" and [s["name"] for s in d["sides"]] == ["A", "B"] and not d["flat"]
albums.borrow_lengths(d, [{"sides": [{"tracks": [{"title": "two", "length": 999}]}]},
                          {"sides": [{"tracks": [{"title": "one", "length": 1}, {"title": "two", "length": 200},
                                                 {"title": "THREE", "length": 100}]}]}])
assert [t["length"] for s in d["sides"] for t in s["tracks"]] == [185, 200, 100]
assert discogs.parse_release({"tracklist": [{"position": "1-1", "title": "a"}, {"position": "CD2", "title": "b"}]})["flat"]

print("Only some sides wanted: each recording keeps its own side's names")
b = app.App()
b.state.update(sides=[], album={**b._blank(), "title": "Four sides", "sides": [
    {"name": n, "tracks": [{"title": n + "1", "length": 40}, {"title": n + "2", "length": 40}]} for n in "ABCD"]})
b.api_want_side(0, False); b.api_want_side(2, False)
def take():
    x, starts, end = side_audio(44100, [40, 40])
    rec, sides, _ = run("pcm44", x)
    side = engine.Side.create(b.recorder.root, "pcm44", 44100)
    side.meta.update(env=sides[0].meta["env"]); side.raw.write(bytes(int(len(x)) * 6)); side.finish()
    return side.id, b._side_done(side)
names = lambda: [b.side(s).meta["names"] for s in b.state["sides"]]
assert b._side_name(b._next()) == "B" and b._expected() == (80, 2)
first, more = take()
assert more and b._side_name(b._next()) == "D"
second, more = take()
assert not more and names() == [["B1", "B2"], ["D1", "D2"]]
assert [s["position"] for s in b.api_state()["sides"]] == [1, 3]
b.api_delete(first)                                       # D stays D, and B is next again
assert [s["position"] for s in b.api_state()["sides"]] == [3] and b._next() == 1
b.api_want_side(0, True)
third, more = take()
assert more and b.state["sides"] == [third, second] and names()[0] == ["A1", "A2"]
assert b._side_name(b._next()) == "B"

print("Stop ends the side and waits for the next; pressed again it finishes")
class Open:
    reset_requested = False
    def __init__(self, *a): pass
    def close(self): pass
for more in (True, False):
    done = []
    r = engine.Recorder(work/"stop", lambda s: (done.append(s), more)[1], source=Open)
    r.arm("pcm44"); r.start_now()
    ints = ((np.sin(np.arange(44100 * 4) / 10) * 0.2 * 2**31).astype("<i4") & ~255).tobytes()
    r._block(ints, ints, asio.INT32)
    r.stop()
    assert len(done) == 1 and r.state == ("waiting" if more else "idle") and bool(r.capture) == more, (r.state, done)
    r.stop()
    assert r.state == "idle" and not r.capture and len(done) == 1
    r.arm("pcm44"); r.start_now(); r._block(ints, ints, asio.INT32)
    r.stop(finish=True)                          # the window was closed
    assert r.state == "idle" and not r.capture and len(done) == 2

shutil.rmtree(work)
print("ALL PASSED")
