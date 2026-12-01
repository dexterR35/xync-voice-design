// All transports in a document operate on the same media element.
const listeners = new Set();
const fallback = new Audio();
fallback.preload = 'metadata';
let media = fallback;
let track = null;
let events;
let pendingFraction;
let rate = 1;
let muted = false;
let snapshot;

function publish() {
  const duration = Number.isFinite(media.duration) ? media.duration : track?.duration || 0;
  const time = media.currentTime || 0;
  snapshot = {track, duration, time, fraction: duration ? Math.min(1, time / duration) : 0,
    playing: !!track && !media.paused && !media.ended, muted, rate};
  listeners.forEach(listener => listener());
}
function report(error) {
  window.dispatchEvent(new CustomEvent('formant-playback-error', {detail:error}));
}
function seek(fraction) {
  if (!track) return;
  if (!Number.isFinite(media.duration)) { pendingFraction = fraction; return; }
  media.currentTime = Math.max(0, Math.min(1, fraction)) * media.duration;
  publish();
}
function bind(next, element) {
  events?.abort();
  if (media !== element || media === fallback) media.pause();
  media = element;
  track = next;
  pendingFraction = undefined;
  if (media === fallback) {
    if (next) media.src = next.url;
    else { media.removeAttribute('src'); media.load(); }
  }
  events = new AbortController();
  const options = {signal:events.signal};
  for (const event of ['timeupdate','pause','play','ended','durationchange','seeking']) media.addEventListener(event,publish,options);
  media.addEventListener('loadedmetadata', () => {
    if (pendingFraction != null) { seek(pendingFraction); pendingFraction = undefined; }
    publish();
  },options);
  media.addEventListener('error', () => {
    if (track && media.error && media === fallback) report('This recording could not be loaded.');
  },options);
  media.playbackRate = rate;
  media.muted = muted;
  publish();
}
function select(next, autoplay = false, fraction, element = fallback) {
  const changed = track?.url !== next?.url || element !== media;
  if (changed) bind(next,element);
  if (fraction != null) seek(fraction);
  if (!next || !autoplay) return;
  if (!changed && !media.paused && fraction == null) media.pause();
  else {
    const requested = media;
    media.play().catch(error => {
      if (media === requested && error.name !== 'AbortError') report('Could not play the recording. ' + error.message);
    });
  }
}
export const playback = {
  getSnapshot: () => snapshot,
  subscribe(listener) { listeners.add(listener); return () => listeners.delete(listener); },
  select, seek,
  playAt: fraction => select(track,true,fraction,media),
  toggle: () => select(track,true,undefined,media),
  skip: delta => { if (snapshot.duration) seek((media.currentTime + delta) / snapshot.duration); },
  pause: () => media.pause(),
  setMuted(value) { muted = media.muted = value; publish(); },
  setRate(value) { rate = media.playbackRate = value; publish(); },
  release(element) { if (element === media) bind(null,fallback); },
};
publish();

// Navigation restores a paused recording. Each tab keeps its own listening position.
const key = 'formant.lastPlayback';
try {
  const saved = JSON.parse(sessionStorage.getItem(key));
  if (saved?.track?.url && new URL(saved.track.url,location.href).origin === location.origin) {
    bind(saved.track,fallback);
    seek(saved.fraction || 0);
  }
} catch { sessionStorage.removeItem(key); }
window.addEventListener('pagehide', () => {
  if (track && !track.url.startsWith('blob:') && new URL(track.url,location.href).origin === location.origin)
    sessionStorage.setItem(key,JSON.stringify({track,fraction:snapshot.fraction}));
  else sessionStorage.removeItem(key);
});
