// "Supernova": you are at the heart of a star in the middle of a tilted stage. A beam of light and sparks bursts out to every speaker, as far as that speaker is
// loud; each speaker stands as a pillar of light and the bass sends rings across the floor. It uses the channel levels of the surround display (drawSurround).
const NOVA_COLOR = { FL: '#ff3b6b', FC: '#ffd93b', FR: '#3bff8a', SL: '#ff4de1', SR: '#3be8ff', BL: '#9b5cff', BR: '#3b86ff', LFE: '#ff8a1e',
  TFL: '#ff9a3b', TFR: '#b8ff3b', TBL: '#d35cff', TBR: '#5c6cff', TSL: '#ff5ca8', TSR: '#3bffe0', TFC: '#fff2a0', TBC: '#a0b8ff', TC: '#ffffff', BC: '#6a7bff', FLC: '#ff6b4a', FRC: '#8aff5c' };
const NOVA_ANGLE = { FL: -34, FC: 0, FR: 34, SL: -92, SR: 92, BL: -146, BR: 146, BC: 180, FLC: -17, FRC: 17,
  TFL: -52, TFC: 0, TFR: 52, TSL: -92, TSR: 92, TBL: -128, TBC: 180, TBR: 128, TC: 0 };                       // degrees from straight ahead
const NOVA_NAMES = { LFE: 'Bass', FL: 'Front Left', FC: 'Centre', FR: 'Front Right', SL: 'Side Left', SR: 'Side Right', BL: 'Rear Left', BR: 'Rear Right', BC: 'Rear Centre',
  FLC: 'Front Left Centre', FRC: 'Front Right Centre', TFL: 'Top Front Left', TFC: 'Top Front Centre', TFR: 'Top Front Right', TSL: 'Top Side Left',
  TSR: 'Top Side Right', TBL: 'Top Rear Left', TBC: 'Top Rear Centre', TBR: 'Top Rear Right', TC: 'Top Centre' };
function novaState() {
  return { num: 0, lv: {}, was: {}, sparks: [], waves: [], stars: Array.from({ length: 90 }, () => [Math.random(), Math.random(), Math.random()]), t: 0, last: 0, bass: 0 };
}
let nova = novaState();

function drawNova(g, W, H, dpr, fresh) {
  const track = surroundTrack();
  const say = text => { g.clearRect(0, 0, W, H); g.fillStyle = 'rgba(200,208,222,.8)'; g.font = Math.round(13 * dpr) + 'px system-ui, sans-serif'; g.textAlign = 'center'; g.textBaseline = 'middle'; g.fillText(I18N.t(text), W / 2, H / 2); };
  if (!track) { say('Play a track with a spatial version (HMSA) to see its channels'); return; }
  if (sl.num !== track.number) surroundLoad(track.number);
  if (sl.state === 'loading') { say('Reading the channels…'); return; }
  if (sl.state !== 'ready') { say('The channel levels could not be read for this track'); return; }
  if (nova.num !== track.number) { nova = novaState(); nova.num = track.number; fresh = true; }

  const now = performance.now(), dt = Math.min(0.05, (now - (nova.last || now)) / 1000) || 0.016;
  nova.last = now; nova.t += dt;
  const t = nova.t, st = nova, n = sl.names.length, pos = surroundTime() * sl.hz, i0 = Math.max(0, Math.min(sl.frames - 1, Math.floor(pos))), i1 = Math.min(sl.frames - 1, i0 + 1), fr = pos - Math.floor(pos);
  const paused = !vizPlaying(), target = {};
  sl.names.forEach((name, c) => {
    const db = (sl.data[i0 * n + c] * (1 - fr) + sl.data[i1 * n + c] * fr) / 255 * 60 - 60, ref = name === 'LFE' ? sl.refL : sl.ref;
    target[name] = paused ? 0 : Math.min(1.15, Math.pow(Math.max(0, (db - (ref - 30)) / 30), 1.7) * vizSet.gain);
  });
  const labels = [];                                                    // written last, so nothing glows over them
  const names = sl.names.filter(x => x in NOVA_ANGLE), seven = sl.names.includes('SL') && sl.names.includes('BL');
  const high = x => x[0] === 'T';
  const all = sl.names.includes('LFE') ? [...names, 'LFE'] : names;      // the bass is drawn like a speaker, behind the listener
  const angle = x => x === 'LFE' ? Math.PI : ((!seven && (x === 'BL' || x === 'SL') ? -118 : !seven && (x === 'BR' || x === 'SR') ? 118 : NOVA_ANGLE[x]) + 7 * Math.sin(t * 0.115)) * Math.PI / 180;     // a slow sway of the camera
  const colour = (x, v) => x === 'LFE' ? NOVA_COLOR.LFE : vizSet.color === 'rainbow' || vizSet.color === 'accent' ? NOVA_COLOR[x] : vizColor(v, names.indexOf(x), names.length);
  for (const x of [...names, 'LFE']) { const a = st.lv[x] || 0, b = target[x] || 0; st.was[x] = a; st.lv[x] = a + (b - a) * (b > a ? 0.55 : 0.12); }
  const cx = W / 2, cy = H * 0.56, R = Math.min(W * 0.42, H * 0.74), tilt = 0.5;
  const at = (a, r, up = 0) => [cx + Math.sin(a) * r, cy - Math.cos(a) * r * tilt - up];
  const reach = x => high(x) ? R * 0.58 : R, lift = x => high(x) ? H * 0.2 : 0;                            // height speakers: nearer in, and up in the air
  const overall = names.reduce((s, x) => s + st.lv[x], 0) / Math.max(1, names.length), bass = st.lv.LFE || 0;

  // the night sky, left a little see-through so that everything that moves leaves a trail
  g.globalCompositeOperation = 'source-over';
  g.fillStyle = fresh ? '#05060d' : 'rgba(5,6,13,0.5)'; g.fillRect(0, 0, W, H);
  g.globalCompositeOperation = 'lighter';
  for (const [x, y, s] of st.stars) { g.globalAlpha = 0.12 + 0.3 * Math.abs(Math.sin(t * (0.4 + s) + s * 9)) + 0.3 * overall * s; g.fillStyle = '#9fc4ff'; g.fillRect(x * W, y * H, (0.6 + s) * dpr, (0.6 + s) * dpr); }
  g.globalAlpha = 1;

  // the floor, and the rings the bass throws out
  if (bass > 0.3 && bass - st.was.LFE > 0.05 && now - st.bass > 160) { st.bass = now; st.waves.push({ x: cx, y: cy, grow: 1.7, r: 0.08 * R, life: 1, wide: 3, c: NOVA_COLOR.LFE }); }
  if (bass > 0.02) {                                                    // a pool of orange light on the floor that follows the bass all the time
    const deep = Math.min(1, bass), r = R * (0.35 + 0.75 * deep);
    g.save(); g.translate(cx, cy); g.scale(1, tilt);
    const pool = g.createRadialGradient(0, 0, 0, 0, 0, r);
    pool.addColorStop(0, 'rgba(255,138,30,' + 0.34 * deep + ')'); pool.addColorStop(0.7, 'rgba(255,100,20,' + 0.17 * deep + ')'); pool.addColorStop(1, 'rgba(255,80,0,0)');
    g.fillStyle = pool; g.beginPath(); g.arc(0, 0, r, 0, 7); g.fill();
    g.strokeStyle = NOVA_COLOR.LFE; g.globalAlpha = 0.5 * deep; g.lineWidth = (1 + 3 * deep) * dpr / tilt; g.beginPath(); g.arc(0, 0, r * 0.92, 0, 7); g.stroke();
    g.restore(); g.globalAlpha = 1;
  }
  for (let i = 1; i <= 4; i++) { g.strokeStyle = 'rgba(90,120,220,' + (0.07 + 0.1 * bass) + ')'; g.lineWidth = dpr; g.beginPath(); g.ellipse(cx, cy, R * i / 4, R * i / 4 * tilt, 0, 0, 7); g.stroke(); }
  for (let i = 0; i < 24; i++) { const a = i / 24 * Math.PI * 2 + t * 0.05, [x, y] = at(a, R); g.strokeStyle = 'rgba(90,120,220,.07)'; g.beginPath(); g.moveTo(cx, cy); g.lineTo(x, y); g.stroke(); }

  // star beams
  const ray = (tx, ty, half, col, alpha) => {                          // a long thin spike, widest near the centre, fading out at its tip
    const dx = tx - cx, dy = ty - cy, len = Math.hypot(dx, dy) || 1, px = -dy / len * half, py = dx / len * half;
    const fade = g.createLinearGradient(cx, cy, tx, ty);
    fade.addColorStop(0, 'rgba(0,0,0,0)'); fade.addColorStop(0.2, col); fade.addColorStop(0.82, col); fade.addColorStop(1, 'rgba(0,0,0,0)');
    g.fillStyle = fade; g.globalAlpha = Math.min(1, alpha);
    g.beginPath(); g.moveTo(cx, cy); g.lineTo(cx + dx * 0.14 + px, cy + dy * 0.14 + py); g.lineTo(tx, ty); g.lineTo(cx + dx * 0.14 - px, cy + dy * 0.14 - py); g.closePath(); g.fill();
  };
  const twinkle = (x, y, r, col, alpha) => {                           // a four-pointed glint
    g.globalAlpha = Math.min(1, alpha); g.fillStyle = col; g.beginPath();
    for (let i = 0; i < 8; i++) { const a = i * Math.PI / 4 + t * 0.6, q = i % 2 ? r * 0.14 : r; g.lineTo(x + Math.cos(a) * q, y + Math.sin(a) * q); }
    g.closePath(); g.fill();
  };
  for (const x of all) {
    const v = Math.min(1, st.lv[x]), a = angle(x), col = colour(x, v);
    if (v < 0.02) continue;
    const flick = 1 + 0.05 * Math.sin(t * 23 + a * 5) + 0.03 * Math.sin(t * 41 + a * 9), far = Math.min(1.08, (0.16 + 0.9 * v) * flick);
    const [tx, ty] = at(a, reach(x) * far, lift(x) * far);
    ray(tx, ty, (9 + 38 * v) * dpr, col, 0.08 + 0.17 * v);
    ray(tx, ty, (4 + 14 * v) * dpr, col, 0.28 + 0.45 * v);
    ray(cx + (tx - cx) * 0.92, cy + (ty - cy) * 0.92, (0.8 + 2.2 * v) * dpr, '#ffffff', 0.4 * v);
    for (const side of [-0.13, 0.13]) { const q = 0.1 + 0.55 * v * v, [sx, sy] = at(a + side + 0.04 * Math.sin(t * 2.3 + side * 40), reach(x) * q, lift(x) * q); ray(sx, sy, 3 * dpr, col, 0.5 * v); }
    twinkle(tx, ty, (6 + 30 * v * v) * dpr, '#ffffff', v);
  }
  g.globalAlpha = 1;

  // pillars of light, far ones first
  for (const x of [...all].sort((a, b) => Math.cos(angle(b)) - Math.cos(angle(a)))) {
    const v = st.lv[x], a = angle(x), col = colour(x, v), [px, py] = at(a, reach(x), lift(x)), h = (0.04 + v * 0.34) * H * (high(x) ? 0.45 : 1), w = (5 + 13 * v) * dpr;
    const beam = g.createLinearGradient(0, py, 0, py - h);
    beam.addColorStop(0, col); beam.addColorStop(1, 'rgba(0,0,0,0)');
    g.fillStyle = beam; g.globalAlpha = 0.35 + 0.6 * Math.min(1, v); g.fillRect(px - w / 2, py - h, w, h); g.fillRect(px - w / 6, py - h * 1.25, w / 3, h * 1.25);
    const r = (9 + 34 * v) * dpr * (high(x) ? 0.7 : 1), glow = g.createRadialGradient(px, py, 0, px, py, r);
    glow.addColorStop(0, '#ffffff'); glow.addColorStop(0.22, col); glow.addColorStop(1, 'rgba(0,0,0,0)');
    g.fillStyle = glow; g.globalAlpha = 0.45 + 0.55 * Math.min(1, v); g.beginPath(); g.arc(px, py, r, 0, 7); g.fill();
    if (v > 0.55 && v - st.was[x] > 0.11) st.waves.push({ x: px, y: py, grow: 0.55, r: 6 * dpr, life: 1, c: col });
    for (let k = v * v * (names.length > 8 ? 4 : 7); k > 0; k--) if (Math.random() < Math.min(1, k)) st.sparks.push({ a: a + (Math.random() - 0.5) * 0.16, p: 0, sp: 0.35 + Math.random() * 0.6 + v * 0.5, arc: (Math.random() * 0.22 + 0.04) * H * v, swirl: (Math.random() - 0.5) * 0.9, c: col, s: (0.8 + Math.random() * 2.2) * dpr, r: reach(x), up: lift(x) });
    const name = I18N.t(NOVA_NAMES[x] || x);
    labels.push({ x, name, px, py: py + (Math.cos(a) > 0.5 && !high(x) ? 15 : 20) * dpr, v });
  }

  // shockwaves
  st.waves = st.waves.filter(w => (w.life -= dt * 1.7) > 0).slice(-40);
  for (const w of st.waves) { w.r += dt * R * w.grow; g.strokeStyle = w.c; g.globalAlpha = w.life * 0.8; g.lineWidth = (1 + 4 * w.life) * (w.wide || 1) * dpr; g.beginPath(); g.ellipse(w.x, w.y, w.r, w.r * tilt, 0, 0, 7); g.stroke(); }
  g.globalAlpha = 1;

  // sparks flying out to the speakers
  st.sparks = st.sparks.filter(p => (p.p += dt * p.sp) < 1).slice(-900);
  for (const p of st.sparks) {
    const where = q => at(p.a + p.swirl * (1 - q) * (1 - q), p.r * q, p.up * q + Math.sin(q * Math.PI) * p.arc);
    const [x, y] = where(p.p), [ox, oy] = where(Math.max(0, p.p - 0.045));
    g.strokeStyle = p.c; g.globalAlpha = Math.sin(Math.min(1, p.p * 1.6) * Math.PI / 2) * (1 - p.p * 0.5); g.lineWidth = p.s; g.lineCap = 'round'; g.beginPath(); g.moveTo(ox, oy); g.lineTo(x, y); g.stroke();
  }
  g.globalAlpha = 1;

  // the listener at the heart of the star
  const core = (7 + 17 * overall + 11 * bass) * dpr, star = g.createRadialGradient(cx, cy, 0, cx, cy, core);
  star.addColorStop(0, 'rgba(255,255,255,.6)'); star.addColorStop(0.3, 'rgba(130,180,255,.3)'); star.addColorStop(1, 'rgba(60,60,255,0)');
  g.fillStyle = star; g.beginPath(); g.arc(cx, cy, core, 0, 7); g.fill();
  twinkle(cx, cy, core * 1.3, 'rgba(200,220,255,1)', 0.12 + 0.2 * overall);
  g.globalAlpha = 1; g.globalCompositeOperation = 'source-over';
  g.fillStyle = 'rgba(220,230,255,.75)'; g.textAlign = 'left'; g.textBaseline = 'top'; g.font = 'bold ' + Math.round(13 * dpr) + 'px system-ui, sans-serif';
  g.fillText('Supernova', 12 * dpr, 10 * dpr);
  g.textAlign = 'center'; g.textBaseline = 'middle'; g.lineJoin = 'round'; g.strokeStyle = 'rgba(8,10,20,.85)'; g.lineWidth = 3 * dpr;
  const write = (text, x, y) => { g.strokeText(text, x, y); g.fillText(text, x, y); };
  for (const l of labels) {                                             // each speaker's name
    const size = Math.max(10, H / dpr * (high(l.x) ? 0.026 : 0.032)), y = Math.min(l.py, H - size * dpr);      // never off the bottom
    g.globalAlpha = 0.65 + 0.35 * Math.min(1, l.v); g.fillStyle = '#fff'; g.font = 'bold ' + Math.round(size * dpr) + 'px system-ui, sans-serif'; write(l.name, l.px, y);
  }
  g.globalAlpha = 1; g.font = 'bold ' + Math.round(13 * dpr) + 'px system-ui, sans-serif';
}
