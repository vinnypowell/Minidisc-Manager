/* EXPERIMENTAL: the PC Link window (pclink.py). Self-contained: its button appears only while the box is plugged in. Words are translated by i18n.js. */
(function () {
  const mk = (tag, props, ...kids) => { const n = Object.assign(document.createElement(tag), props || {}); n.append(...kids.filter(k => k !== null)); return n; };
  const css = mk('style', { textContent: '#plWin h3{margin:14px 0 6px}#plWin .r{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin:5px 0}' +
    '#plWin input[type=text]{flex:1;min-width:180px}#plMsg{white-space:pre-wrap;margin:8px 0;font-weight:600}' });
  document.head.append(css);
  const api = () => window.pywebview.api;
  const msg = mk('div', { id: 'plMsg' }), live = mk('div', {}), tracks = mk('div', {}), files = mk('div', {}), discName = mk('input', { type: 'text', maxLength: 96 });
  const count = mk('input', { type: 'number', min: 0, max: 99, value: 0, style: 'width:70px' }), out = mk('select', {}), first = mk('input', { type: 'number', min: 0, max: 99, value: 0, style: 'width:70px' });
  const note = mk('input', { type: 'text', placeholder: 'What went right or wrong (goes into the report)' });
  let chosen = [], busy = false, recording = false;
  const say = t => { msg.textContent = t || ''; };
  async function run(label, fn) {
    if (busy) return;
    busy = true; say(label);
    let r; try { r = await fn(); } catch (e) { r = { error: String(e) }; }
    busy = false;
    say(r && r.error ? r.error : '');
    return r && r.error ? null : r;
  }
  const btn = (label, fn) => mk('button', { textContent: label, onclick: fn });
  const press = (which, track) => run(which + '…', () => api().pclink_button(which, track || 0)).then(r => { if (r) say('The deck says: ' + r.state + (r.track ? ', track ' + r.track : '')); });
  function row(number, name) {
    const box = mk('input', { type: 'text', value: name, maxLength: 96 });
    return mk('div', { className: 'r' }, mk('b', { textContent: number + '.' }), box, btn('Rename', () => run('Writing the name…', () => api().pclink_rename(number, box.value)).then(r => { if (r) { box.value = r.name; say('Name written and read back.'); } })),
      btn('▶', () => press('track', number)));
  }
  async function read() {
    const r = await run('Reading the disc… this can take a minute', () => api().pclink_read(Number(count.value) || 0));
    if (!r) return;
    discName.value = r.disc;
    tracks.replaceChildren(...r.tracks.map(t => row(t.number, t.name)));
    say(r.tracks.length + ' tracks. The deck is ' + r.state + '.');
  }
  async function connect() {
    const r = await run('Connecting…', () => api().pclink_connect());
    if (!r) return;
    out.replaceChildren(...r.outputs.map(d => mk('option', { value: d.id, textContent: d.name })));
    const mine = r.outputs.find(d => /pc ?link|pclk|sony|usb audio|digital/i.test(d.name));
    if (mine) out.value = mine.id;
    say('Connected to ' + (r.deck || 'the deck') + '. Check the sound output below is the PC Link box.');
    await read();
  }
  function drawFiles() {
    files.replaceChildren(...chosen.map((f, i) => mk('div', { className: 'r' }, mk('b', { textContent: (i + 1) + '.' }), mk('input', { type: 'text', value: f.name, maxLength: 96, oninput: e => { f.name = e.target.value; } }),
      btn('Remove', () => { chosen.splice(i, 1); drawFiles(); }))));
  }
  const win = mk('div', { id: 'plWin' },
    mk('div', { textContent: 'For an MDS-PC3 with the PCLK-MN10 / MN10A box. Experimental: use a disc you do not mind about. It cannot erase, delete or move tracks.' }),
    mk('details', {}, mk('summary', { textContent: 'Setting up (Windows, once)' }),
      mk('div', { style: 'white-space:pre-wrap', textContent: 'The box needs the WinUSB driver. Run Zadig (zadig.akeo.ie), tick Options > List All Devices, pick the device with USB ID 054C 0034, choose WinUSB and press Replace Driver. Check those numbers, and do not change the sound device or anything else. While WinUSB is installed, Sony’s M-crew cannot control the deck.' })),
    mk('div', { className: 'r' }, btn('Connect', connect), btn('Read the disc again', read), mk('span', { textContent: 'Tracks on the disc (0 = find out)' }), count),
    msg, live,
    mk('h3', { textContent: 'Play' }),
    mk('div', { className: 'r' }, btn('Play', () => press('play')), btn('Pause', () => press('pause')), btn('Resume', () => press('resume')), btn('Stop', () => press('stop')), btn('Previous', () => press('previous')), btn('Next', () => press('next'))),
    mk('h3', { textContent: 'Disc and track names' }),
    mk('div', { className: 'r' }, mk('b', { textContent: 'Disc' }), discName, btn('Rename', () => run('Writing the disc name…', () => api().pclink_rename(0, discName.value)).then(r => { if (r) say('Disc name written.'); }))),
    tracks,
    mk('div', { id: 'plRec' },
    mk('h3', { textContent: 'Record files to the disc' }),
    mk('div', { textContent: 'Set the deck to take its input from the PC Link (digital). Use a disc with free space. Recording takes as long as the music plays. Turn other sounds off on this PC. With more than one file, check that each got its own track: that has not been confirmed on a deck yet.' }),
    mk('div', { className: 'r' }, mk('span', { textContent: 'Sound output' }), out),
    mk('div', { className: 'r' }, mk('span', { textContent: 'Track number of the first new track (0 = ask the deck)' }), first),
    mk('div', { className: 'r' }, btn('Choose files…', () => run('', () => api().pclink_pick()).then(r => { if (r) { chosen = chosen.concat(r.files); drawFiles(); } }))),
    files,
    mk('div', { className: 'r' }, btn('● Record', async () => { const r = await run('Starting…', () => api().pclink_record(chosen, Number(out.value), Number(first.value) || 0)); if (r) recording = true; }),
      btn('Stop recording', () => api().pclink_record_stop()))),
    mk('h3', { textContent: 'Report a problem' }),
    mk('div', { className: 'r' }, note, btn('Save report', () => run('Saving…', () => api().pclink_report(note.value)).then(r => { if (r) say('Report saved: ' + r.path + '\nPlease send that file.'); }))));
  const open = () => openFloat(el('h2', { textContent: 'PC Link deck (experimental)' }), win, el('div', { className: 'row' }, el('button', { textContent: 'Close', onclick: closeSheet })));
  const openBtn = mk('button', { id: 'pclinkBtn', textContent: 'PC Link', title: 'MDS-PC3 through the PCLK box (experimental)', onclick: open });
  openBtn.style.display = 'none';
  const anchor = document.getElementById('copiesBtn');     // the top bar: shown with or without a recorder
  if (anchor) anchor.after(openBtn); else document.body.append(openBtn);
  async function look() {
    if (!window.pywebview || window.IS_TAB2) return;
    let r; try { r = await api().pclink_present(); } catch (e) { return; }
    openBtn.style.display = r.present ? '' : 'none';
    win.querySelector('#plRec').style.display = r.canRecord ? '' : 'none';
  }
  window.addEventListener('pywebviewready', look);
  setInterval(look, 8000);
  setInterval(async () => {
    if (!win.isConnected || !$('modal').classList.contains('show') || !window.pywebview) return;
    let s; try { s = await api().pclink_status(); } catch (e) { return; }
    live.textContent = s.connected ? 'Deck: ' + (s.state || '?') + (s.track ? ', track ' + s.track : '') + (s.display ? ' · display: ' + s.display : '') : 'Not connected.';
    if (recording && s.job) {
      say(s.job.done ? (s.job.result || []).join('\n') : s.job.text);
      if (s.job.done) recording = false;
    }
  }, 700);
})();
