"""Find where the music starts and ends on a side, and where the tracks change.

Works on an envelope: one RMS level (dBFS) per 50 ms frame.
"""
import numpy as np

FPS = 20
MIN_TRACK = 15 * FPS


def _levels(env):
    live = env[env > -90]
    if not live.size:
        return -70.0, -30.0
    return float(np.percentile(live, 10)), float(np.percentile(live, 75))


def _runs(mask, bridge=2):
    """(start, end) of True runs, ignoring False blips of <= bridge frames (clicks)."""
    edges = np.flatnonzero(np.diff(np.r_[False, mask, False].astype(np.int8)))
    runs = []
    for s, e in zip(edges[::2], edges[1::2]):
        if runs and s - runs[-1][1] <= bridge:
            runs[-1][1] = int(e)
        else:
            runs.append([int(s), int(e)])
    return runs


def music_bounds(env):
    """(first, last) frame of music; needle thumps and run-out clicks are too short to count."""
    noise, music = _levels(env)
    thr = min(noise + 10, music - 18, -44.0)       # soft intros sit around -40
    w = FPS
    if env.size <= w:
        return 0, env.size
    dense = np.convolve(env > thr, np.ones(w) / w, "valid") > 0.7
    hits = np.flatnonzero(dense)
    if not hits.size:
        return 0, env.size
    first, last = int(hits[0]), int(hits[-1]) + w - 1
    # soft onset: walk back a little while still above the groove noise
    low = min(noise + 5, thr)
    i = first
    while i > 0 and first - i < 6 * FPS and env[i - 1] > low:
        i -= 1
    j = last
    while j < env.size - 1 and j - last < 6 * FPS and env[j + 1] > low:
        j += 1
    return max(0, i - FPS // 2), min(env.size, j + FPS)


def surface_noise(env, start, end):
    """The groove just before the music, or the quietest moments inside the side. Silence with
    the needle still up must not count: it is far quieter."""
    body = env[start:end]
    live = body[body > -90]
    noise = float(np.percentile(live, 0.5)) if live.size else -70.0
    lead = env[max(0, start - 2 * FPS):start]
    lead = lead[lead > -90]
    # if what comes "before" is nearly as loud as music, it is a soft intro, not the groove
    if lead.size >= FPS and np.median(lead) < _levels(body if body.size else env)[1] - 20:
        noise = max(noise, float(np.median(lead)))
    return noise


def silences(env, start, end, min_gap=1.2, resumed=False):
    """Frames where a new track begins, judged by ear alone: a long enough quiet stretch, or a
    short one that drops right down to the surface noise. resumed: only silences already over."""
    body = env[start:end]
    if body.size < 3 * FPS:
        return []
    noise = surface_noise(env, start, end)
    music = _levels(body)[1]
    quiet = min(noise + 8, music - 20)
    deep = min(noise + 10, music - 18)
    found = {}                                     # cut -> was it a long one
    for thr, shortest, long in ((quiet, min_gap * FPS, True), (deep, FPS // 4, False)):
        for s, e in _runs(body < thr):
            # live: wait for a few seconds of real sound afterwards, so run-out clicks don't count
            back = body[e:e + 4 * FPS]
            if e - s >= shortest and (not resumed or (back.size == 4 * FPS
                                                      and np.mean(back > noise + 4) > 0.8)):
                c = max(s, e - FPS // 2)
                found[c] = found.get(c, False) or long
    cuts = []
    # the long silences are placed first: a brief dip in a fade-out must not push out the real gap just after it
    for c in sorted(found, key=lambda c: (not found[c], c)):
        apart = MIN_TRACK if found[c] else 3 * MIN_TRACK       # a brief dip must be well clear
        if c >= apart and (resumed or body.size - c >= apart) and all(abs(c - other) >= apart for other in cuts):
            cuts.append(c)
    return [start + c for c in sorted(cuts)]


def lengths_fit(durations, seconds):
    """Do the listed track lengths add up to what was actually recorded?"""
    listed = sum(durations) + 2.0 * (len(durations) - 1)
    return abs(seconds - listed) <= max(20.0, 0.08 * listed)


def find_tracks(env, durations=None, min_gap=1.2):
    """Return (start, end, cuts) in seconds. durations: known track lengths for this side.

    When the listed lengths add up to the recording, they and the silences are used together: each
    break is a real gap near where the lengths put it. Lengths that don't add up are ignored.
    """
    env = np.asarray(env, dtype=np.float32)
    start, end = music_bounds(env)
    cuts = silences(env, start, end, min_gap)
    if durations and len(durations) == 1:        # a single: a quiet passage is not a new track
        cuts = []
    known = bool(durations) and len(durations) > 1 and all(durations)
    if known and lengths_fit(durations, (end - start) / FPS):
        body = env[start:end]
        due = [start + (end - start) * x for x in np.cumsum(durations[:-1]) / float(sum(durations))]
        reach = max(12 * FPS, 0.05 * (end - start))
        # every silence heard is where one is due: keep them; otherwise choose the gaps that match the listing
        agree = all(any(abs(c - d) <= reach for d in due) for c in cuts)
        if len(cuts) == len(durations) - 1:
            agree = all(abs(c - d) <= reach for c, d in zip(cuts, due))
        if len(cuts) > len(durations) - 1 or not agree:
            noise, music = surface_noise(env, start, end), _levels(body)[1]
            cuts = [start + c for c in _fit(body, min(noise + 10, music - 18), durations)]
        elif len(cuts) < len(durations) - 1:
            cuts = _fill(cuts, start, end, durations)
    return start / FPS, end / FPS, [c / FPS for c in cuts]


def _fill(cuts, start, end, durations):
    """Keep every silence heard and add the missing joins where the lengths put them."""
    due = [start + (end - start) * x for x in np.cumsum(durations[:-1]) / float(sum(durations))]
    for c in cuts:
        if due:
            due.remove(min(due, key=lambda d: abs(d - c)))
    out = list(cuts)
    for d in due:
        if len(out) < len(durations) - 1 and all(abs(d - c) >= MIN_TRACK for c in out):
            out.append(int(d))
    return sorted(out)


def _fit(body, thr, durations):
    """Place exactly len(durations)-1 cuts, near where the track lengths say and in real gaps."""
    cum = np.cumsum(durations[:-1]) / float(sum(durations))
    expected = cum * body.size
    reach = max(12 * FPS, 0.05 * body.size)
    gaps = [(max(s, e - FPS // 2), min(e - s, 3 * FPS) / FPS)
            for s, e in _runs(body < thr) if e - s >= 0.3 * FPS]

    states = {0: (0.0, [])}            # last cut -> (cost, cuts)
    for exp in expected:
        options = [(c, abs(c - exp) / FPS * 0.6 - quality * 4)
                   for c, quality in gaps if abs(c - exp) <= reach]
        # gapless fallback: the quietest moment close to the expected position
        a, b = max(0, int(exp) - 4 * FPS), min(body.size, int(exp) + 4 * FPS)
        if b > a:
            options.append((int(exp), 6.0))
        new = {}
        for c, cost in options:
            prior = [(v[0], v[1]) for last, v in states.items() if last < c]
            if prior:
                total, path = min(prior, key=lambda p: p[0])
                if c not in new or total + cost < new[c][0]:
                    new[c] = (total + cost, path + [int(c)])
        states = new or states
    return min(states.values(), key=lambda p: p[0])[1]


def solid_gap(env, start, cut):
    """Is there a good couple of seconds of near surface noise just before this cut?"""
    noise = surface_noise(env, start, env.size)
    quiet = min(noise + 8, _levels(env[start:])[1] - 20)
    near = env[max(start, cut - 10 * FPS):cut + FPS]
    return any(e - s >= 2 * FPS for s, e in _runs(near < quiet))


class LiveTracker:
    """Track breaks heard while a side is still playing. Breaks, once logged, stay put.

    Only silences make a break. Listed lengths are used to say when the next one is due,
    and dropped as soon as the record turns out not to match them.
    """

    def __init__(self):
        self.start = None
        self.breaks = []             # (frame, "gap")
        self.expected = []           # frames where the coming breaks are due
        self.fits = True             # do the listed lengths match so far?

    def update(self, env, durations=None, min_gap=1.2):
        env = np.asarray(env, np.float32)
        self.expected = []
        if self.start is None:
            if env.size < 3 * FPS:
                return
            floor = float(np.percentile(env, 10))
            loud = env > max(-45.0, min(floor, -55.0) + 10)
            hits = np.flatnonzero(np.convolve(loud, np.ones(2 * FPS) / (2 * FPS), "valid") > 0.7)
            if not hits.size:
                return
            first = int(hits[0])
            self.start = first + int(np.argmax(loud[first:first + 2 * FPS]))
        single = bool(durations) and len(durations) == 1
        for cut in [] if single else silences(env, self.start, env.size, min_gap, resumed=True):
            last = self.breaks[-1][0] if self.breaks else self.start
            if cut - last < MIN_TRACK:
                continue
            # a silence well before the listed length says one is due has to be a real gap, not a quiet moment in the song
            if self.fits and durations and len(durations) > 1 and all(durations):
                n = len(self.breaks)
                early = n >= len(durations) - 1 or (cut - last) / FPS < durations[n] - max(12.0, 0.08 * durations[n])
                if early and not solid_gap(env, self.start, cut):
                    continue
            self.breaks.append((cut, "gap"))
        if not (durations and len(durations) > 1 and all(durations)):
            return
        edges = [self.start] + [c for c, _ in self.breaks]
        self.fits = len(self.breaks) < len(durations) and all(
            abs((b - a) / FPS - durations[i]) <= max(12.0, 0.08 * durations[i])
            for i, (a, b) in enumerate(zip(edges, edges[1:])))
        if self.fits:
            at = edges[-1]
            for length in durations[len(self.breaks):-1]:
                at += length * FPS
                self.expected.append(int(at))


def tracks_on_side(durations, seconds):
    """For a listing without sides: how many of the next tracks make up this much music."""
    if not durations:
        return 0
    if not all(durations):
        return len(durations)
    total = np.cumsum(durations) + 2.0 * np.arange(len(durations))       # plus the gaps
    return int(np.argmin(np.abs(total - seconds))) + 1
