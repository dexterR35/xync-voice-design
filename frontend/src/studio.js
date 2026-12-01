export const SCRIPT_LIMIT = 5000;
export const DEFAULT_SCRIPT = 'The city is quiet before sunrise. Somewhere, a window opens, a radio crackles, and the first story of the day begins.';

export const MODELS = {
  chatterbox: { name: 'Chatterbox', type: 'Voice cloning', icon: 'wave', color: 'mint', language: 'en ar da de el es fi fr he hi it ja ko ms nl no pl pt ru sv sw tr zh'.split(' '), hint: 'Choose the language your script is written in.', license: 'MIT', source: 'https://github.com/resemble-ai/chatterbox' },
  turbo: { name: 'Chatterbox Turbo', type: 'Expressive speech', icon: 'bolt', color: 'sand', language: ['en'], hint: 'Turbo speaks English and supports audio cues. Reference recordings must be longer than five seconds.', license: 'MIT', source: 'https://huggingface.co/ResembleAI/chatterbox-turbo', cues: ['laugh', 'chuckle', 'gasp', 'sigh', 'shush', 'groan', 'cough', 'whispering', 'clear throat', 'sniff'] },
  kokoro: { name: 'Kokoro', type: 'Preset voices', icon: 'flower', color: 'iris', language: ['auto', 'en-us', 'en-gb', 'es', 'fr-fr', 'hi', 'it', 'ja', 'pt-br', 'cmn'], hint: 'Voice default uses the selected preset’s pronunciation.', license: 'Apache 2.0', source: 'https://huggingface.co/hexgrad/Kokoro-82M' },
  f5: { name: 'F5-TTS', type: 'Reference matching', icon: 'sliders', color: 'sky', language: ['auto'], hint: 'Uses the languages supported by the installed checkpoint.', license: 'Weights · CC BY-NC 4.0', source: 'https://huggingface.co/SWivid/F5-TTS' },
  fish: { name: 'Fish Speech', type: 'Directed speech', icon: 'mic', color: 'rose', language: ['auto'], hint: 'Add a bracketed direction before the phrase you want to change.', license: 'Fish Audio Research License', source: 'https://huggingface.co/fishaudio/s2-pro/blob/main/LICENSE.md', cues: ['laugh', 'chuckle', 'gasp', 'sigh', 'shush', 'groan', 'cough', 'whisper', 'shouting', 'short pause'] },
  applio: { name: 'Applio / RVC', type: 'Voice conversion', icon: 'repeat', color: 'lime', language: ['auto'], hint: 'Keeps the words, timing, and delivery of your source recording.', license: 'Applio terms', source: 'https://github.com/IAHispano/Applio' },
};

export function modelName(engine) {
  return MODELS[engine]?.name;
}

export const CONTROLS = {
  exaggeration: ['Emotion', 0, 2, .01, 'Subtle', 'Expressive'],
  cfg_weight: ['Pace guidance', 0, 1, .01, 'Freer', 'More guided'],
  temperature: ['Temperature', .05, 1.5, .01, 'Consistent', 'Varied'],
  repetition_penalty: ['Repetition penalty', 1, 2, .01, 'Lower', 'Higher'],
  min_p: ['Minimum probability', 0, 1, .01, 'Lower', 'Higher'],
  top_p: ['Top-p sampling', .01, 1, .01, 'Narrow', 'Broad'],
  speed: ['Speaking speed', .5, 2, .05, 'Slower', 'Faster'],
  steps: ['Inference steps', 8, 64, 1, 'Faster', 'More steps'],
  pitch: ['Pitch shift', -24, 24, 1, 'Lower', 'Higher'],
};

export const ENGINE_CONTROLS = {
  chatterbox: [['exaggeration', 'cfg_weight'], ['temperature', 'repetition_penalty', 'min_p', 'top_p']],
  turbo: [['temperature', 'top_p'], ['repetition_penalty']],
  kokoro: [['speed'], []],
  f5: [['speed', 'steps'], []],
  fish: [['temperature', 'top_p'], ['repetition_penalty']],
  applio: [['pitch'], []],
};

const values = { exaggeration: .5, cfg_weight: .5, temperature: .8, repetition_penalty: 1.2, min_p: .05, top_p: 1, speed: 1, steps: 32, pitch: 0, seed: -1 };
const languageNames = new Intl.DisplayNames(['en'], { type: 'language' });

export function languageLabel(engine, code) {
  if (code === 'auto') return engine === 'kokoro' ? 'Voice default' : engine === 'applio' ? 'Source recording' : 'From script';
  return languageNames.of(code);
}

export function nativeKokoro(engine, voice) {
  return engine === 'kokoro' && !!voice && (voice.uses_reference ?? !voice.url?.startsWith('/previews/')) === false;
}

export function getConfig(engine, voice, cuda, saved = {}) {
  const config = { ...values, transcript: voice?.transcript || '', device: cuda && !nativeKokoro(engine, voice) ? 'cuda' : 'cpu' };
  if (engine === 'fish') Object.assign(config, { top_p: .8, repetition_penalty: 1.1 });
  if (engine === 'turbo') config.top_p = .95;
  for (const key of Object.keys(values)) {
    if (saved[key] === '' || saved[key] == null || !Number.isFinite(Number(saved[key]))) continue;
    const [, min, max, step] = controlSpec(engine, key);
    const value = Math.min(max, Math.max(min, Number(saved[key])));
    config[key] = step === 1 ? Math.round(value) : value;
  }
  if (typeof (saved.transcript ?? saved.refText) === 'string' && !voice?.transcript) config.transcript = (saved.transcript ?? saved.refText).slice(0, 4000);
  if (saved.device === 'cpu' || (saved.device === 'cuda' && cuda && !nativeKokoro(engine, voice))) config.device = saved.device;
  return config;
}

export function controlSpec(engine, key) {
  if (key === 'seed') return ['Seed', -1, 2147483647, 1];
  const [label, min, max, ...rest] = CONTROLS[key];
  return [label, engine === 'fish' && ['temperature', 'top_p'].includes(key) ? .1 : min, engine === 'fish' && key === 'temperature' ? 1 : max, ...rest];
}

export function needsTranscript(engine, voice) {
  return ['f5', 'fish'].includes(engine) && !!voice && (voice.uses_reference ?? voice.id !== 'default');
}

export function storedJSON(key, fallback) {
  try { return JSON.parse(localStorage.getItem(key)) ?? fallback; }
  catch { return fallback; }
}

export function formatTime(seconds) {
  const time = Number.isFinite(seconds) ? Math.max(0, Math.floor(seconds)) : 0;
  return Math.floor(time / 60) + ':' + String(time % 60).padStart(2, '0');
}

export function audioTrack(take, voices = []) {
  const voice = voices.find(item => item.id === take.voice && item.name === take.voice_name);
  return {
    id: take.id,
    url: '/api/library/' + encodeURIComponent(take.id) + '/audio',
    title: take.text || take.voice_name || 'Untitled take',
    detail: [take.voice_name, modelName(take.engine || 'chatterbox')].filter(Boolean).join(' · '),
    artwork: voice ? {id:voice.id,name:voice.name,detail:voice.detail,direction:voice.direction} : {id:take.voice || take.id,name:take.voice_name || 'Recording'},
    duration: take.duration,
    filename: 'formant-' + take.id.slice(0, 8) + '.wav',
  };
}

export async function api(path, options = {}) {
  const response = await fetch('/api/' + path, { cache: 'no-store', ...options });
  if (response.ok) return response.json();
  const body = await response.json().catch(() => ({}));
  const error = new Error(typeof body.detail === 'string' ? body.detail : Array.isArray(body.detail)
    ? body.detail.map(item => item.loc?.at(-1) + ' — ' + item.msg).join(' · ')
    : 'Request failed (' + response.status + ').');
  error.status = response.status;
  throw error;
}

export function post(path, data, options) {
  return api(path, { ...options, method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) });
}

export function upload(path, file, name = file.name) {
  const body = new FormData();
  body.append('file', file, name);
  return api(path, { method: 'POST', body });
}

export async function openTraining() {
  let training;
  for (const delay of [0, 750, 2000, 4000]) {
    if (delay) await new Promise(resolve => setTimeout(resolve, delay));
    try {
      training = await post('training', {});
      break;
    } catch (error) {
      if (!(error instanceof TypeError)) throw error;
    }
  }
  if (!training) throw Error('Start Xync Voice Design on this PC, then try Training again.');
  const url = new URL(training.url);
  if (url.origin !== 'http://127.0.0.1:6969') throw Error('Unexpected training address.');
  location.assign(url.href);
}
