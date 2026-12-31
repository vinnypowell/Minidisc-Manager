"""Run the whole save-with-surround path on a short simulated side. Usage: surround_test.py <project dir>"""
import os, sys, shutil, tempfile, time
from pathlib import Path
work = Path(tempfile.mkdtemp())
os.environ["NEEDLEDROP_DATA"] = str(work / "data")
sys.path.insert(0, sys.argv[1])
import numpy as np, soundfile as sf
import app, engine, asio

a = app.App()
a.state["settings"].update(folder=str(work / "out"), surround="7.1")
rng = np.random.default_rng(2)
for fmt in ("pcm96", "dsd64"):
    side = engine.Side.create(a.recorder.root, fmt, 44100)
    if fmt == "pcm96":
        t = np.arange(96000 * 20) / 96000
        x = np.stack([np.sin(2*np.pi*220*t) + .3*rng.standard_normal(len(t)), np.sin(2*np.pi*330*t) + .3*rng.standard_normal(len(t))], 1) * .2
        i = (x * 2**31).astype("<i4")
        store, prev = engine.Converter(asio.PCM, 96000).feed(i[:, 0].tobytes(), i[:, 1].tobytes(), asio.INT32)
        side.write(store, prev, [])
    else:
        c = engine.Converter(asio.DSD, 2822400)
        noise = rng.integers(0, 256, 4096 * 700, np.uint8).tobytes()
        store, prev = c.feed(noise, noise, asio.DSD_MSB)
        side.write(store, prev, [])
    side.finish(c.pending if fmt == "dsd64" else (b"", b""))
    side.meta.update(start=0.0, end=side.seconds, cuts=[], names=[fmt]); side.save()
    a.state["sides"].append(side.id)
t0 = time.time()
a.api_export()
while a.busy():
    time.sleep(0.5)
job = a.job
assert not job["error"], job["error"]
folder = Path(job["folder"])
for p in sorted((folder / "7.1").iterdir()):
    i = sf.info(p)
    x = sf.read(p)[0]
    print("  ", p.name, i.channels, "ch", i.samplerate, round(i.duration, 1), "s; channel dB", (20*np.log10(np.sqrt((x**2).mean(0))+1e-9)).round().astype(int).tolist())
    assert i.channels == 8
assert len(list((folder / "7.1").iterdir())) == 2
print(f"   took {time.time()-t0:.0f} s")
a.api_export(); time.sleep(3); a.api_cancel()
while a.busy():
    time.sleep(0.5)
assert "Cancelled" in a.job["error"], a.job
# ticked tracks: only those are saved, numbered in order, and a second save drops what is no longer ticked
a.state["settings"].update(surround="")
first = a.state["sides"][0]
a.state["sides"] = [first]
def save():
    a.api_export()
    while a.busy():
        time.sleep(0.2)
    assert not a.job["error"], a.job["error"]
    return sorted(p.name for p in Path(a.job["folder"]).glob("*.flac"))
a.api_edit(first, 0.0, 20.0, [5, 10, 15], ["A", "B", "C", "D"])
shutil.rmtree(work / "out")
assert save() == ["01 A.flac", "02 B.flac", "03 C.flac", "04 D.flac"]
a.api_edit(first, 0.0, 20.0, [5, 10, 15], ["A", "B", "C", "D"], [False, True, False, False])
assert save() == ["01 A.flac", "02 C.flac", "03 D.flac"], save()
assert a.api_state()["saved"] and a._side_counts(Path(a.job["folder"]))[0] == [3]
a.api_edit(first, 0.0, 20.0, [5, 10, 15], ["A", "B", "C", "D"], [True] * 4)
try:
    a.api_export()
    raise AssertionError("saved with nothing ticked")
except RuntimeError as e:
    assert "Tick at least one" in str(e)
shutil.rmtree(work)
print("SURROUND PASSED")
