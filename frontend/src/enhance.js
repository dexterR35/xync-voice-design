// One Enhance job per browser tab, shown in the recordings list through the shared render channel
// and resumed after a reload. The result is a new take; the original is never modified.
import { jobState, markReady, setRender } from '/generation.js';
import { api, post } from './studio.js';

const CHANNEL = 'enhance';
const KEY = 'formant.enhanceJob';
let active = null;

function notify(message) {
  window.dispatchEvent(new CustomEvent('formant-notice', { detail: message }));
}

async function cancel() {
  if (active) await api('jobs/' + encodeURIComponent(active), { method: 'DELETE' }).catch(error => notify(error.message));
}

function finish(job) {
  active = null;
  sessionStorage.removeItem(KEY);
  if (job.status === 'completed' && job.take) {
    markReady(CHANNEL, [job.take.id]);
    if (job.take.fallback) notify(job.take.fallback);
    window.dispatchEvent(new CustomEvent('recordings-changed', { detail: { record: { ...job.take, kind: 'studio' } } }));
  } else {
    setRender(CHANNEL, null);
    if (job.status !== 'cancelled') notify(job.error || 'Enhance failed. The original take is unchanged.');
  }
}

async function follow(id) {
  active = id;
  sessionStorage.setItem(KEY, id);
  while (active === id) {
    let job;
    try {
      job = await api('jobs/' + encodeURIComponent(id), { signal: AbortSignal.timeout(8000) });
    } catch (error) {
      if ([403, 404].includes(error.status)) return finish({ status: 'failed', error: 'The enhancement is no longer available.' });
      await new Promise(resolve => setTimeout(resolve, 2000));
      continue;
    }
    if (!['queued', 'running'].includes(job.status)) return finish(job);
    setRender(CHANNEL, jobState(job, 'Enhancing take', cancel));
    await new Promise(resolve => setTimeout(resolve, 1000));
  }
}

export function enhancementActive() {
  return active !== null;
}

export async function enhanceTake(id) {
  if (active) throw Error('Wait for the current enhancement to finish.');
  setRender(CHANNEL, jobState({ status: 'submitting' }, 'Enhancing take', null));
  try {
    const job = await post('enhance', { id });
    void follow(job.id);
  } catch (error) {
    setRender(CHANNEL, null);
    throw error;
  }
}

const resumed = sessionStorage.getItem(KEY);
if (resumed) void follow(resumed);
