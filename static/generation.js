// The static project editors and React recording lists share the same render lifecycle.
const pending = new Map();
const changes = new EventTarget();
const readyKey = 'formant.latestRenders';
let ready;
try { ready = JSON.parse(sessionStorage.getItem(readyKey)) || {}; } catch { ready = {}; }

export function subscribeRenders(listener) {
  changes.addEventListener('change',listener);
  return () => changes.removeEventListener('change',listener);
}
export function renderState(channel) { return pending.get(channel) || null; }
export function setRender(channel,state) {
  if (state) pending.set(channel,state);
  else pending.delete(channel);
  changes.dispatchEvent(new Event('change'));
}
export function markReady(channel, ids) {
  const completed = ids.filter(Boolean);
  if (completed.length) {
    ready[channel] = completed;
    sessionStorage.setItem(readyKey,JSON.stringify(ready));
  }
  setRender(channel,null);
}
export function isNewRecording(id) {
  return !!id && Object.values(ready).some(ids=>Array.isArray(ids) && ids.includes(id));
}
export function jobState(job, title, cancel, online=true, cancelling=false) {
  if (!job) return null;
  const detail = !online ? 'Reconnecting to the engine…' : cancelling ? 'Cancelling…'
    : job.status === 'queued' ? 'In queue · position ' + (job.position || 1)
    : [job.phase || 'Submitting recording…',job.device?.toUpperCase()].filter(Boolean).join(' · ');
  return {title,detail,cancel:job.id && online && !cancelling ? cancel : null};
}

