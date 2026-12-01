import {jobState,markReady,setRender} from './generation.js';
import { playback } from './playback.js';
import {workspaceReady, attachClip, api, el, field, message, node, select} from '/workspace-tools.js';

let audition = null;
let active = localStorage.getItem('formant.designJob') || '';

let saved = [];

let suggestion = null;
const traits = {
  Character: ['Female', 'Male', 'Androgynous'],
  Age: ['Young adult', 'Middle-aged', 'Older adult'],
  Accent: ['American', 'British', 'Australian', 'Canadian', 'Irish', 'Indian'],
  Pitch: ['Low', 'Mid-range', 'High'],
  Delivery: ['Conversational', 'Narrated', 'Whispered', 'Broadcast', 'Theatrical'],
  Pace: ['Unhurried', 'Even', 'Brisk']
};
const hints = {
  Female: /\b(?:woman|female)\b/i, Male: /\b(?:man|male)\b/i,
  'Older adult': /\b(?:older|elderly|mature)\b/i, 'Young adult': /\byoung\b/i,
  Narrated: /\b(?:narrator|narration|audiobook)\b/i, Whispered: /\bwhisper(?:ing|ed)?\b/i,
  Broadcast: /\b(?:anchor|broadcast|morning news)\b/i, Low: /\blow (?:pitch|voice|register)\b/i,
  High: /\bhigh (?:pitch|voice|register)\b/i, Unhurried: /\b(?:unhurried|slow|measured)\b/i
};
function updateTraitHints() {
  for (const control of el('traits').querySelectorAll('select')) {
    const text = el('direction').value.toLowerCase();
    const found = traits[control.dataset.trait].find(value => (hints[value] || new RegExp('\\b' + value + '\\b', 'i')).test(text));
    control.options[0].textContent = found ? 'From description · ' + found : 'From description';
  }
}
for (const [label, options] of Object.entries(traits)) {
  const control = select([['','From description'], ...options.map(value => [value,value])]);
  control.dataset.trait = label;
  el('traits').append(field(label, control));
}
el('direction').addEventListener('input',updateTraitHints);

function button(label, fn) {
  const b = node('button', label);
  b.type = 'button';
  b.addEventListener('click', () => Promise.resolve().then(fn).catch(err => message(err.message)));
  return b;
}
function tab(isSaved) {
  el('designView').hidden = isSaved;
  el('savedView').hidden = !isSaved;
  el('editTab').setAttribute('aria-pressed', String(!isSaved));
  el('savedTab').setAttribute('aria-pressed', String(isSaved));
}
if(matchMedia('(max-width:900px)').matches) el('designComposer').open=false;
el('editTab').onclick = () => tab(false);
el('savedTab').onclick = () => tab(true);

function destinations(voice) {
  const group = node('div',undefined,'row workspace-destination');
  const destination = select([['/','Voice studio'],['/production.html','Production'],['/dubbing.html','Dubbing']]);
  destination.setAttribute('aria-label','Workspace for '+voice.name);
  const open = button('Use voice', () => {
    if (destination.value === '/') {
      const last = localStorage.getItem('formant.engine');
      const allowed = voice.engines || ['chatterbox','turbo','kokoro','f5','fish'];
      const engine = allowed.includes(last) ? last : allowed[0];
      localStorage.setItem('formant.engine',engine);
      localStorage.setItem('formant.selectedVoice.' + engine,voice.id);
      location.assign('/');
    } else location.assign(destination.value + '?voice=' + encodeURIComponent(voice.id));
  });
  group.append(destination,open);
  return group;
}
function auditionTrack(take) {
  return {url:'/api/library/'+take.id+'/audio', title:take.text,
    detail:'Audition · '+take.language+' · '+new Date(take.created*1000).toLocaleDateString(),
    artwork:{id:take.id,name:take.direction,direction:take.direction},duration:take.duration,filename:'audition-'+take.id.slice(0,8)+'.wav'};
}
function loadStarter(item) {
  tab(false);
  el('designComposer').open = true;
  el('direction').value = item.prompt || item.direction;
  el('script').value = item.transcript;
  el('language').value = item.language || 'English';
  suggestion = {direction:el('direction').value, name:item.name};
  el('result').close();
  audition = null;
  for (const control of el('traits').querySelectorAll('select')) control.value = '';
  updateTraitHints();
  el('direction').focus();
}
const MODEL_NAMES = {chatterbox:'Chatterbox', turbo:'Chatterbox Turbo', kokoro:'Kokoro', f5:'F5-TTS', fish:'Fish Speech'};
const engineBoxes = () => [...el('profileEngines').querySelectorAll('input[type=checkbox]')];
const chosenEngines = () => engineBoxes().filter(box => box.checked).map(box => box.value);
function syncSave() {
  const profile = audition && saved.find(v => v.id === audition.id);
  const fits = audition && audition.duration > 5 && audition.duration <= 30;
  const engines = chosenEngines();
  const changed = profile && engines.join() !== profile.engines.join();
  el('save').textContent = profile ? 'Update models' : 'Save voice profile';
  el('save').disabled = !fits || !engines.length || (profile && !changed);
}
el('profileEngines').addEventListener('change', syncSave);
function showResult(take) {
  audition = take;
  const url = '/api/design/auditions/' + take.id + '/audio';
  const profile = saved.find(v => v.id === take.id);
  const fits = take.duration > 5 && take.duration <= 30;
  if (!el('result').open) el('result').showModal();
  el('profileStatus').textContent='';
  el('resultInfo').textContent = take.language + ' · ' + take.duration.toFixed(1) + ' seconds · ' + take.device.toUpperCase();
  attachClip(el('resultClip'),auditionTrack(take));
  el('useSaved').replaceChildren(...(profile ? [destinations(profile)] : []));
  el('download').href = url;
  el('transcript').value = profile?.transcript || take.text;
  el('profileName').value = profile?.name || (suggestion?.direction === take.direction ? suggestion.name : '');
  el('profileName').readOnly = el('transcript').readOnly = Boolean(profile);
  for (const box of engineBoxes()) box.checked = profile ? profile.engines.includes(box.value) : true;
  syncSave();
  el('saveHint').textContent = profile ? 'Saved as ' + profile.name + '. Choose which models can use it.' : fits ? 'Check the transcript against the recording, then choose where this voice is available.' : 'To save this voice, adjust the script for a reading longer than 5 seconds and at most 30 seconds.';
}
function reuse(take) {
  let direction=take.direction;
  const overrides={};
  for(const [label,values] of Object.entries(traits).reverse()){
    const value=values.find(v=>direction.endsWith('. '+label+' '+v.toLowerCase()));
    if(value){overrides[label]=value;direction=direction.slice(0,-('. '+label+' '+value.toLowerCase()).length);}
  }
  loadStarter({direction,transcript:take.text,language:take.language,name:''});
  for(const control of el('traits').querySelectorAll('select'))control.value=overrides[control.dataset.trait]||'';
  if(Object.keys(overrides).length)el('traits').closest('details').open=true;
  el('device').value=take.requested_device==='cpu'?'cpu':'auto';
  el('designSeed').value=take.seed ?? -1;
  el('starters').refreshVoiceList?.();
}
el('closeEditor').onclick=()=>el('result').close();
window.addEventListener('edit-audition',event=>showResult(event.detail));
window.addEventListener('reuse-audition',event=>reuse(event.detail));
function savedRow(voice, buttons) {
  const wrap = node('article',undefined,'saved-recording');
  const clip = node('formant-clip');
  attachClip(clip,{url:voice.url,title:voice.name,detail:voice.direction,duration:voice.duration,artwork:voice});
  const options = node('details');
  const summary = node('summary','Options');
  const actions = node('div',undefined,'row');
  actions.append(...buttons);
  options.append(summary,node('p',voice.direction,'note'),
    node('p','Available in ' + voice.engines.map(key => MODEL_NAMES[key]).join(', '),'note profile-models'),actions);
  wrap.append(clip,options);
  return wrap;
}
async function refresh() {
  saved = await api('design/voices');
  el('saved').replaceChildren(...saved.map(v => savedRow(v,[
    button('Edit direction',()=>loadStarter(v)),destinations(v),button('Remove',async()=> {
      if (!confirm('Remove '+v.name+' from your saved voice library?')) return;
      if(playback.getSnapshot().track?.url===v.url) playback.select(null);
      await api('voices/'+v.id,'DELETE'); await refresh();
      if (audition?.id === v.id) showResult(audition);
    })
  ])));
  if (!saved.length) el('saved').append(node('p','Generate an audition and save it as a voice profile.','note'));
}
function state() {
  el('render').disabled = Boolean(active);
}
async function poll() {
  if (!active) return;
  const key = active;
  try {
    const j = await api('jobs/'+key);
    if (key !== active) return;
    setRender('design',jobState(j,'Generating audition',cancelAudition));
    if (['completed','failed','cancelled'].includes(j.status)) {
      active = ''; localStorage.removeItem('formant.designJob'); state();
      setRender('design',null);
      if (j.status==='completed' && j.take) {
        markReady('design',[j.take.id]);
        tab(false); playback.select(auditionTrack(j.take));
        el('lastDesignSeed').textContent='Last generated seed '+j.take.seed;
        window.dispatchEvent(new CustomEvent('recordings-changed',{detail:{record:{...j.take,kind:'design'}}}));
      }
      if (j.error) message(j.error);
      return;
    }
  } catch (e) {
    setRender('design',e.status===404?null:{title:'Generating audition',detail:'Reconnecting to the engine…'});
    if (e.status === 404) { active = ''; localStorage.removeItem('formant.designJob'); state(); await refresh(); }
    message(e.message);
  }
  if (active) setTimeout(poll,1500);
}
el('designForm').onsubmit = async event => {
  event.preventDefault();
  if (active) return;
  el('render').disabled = true; message(''); tab(false);
  setRender('design',{title:'Generating audition',detail:'Submitting recording…'});
  const traits = [...el('traits').querySelectorAll('select')].filter(c => c.value).map(c => c.dataset.trait + ' ' + c.value.toLowerCase());
  try {
    const direction = [el('direction').value.trim(), ...traits].join('. ');
    const job = await api('jobs','POST',{engine:'design',text:el('script').value.trim(),direction,
                                         seed:Number(el('designSeed').value),language:el('language').value,device:el('device').value});
    active = job.id; localStorage.setItem('formant.designJob',active); state(); poll();
  } catch (e) { setRender("design",null);message(e.message); state(); }
};
function cancelAudition(){
  if(active)api('jobs/'+active,'DELETE').catch(error=>message(error.message));
}
el('save').onclick = async () => {
  if (!audition) return;
  if (!el('profileName').value.trim()) { el('profileStatus').textContent='Give this voice a profile name.'; el('profileName').focus(); return; }
  if (!el('transcript').value.trim()) { el('profileStatus').textContent='Enter the words you hear in this recording.'; el('transcript').focus(); return; }
  const engines = chosenEngines();
  if (!engines.length) { el('profileStatus').textContent='Choose at least one model for this voice.'; return; }
  const existing = saved.some(v => v.id === audition.id);
  el('save').disabled = true;
  try {
    if (existing) await api('design/voices/'+audition.id+'/engines','PUT',{engines});
    else await api('design/auditions/'+audition.id+'/save','POST',{name:el('profileName').value.trim(),transcript:el('transcript').value.trim(),engines});
    await refresh(); showResult(audition);
    el('profileStatus').textContent=(existing?'Updated. ':'Voice saved. ')+'Available in '+engines.map(key => MODEL_NAMES[key]).join(', ')+'.';
  } catch (e) { syncSave(); el('profileStatus').textContent=e.message; }
};
try {
  const {voices, languages} = await api('design/starters');
  for (const language of languages) el('language').add(new Option(language,language));
  el('direction').value = voices[0]?.prompt || '';
  function drawStarters() {
    el('starters').options = {voices, selected:voices.find(v=>v.prompt===el('direction').value)?.id,
      playingUrl: playback.getSnapshot().playing ? playback.getSnapshot().track?.url : '',
      onSelect: v=>{loadStarter(v);drawStarters();},
      onPreview: v=>playback.select({url:v.url,title:v.name,detail:'Starting voice',artwork:v},true)};
  }
  el('direction').addEventListener('input',drawStarters);
  el('starters').refreshVoiceList = drawStarters;
  drawStarters();
  updateTraitHints();
  await refresh(); state();
  const latest=(await api('library?kind=design&limit=1')).items[0];
  if(latest?.seed!=null)el('lastDesignSeed').textContent='Last generated seed '+latest.seed;
  const params=new URLSearchParams(location.search);
  const id=params.get('edit')||params.get('reuse');
  if(id){const take=await api('library/'+encodeURIComponent(id));if(take.kind==='design'){(params.has('edit')?showResult:reuse)(take);window.history.replaceState(null,'',location.pathname);}}
  if (active) poll();
} catch (e) { message(e.message); } finally { workspaceReady(); }
