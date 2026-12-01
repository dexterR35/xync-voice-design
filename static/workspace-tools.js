import { playback } from './playback.js';
export const el = id => document.getElementById(id);
export function node(tag, text, className) {
  const result = document.createElement(tag);
  if (text !== undefined) result.textContent = text;
  if (className) result.className = className;
  return result;
}
export function message(value = '') { el('message').textContent = value; }
export async function api(path, method = 'GET', value) {
  const form = value instanceof FormData;
  const opts = {method, credentials:'same-origin'};
  if (value !== undefined) {
    opts.body = form ? value : JSON.stringify(value);
    if (!form) opts.headers = {'Content-Type':'application/json'};
  }
  const response = await fetch('/api/' + path, opts);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = typeof data.detail === 'string' ? data.detail : data.detail?.[0]?.msg;
    const error = new Error(detail || 'Studio request failed (' + response.status + ').');
    error.status = response.status;
    throw error;
  }
  return data;
}
export function action(control, work) {
  control.addEventListener('click', async () => {
    if (control.disabled || control.getAttribute('aria-busy')==='true') return;
    control.setAttribute('aria-busy','true');
    message();
    try { await work(); }
    catch (error) { message(error.message); }
    finally { control.removeAttribute('aria-busy'); }
  });
}
export function field(title, control) {
  const label = node('label', title); label.append(control); return label;
}
export function select(options, current) {
  const result = node('select');
  for (const [value, label] of options) result.add(new Option(label, value));
  if (current !== undefined && options.some(([v]) => v === current)) result.value = current;
  return result;
}
export function saveText(name, text, type = 'text/plain') {
  const url = URL.createObjectURL(new Blob([text], {type}));
  const link = node('a'); link.href = url; link.download = name; link.click(); setTimeout(() => URL.revokeObjectURL(url), 2000);
}
export const engineNames = {chatterbox:'Chatterbox',turbo:'Chatterbox Turbo',fish:'Fish Speech',kokoro:'Kokoro',f5:'F5-TTS'};
export function clock(seconds) {
  const n = Math.max(0, Math.floor(seconds || 0));
  return Math.floor(n / 60) + ':' + String(n % 60).padStart(2, '0');
}
export const languages = {en:'English',ro:'Romanian',es:'Spanish',fr:'French',de:'German',it:'Italian',pt:'Portuguese',nl:'Dutch',ja:'Japanese',zh:'Chinese',ko:'Korean',hi:'Hindi',ar:'Arabic',pl:'Polish',ru:'Russian',uk:'Ukrainian',tr:'Turkish',sv:'Swedish',da:'Danish',fi:'Finnish',hu:'Hungarian',cs:'Czech',el:'Greek',he:'Hebrew',id:'Indonesian',vi:'Vietnamese',th:'Thai'};
export function languageOptions(current) {
  const pairs = Object.entries(languages);
  if (current && !languages[current]) pairs.push([current,current]);
  return pairs;
}
export async function recordButton(button, onRecorded) {
  if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
    message('Microphone recording requires localhost or HTTPS and a browser with recording support. You can upload audio here.'); return;
  }
  if (button.recorder?.state === 'recording') { button.recorder.stop(); return; }
  const initial = button.textContent;
  const stream = await navigator.mediaDevices.getUserMedia({audio:true});
  let recorder;
  try { recorder = new MediaRecorder(stream); } catch (err) { stream.getTracks().forEach(t=>t.stop()); throw err; }
  const chunks = [];
  recorder.ondataavailable = event => { if (event.data.size) chunks.push(event.data); };
  recorder.onstop = async () => {
    clearTimeout(limit);
    stream.getTracks().forEach(t => t.stop());
    button.textContent = initial;
    const type = recorder.mimeType || 'audio/webm';
    const ext = type.includes('mp4') ? 'm4a' : type.includes('ogg') ? 'ogg' : 'webm';
    try { await onRecorded(new File(chunks, 'Dictation.' + ext, {type})); }
    catch (error) { message(error.message); }
  };
  recorder.start(1000); button.recorder = recorder; button.textContent = 'Stop recording';
  const limit = setTimeout(() => { if (recorder.state === 'recording') recorder.stop(); }, 10 * 60 * 1000);
}

export function attachClip(host, track, media) {
  host.clip = {track, media};
}

let previousPreview;
playback.subscribe(() => {
  const {playing,track} = playback.getSnapshot();
  const url = playing ? track?.url : '';
  if (url === previousPreview) return;
  previousPreview = url;
  for (const browser of document.querySelectorAll('formant-voices')) browser.refreshVoiceList?.();
});

// Applying a designed voice is an explicit edit to the selected chapter or speaker.
export function offerVoice(host, apply) {
  const id = new URLSearchParams(location.search).get('voice');
  if (!id) return;
  const button = node('button','Apply designed voice','apply-designed');
  button.type = 'button';
  host.append(button);
  api('voices?engine=chatterbox').then(voices => {
    const voice = voices.find(item => item.id === id);
    if (!voice) { button.remove(); message('This designed voice is no longer in the library.'); return; }
    button.textContent = 'Apply ' + voice.name;
    action(button, async () => {
      await apply(id);
      const route = new URL(location.href);
      route.searchParams.delete('voice');
      history.replaceState(null,'',route);
      button.remove();
    });
  }).catch(error => { button.remove(); message(error.message); });
}
export function castingLibrary(select, voices, host) {
  let browser = host || select.closest('label').nextElementSibling;
  if(browser?.localName !== 'formant-voices') {
    browser = document.createElement('formant-voices');
    browser.className='casting-library';
    select.closest('label').after(browser);
  }
  function draw(){
    browser.options = { voices, selected:select.value,
      playingUrl:previousPreview || '',
      onSelect:v=>{
        if(select.matches(':disabled'))return;
        select.value=v.id;
        select.dispatchEvent(new Event('change',{bubbles:true}));
        draw();
      },
      onPreview:v=>playback.select({url:v.url,title:v.name,detail:'Voice preview',artwork:v},true)

    };
  }
  browser.refreshVoiceList=draw;
  select.addEventListener('change',()=>{if(browser.refreshVoiceList===draw)draw();},{signal:replaceListener(select)});
  draw();
}
const castListeners=new WeakMap();
function replaceListener(select){
  castListeners.get(select)?.abort();
  const controller=new AbortController();
  castListeners.set(select,controller);
  return controller.signal;
}

export function workspaceReady() { document.body.removeAttribute("data-initializing"); }
