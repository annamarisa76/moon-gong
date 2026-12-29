'use strict';
/* One plain <audio> element. Two ways to feed it:
   - stream: all 6 hours as one continuous HLS stream (iPhone). Nothing has to
     be restarted from code while the phone is locked.
   - files:  the six one-hour MP3s in order, for browsers without HLS or if the
     stream will not open. The next hour is fetched early to keep the gap tiny. */
const HOUR = 3600, HOURS = 6, TOTAL = HOUR * HOURS;
const STREAM = 'audio/stream/night.m3u8';
const file = n => `audio/moon-gong-${n + 1}.mp3`;
const $ = id => document.getElementById(id);
const audio = $('audio');

let mode = audio.canPlayType('application/vnd.apple.mpegurl') ? 'stream' : 'files';
let hour = 0;          // files mode: which hour is loaded
let wanted = false;    // the listener wants sound right now
let worked = false;    // sound has played from the current mode
let target = null;     // spot to jump to once the source is ready
let retry = 0, retries = 0;
let next = null;       // files mode: { n, url } hour fetched ahead
let fetching = -1;

/* ---- position ---- */
const position = () => target !== null ? target
  : Math.min(TOTAL, (mode === 'files' ? hour * HOUR : 0) + (audio.currentTime || 0));

function load(at) {
  at = Math.max(0, Math.min(TOTAL - 1, at));
  target = at;
  if (mode === 'stream') {
    audio.src = STREAM;
  } else {
    hour = Math.floor(at / HOUR);
    const old = audio.src;
    if (next && next.n === hour) { audio.src = next.url; next = null; }
    else audio.src = file(hour);
    if (old.startsWith('blob:')) URL.revokeObjectURL(old);
  }
}
audio.addEventListener('loadedmetadata', () => {
  if (target === null) return;
  const t = mode === 'files' ? target - hour * HOUR : target;
  if (t > 0.05) audio.currentTime = t;
  target = null;
  draw();
});

function seek(at) {
  at = Math.max(0, Math.min(TOTAL - 1, at));
  const sameSource = mode === 'stream' || Math.floor(at / HOUR) === hour;
  if (sameSource && audio.readyState > 0) audio.currentTime = mode === 'files' ? at - hour * HOUR : at;
  else { load(at); if (wanted) start(); }
  draw();
}

/* ---- play / pause ---- */
function start() {
  wanted = true;
  say('');
  if (audio.error || !audio.src) load(position());
  const p = audio.play();
  if (p) p.catch(e => {
    if (e.name === 'NotAllowedError') { wanted = false; say('Tap play'); draw(); }
  });
  draw();
}
function stop() {
  wanted = false;
  clearTimeout(retry);
  audio.pause();
  save(); draw();
}

audio.addEventListener('playing', () => { worked = true; retries = 0; say(''); draw(); });
audio.addEventListener('waiting', draw);
audio.addEventListener('pause', () => {
  // A call, an alarm or unplugged headphones: show the truth, keep the place.
  if (!audio.ended && !audio.error && target === null) wanted = false;
  save(); draw();
});
audio.addEventListener('ended', () => {
  if (mode === 'files' && hour < HOURS - 1) { load((hour + 1) * HOUR); start(); return; }
  wanted = false;
  load(0); save(); draw();
});
audio.addEventListener('error', () => {
  const at = position();
  if (mode === 'stream' && !worked) {         // stream not usable here: play the files
    mode = 'files';
    load(at);
    if (wanted) start();
    return;
  }
  if (target === null) target = at;           // remember the place across the reload
  if (wanted) recover();
  draw();
});
function recover() {
  clearTimeout(retry);
  say('Reconnecting…');
  retry = setTimeout(() => {
    if (!wanted) return;
    load(position());
    audio.play().catch(() => {});
  }, Math.min(30000, 1000 * 2 ** retries++));
}
addEventListener('online', () => { if (wanted && audio.error) { retries = 0; recover(); } });

/* files mode: quietly fetch the next hour well before it is needed */
async function fetchAhead() {
  const n = hour + 1;
  if (mode !== 'files' || !worked || n >= HOURS || fetching === n || (next && next.n === n)) return;
  if (audio.currentTime < 60) return;
  fetching = n;
  try {
    const r = await fetch(file(n));
    if (!r.ok) throw 0;
    const blob = await r.blob();
    if (next) URL.revokeObjectURL(next.url);
    next = { n, url: URL.createObjectURL(blob) };
    fetching = -1;
  } catch { setTimeout(() => { fetching = -1; }, 60000); }
}

/* ---- screen ---- */
function say(text) { $('msg').textContent = text; }
function draw() {
  const left = Math.max(0, Math.ceil(TOTAL - position()));
  const two = n => String(n).padStart(2, '0');
  $('time').textContent = `${Math.floor(left / 3600)}:${two(Math.floor(left / 60) % 60)}:${two(left % 60)}`;
  document.body.classList.toggle('playing', wanted);
  document.body.classList.toggle('waiting', wanted && (audio.readyState < 3 || !!audio.error));
  $('play').setAttribute('aria-label', wanted ? 'Pause' : 'Play');
  $('again').hidden = wanted || position() < 1;
  const ms = navigator.mediaSession;
  if (ms) ms.playbackState = wanted ? 'playing' : position() < 1 ? 'none' : 'paused';
}
let lastTick = 0;
audio.addEventListener('timeupdate', () => {
  draw(); fetchAhead();
  if (Date.now() - lastTick > 5000) { lastTick = Date.now(); save(); lockScreen(); }
});

/* ---- lock screen ---- */
function lockScreen() {
  try { navigator.mediaSession.setPositionState({ duration: TOTAL, playbackRate: 1, position: position() }); } catch {}
}
if (navigator.mediaSession) {
  navigator.mediaSession.metadata = new MediaMetadata({
    title: 'Moon Gong', artist: 'Sleep',
    artwork: [{ src: new URL('icons/icon-512.png', location.href).href, sizes: '512x512', type: 'image/png' }]
  });
  const on = (a, f) => { try { navigator.mediaSession.setActionHandler(a, f); } catch {} };
  on('play', start);
  on('pause', stop);
  on('stop', stop);
  on('seekto', e => { seek(e.seekTime); lockScreen(); });
}
try { navigator.audioSession.type = 'playback'; } catch {}   // newer iPhones: treat like a music app

/* ---- remember the place for one night (8 hours), then begin afresh ---- */
function save() {
  try { localStorage.setItem('moon-gong', JSON.stringify({ at: position(), when: Date.now() })); } catch {}
}
function saved() {
  try {
    const s = JSON.parse(localStorage.getItem('moon-gong'));
    if (s && Date.now() - s.when < 8 * 3600e3 && s.at > 0 && s.at < TOTAL - 5) return s.at;
  } catch {}
  return 0;
}

$('play').addEventListener('click', () => wanted ? stop() : start());
$('again').addEventListener('click', () => { seek(0); save(); draw(); });

/* ---- stars (same sky every time) ---- */
{
  let s = 7, out = '';
  const r = () => (s = s * 16807 % 2147483647) / 2147483647;
  for (let i = 0; i < 75; i++) out += `<circle cx="${(r() * 100).toFixed(1)}%" cy="${(r() * 100).toFixed(1)}%" r="${(0.4 + r() * 0.9).toFixed(1)}" fill="#f4ecd2" opacity="${(0.15 + r() * 0.5).toFixed(2)}"/>`;
  $('stars').innerHTML = out;
}

load(saved());
draw();
