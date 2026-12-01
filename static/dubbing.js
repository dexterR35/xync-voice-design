import {setRender,markReady} from './generation.js';
import {createTimeline} from './dubbing-timeline.js';
import { playback } from './playback.js';
import {workspaceReady, attachClip,offerVoice,castingLibrary,el,node,api,action,field,select,message,engineNames,clock,languages,languageOptions,recordButton} from './workspace-tools.js';

const base = 'dubbing/projects';
const voicesCache = new Map();
let active, chosenFile, selectedTarget, dirty = false, busy = false, poll, viewEpoch = 0;
const route = (suffix='') => base + '/' + active.id + suffix;
const activeOp = p => ['running','queued','cancelling'].includes(p?.status);
const castControls = new Map();
function markDirty() { dirty = true; el('phase').textContent = 'Unsaved edits'; }
function setBusy(value) {
  busy = value;
  el('editing').disabled = el('settingsFields').disabled = value || activeOp(active);
  el('deleteProject').disabled = value || activeOp(active);
  el('import').disabled = el('importOnly').disabled = value || !chosenFile;
  for (const item of el('projects').querySelectorAll('button')) item.disabled = value;
}
function setFile(file) {
  if (!file || file.size < 1 || file.size > 256*1024**2) throw Error('Choose media under 256 MiB.');
  chosenFile = file; el('fileLabel').textContent = file.name; setBusy(busy);
}
function canLeave() { return !dirty || confirm('Discard the unsaved edits in this project?'); }
window.addEventListener('beforeunload', event => { if (dirty) {event.preventDefault();event.returnValue='';} });
const sample = {
  spanish:{code:'es',label:'Spanish',text:'Cuando se apagan las luces, la ciudad empieza a cantar. Escucha con atención.'},
  french:{code:'fr',label:'French',text:'Quand les lumières s’éteignent, la ville se met à chanter. Écoutez bien.'}
};
function linkPlayers(a,b,control,proportional=false,signal) {
  const mirrored=new WeakMap();
  const other = (from,to) => {
    const seek = () => {
      if (!control.checked || !Number.isFinite(from.duration) || !Number.isFinite(to.duration)) return;
      const point=Math.min(to.duration, proportional ? from.currentTime / from.duration * to.duration : from.currentTime);
      if (Number.isFinite(point) && Math.abs(to.currentTime-point) > .12) {mirrored.set(to,point);to.currentTime=point;}
    };
    from.addEventListener('play',()=>{to.pause();seek();},{signal});
    from.addEventListener('timeupdate',()=>{if(!from.paused)seek();},{signal});
    from.addEventListener('seeked',()=>{
      const point=mirrored.get(from);mirrored.delete(from);
      if(point===undefined || Math.abs(point-from.currentTime)>.12)seek();
    },{signal});
    from.addEventListener('pause',()=>{if(to.paused)seek();},{signal});
  };
  other(a,b);other(b,a);
}
function changeDemo() {
  const key=el('demoLanguage').value, data=sample[key];
  playback.release(el('demoDub'));
  el('demoDub').src='/dubbing-demo/'+key+'.wav';
  attachClip(el('demoWaveB'),{url:el('demoDub').src,title:data.label+' · dubbed',detail:data.text},el('demoDub'));
}
linkPlayers(el('demoOriginal'),el('demoDub'),el('demoSync'),true);
attachClip(el('demoWaveA'),{url:el('demoOriginal').src,title:'English · original',detail:'When the lights go down, the city begins to sing. Listen closely.'},el('demoOriginal'));changeDemo();
el('demoLanguage').onchange=changeDemo;
for (const [value,label] of [['auto','Detect automatically'],...languageOptions()]) el('sourceLang').add(new Option(label,value));
el('speakerCount').add(new Option('Detect speakers automatically','0'));
for(let i=1;i<=8;i++) el('speakerCount').add(new Option(i===1?'One speaker':i+' speakers',String(i)));
for(const [code,label] of languageOptions()) {el('languageCodes').append(new Option(label,code));el('firstTarget').add(new Option(label,code));}
el('firstTarget').value='es';
for(const [from,to] of [['sourceLang','editSource'],['speakerCount','editSpeakers']]){
  for(const option of el(from).options)el(to).add(option.cloneNode(true));
}
el('sourceFile').onchange = () => {try {setFile(el('sourceFile').files[0]);} catch(e){message(e.message);}};
for(const type of ['dragenter','dragover']) el('dropbox').addEventListener(type,e=>{e.preventDefault();el('dropbox').classList.add('over');});
el('dropbox').ondragleave=()=>el('dropbox').classList.remove('over');
el('dropbox').ondrop=e=>{e.preventDefault();el('dropbox').classList.remove('over');try{setFile(e.dataTransfer.files[0]);}catch(err){message(err.message);}};
action(el('fetchUrl'),async()=>{
  const url=new URL(el('mediaUrl').value);
  if(url.protocol!=='https:')throw Error('Enter a direct HTTPS media URL.');
  let response;
  try {response=await fetch(url,{credentials:'omit',referrerPolicy:'no-referrer',signal:AbortSignal.timeout(180000)});}
  catch {throw Error('The browser could not download this link. Download the media and select the file instead.');}
  if(!response.ok||!response.body)throw Error('The media URL could not be opened.');
  const reader=response.body.getReader(),chunks=[];let size=0;
  while(true){const {value,done}=await reader.read();if(done)break;size+=value.byteLength;
    if(size>256*1024**2){await reader.cancel();throw Error('The linked file is over 256 MiB.');}chunks.push(value);}
  setFile(new File(chunks,decodeURIComponent(url.pathname.split('/').pop()||'source.mp4'),{type:response.headers.get('Content-Type')||''}));
});
action(el('microphone'),()=>recordButton(el('microphone'),file=>setFile(file)));
async function listProjects() {
  const rows=await api(base);el('projects').replaceChildren();
  if(!rows.length)el('projects').append(node('p','Your imported projects will appear here.','note'));
  for(const item of rows){
    const b=node('button',item.name,'libraryItem');b.type='button';
    b.setAttribute('aria-current',String(active?.id===item.id));
    b.append(node('small',[clock(item.duration),item.status].filter(Boolean).join(' · ')));
    action(b,async()=>{if(!busy&&canLeave())await openProject(item.id);});el('projects').append(b);
  }
}
async function openProject(id) {
  const epoch=++viewEpoch;clearTimeout(poll);
  const data=await api(base+'/'+id);
  if(epoch!==viewEpoch)return;
  dirty=false;selectedTarget=data.targets.includes(selectedTarget)?selectedTarget:data.targets[0];
  active=data;location.hash=id;const wasRendering=!!dubRequest();syncDubRow();await display();if(wasRendering)el('previewMonitors').open=true;await listProjects();schedule();
}
async function create(file,transcribe,demo) {
  if(!canLeave())return;
  setBusy(true);
  try{
    const form=new FormData();form.append('file',file);form.append('name',demo?'City lights':file.name.replace(/\.[^.]+$/,''));
    form.append('targets',demo?demo.code:el('firstTarget').value);form.append('source_language',demo?'en':el('sourceLang').value);
    form.append('speakers',demo?'1':el('speakerCount').value);
    const p=await api(base,'POST',form);active=p;dirty=false;selectedTarget=p.targets[0];
    if(demo){
      const speaker=p.speakers[0];speaker.engine='kokoro';speaker.voice=demo.code==='fr'?'ff_siwis':'ef_dora';
      speaker.overrides={...speaker.overrides,[demo.code]:{engine:speaker.engine,voice:speaker.voice}};
      await api(route(),'PUT',{revision:p.revision,speakers:p.speakers,segments:[{id:'s1',start:0,end:p.duration,speaker:speaker.id,text:'When the lights go down, the city begins to sing. Listen closely.',translations:{[demo.code]:demo.text}}]});
    }else if(transcribe) await api(route('/transcribe'),'POST',{});
    chosenFile=null;el('sourceFile').value='';el('fileLabel').textContent='Drop a file here · up to 256 MiB';
    await openProject(p.id);
  }catch(error){await listProjects();throw error;}finally{setBusy(false);}
}
action(el('import'),()=>create(chosenFile,true));
action(el('importOnly'),()=>create(chosenFile,false));
action(el('useDemo'),async()=>{
  const res=await fetch('/dubbing-demo/original.wav');
  await create(new File([await res.blob()],'City lights.wav',{type:'audio/wav'}),false,sample[el('demoLanguage').value]);
});
async function voiceList(engine) {
  if(!voicesCache.has(engine))voicesCache.set(engine,await api('voices?engine='+encodeURIComponent(engine)));
  return voicesCache.get(engine);
}
const settingsPanel = el('dubSettings');
const wideWorkspace = matchMedia('(min-width: 1100px)');
let sidebarExpanded = true;

function showSettings(open) {
  if (settingsPanel.open) settingsPanel.close();
  if (open) {
    settingsPanel.show();
    if (!wideWorkspace.matches) settingsPanel.scrollIntoView({block:'start'});
  }
  el('settingsToggle').setAttribute('aria-expanded',String(open));
}
el('settingsToggle').onclick = () => {
  const open = !settingsPanel.open;
  if (wideWorkspace.matches) sidebarExpanded = open;
  showSettings(open);
};
el('closeSettings').onclick = () => {
  if (wideWorkspace.matches) sidebarExpanded = false;
  showSettings(false);
  el('settingsToggle').focus();
};
settingsPanel.addEventListener('close', () => {
  el('settingsToggle').setAttribute('aria-expanded',String(settingsPanel.open));
});
wideWorkspace.addEventListener('change', () => showSettings(wideWorkspace.matches && sidebarExpanded));
showSettings(wideWorkspace.matches);

const settingsTabs = [...settingsPanel.querySelectorAll('[role=tab]')];
function switchSettingsTab(current) {
  for (const tab of settingsTabs) {
    const selected = tab === current;
    tab.setAttribute('aria-selected',String(selected));
    tab.tabIndex = selected ? 0 : -1;
    el(tab.getAttribute('aria-controls')).hidden = !selected;
  }
}
settingsTabs.forEach((tab,index) => {
  tab.onclick = () => switchSettingsTab(tab);
  tab.onkeydown = event => {
    const last = settingsTabs.length - 1;
    const next = {ArrowLeft:index ? index - 1 : last, ArrowRight:index === last ? 0 : index + 1, Home:0, End:last}[event.key];
    if (next === undefined) return;
    event.preventDefault();
    switchSettingsTab(settingsTabs[next]);
    settingsTabs[next].focus();
  };
});

const castSelector = el('castSpeaker');
castSelector.onchange = () => {
  for (const wrapper of el('cast').children) wrapper.hidden = wrapper.dataset.speaker !== castSelector.value;
};
async function showCast(preferredSpeaker = castSelector.value) {
  const host=el('cast');host.replaceChildren();castControls.clear();
  const epoch=viewEpoch,lang=selectedTarget;
  castSelector.replaceChildren(...active.speakers.map(s => new Option(s.name,s.id)));
  if (active.speakers.some(s => s.id === preferredSpeaker)) castSelector.value = preferredSpeaker;
  for(const speaker of active.speakers) {
    if (epoch !== viewEpoch || lang !== selectedTarget) return;
    const settings=speaker.overrides?.[lang]||speaker;
    const wrapper=node('div',undefined,'stack'),group=node('div',undefined,'cols');
    wrapper.dataset.speaker = speaker.id;
    wrapper.hidden = speaker.id !== castSelector.value;
    const name=node('input');name.value=speaker.name;name.maxLength=80;
    name.oninput=()=>{speaker.name=name.value;castSelector.selectedOptions[0].textContent=name.value;markDirty();timeline.refresh();};
    wrapper.append(field('Speaker name',name),group);
    const engine=select(Object.entries(engineNames),settings.engine);
    const voice=node('select');group.append(field('Voice engine',engine),field('Voice for '+(languages[lang]||lang),voice));
    host.append(wrapper);
    const transcript=node('textarea');transcript.rows=2;transcript.maxLength=4000;transcript.value=settings.transcript||'';
    const trField=field('Exact reference transcript',transcript);wrapper.append(trField);
    castControls.set(speaker.id,{engine,voice,transcript,choices});transcript.oninput=markDirty;
    let voiceItems=[];
    function referenceField(){
      const item=voiceItems.find(v=>v.id===voice.value);
      trField.hidden=!['fish','f5'].includes(engine.value)||item?.transcript||voice.value==='default';
    }
    async function choices(wanted){
      const e=engine.value;voice.disabled=true;
      try{const list=await voiceList(e);if(epoch!==viewEpoch||engine.value!==e)return;
        voiceItems=list;voice.replaceChildren(...list.map(v=>new Option(v.name,v.id)));if(list.some(v=>v.id===wanted))voice.value=wanted;
        castingLibrary(voice,list);
        referenceField();
      }finally{voice.disabled=false;}
    }
    engine.onchange=async()=>{markDirty();try{await choices();}catch(err){message(err.message);}};
    voice.onchange=()=>{transcript.value='';referenceField();markDirty();};await choices(settings.voice);
  }
}
offerVoice(el('applySpeaker'),async id=>{
  const controls=castControls.get(castSelector.value);
  if(!controls || busy || activeOp(active))throw Error('Choose an editable speaker track.');
  if(![...controls.voice.options].some(option=>option.value===id)){
    controls.engine.value='chatterbox';await controls.choices(id);
  }
  controls.voice.value=id;controls.voice.dispatchEvent(new Event('change',{bubbles:true}));
});
function editSpeakerTrack(id) {
  if (!castControls.has(id)) return;
  if (wideWorkspace.matches) sidebarExpanded = true;
  if (!settingsPanel.open) showSettings(true);
  switchSettingsTab(el('voicesTab'));
  castSelector.value = id;
  castSelector.onchange();
  castSelector.focus({preventScroll:true});
}
const timeline = createTimeline(() => active, () => selectedTarget, markDirty, editSpeakerTrack);
function exportLink(label,url){const a=node('a',label,'act');a.href=url;a.download='';el('downloads').append(a);}
let linkedPlayback;
function media() {
  const source=el('sourcePlayer'),urls=active.exports?.[selectedTarget]||{},dub=el('dubPlayer');
  linkedPlayback?.abort();
  dub.firstElementChild?.pause();
  if(source.dataset.project!==active.id){
    source.firstElementChild?.pause();
    el('previewMonitors').open = active.has_video;
    source.dataset.project=active.id;const player=node(active.has_video?'video':'audio');player.controls=false;player.preload='metadata';player.src=active.source_url||'/api/'+route('/source');const clip=node('formant-clip');source.replaceChildren(player,clip);
    attachClip(clip,{url:active.preview_url,title:active.name,detail:'Original audio',duration:active.duration},player);
  }
  dub.replaceChildren();el('dubPlayerTitle').textContent=(languages[selectedTarget]||selectedTarget)+' · dub';
  if(urls.audio){const player=node(urls.video?'video':'audio');player.controls=false;player.preload='metadata';
    player.src=(urls.video||urls.audio)+'?v='+active.revision;const clip=node('formant-clip');dub.append(player,clip);
    attachClip(clip,{url:urls.audio+'?v='+active.revision,waveUrl:'/api/library/'+urls.id+'/audio',libraryId:urls.id,transcript:active.segments.map(s=>s.translations[selectedTarget]||s.text).join('\n'),
      reuse:()=>reuseDub(urls.id),changed:()=>{delete active.exports[selectedTarget];media();},title:active.name,detail:el('dubPlayerTitle').textContent},player);
    if(urls.video)player.addEventListener('error',()=>{player.src=urls.audio+'?v='+active.revision;
      message('Playing the dubbed audio preview for this video format.');},{once:true});
    linkedPlayback = new AbortController();
    linkPlayers(source.firstElementChild,player,el('sync'),false,linkedPlayback.signal);}
  el('dubHint').hidden=!!urls.audio;el('downloads').replaceChildren();
  if(active.segments.length)exportLink('Source SRT','/api/'+route('/transcript.srt'));
  if(urls.audio)exportLink('Dubbed WAV',urls.audio);
  if(urls.video)exportLink('Dubbed video',urls.video);
  if(urls.srt)exportLink('Translated SRT',urls.srt);
  const original=source.querySelector('video,audio');
  original.onerror=()=>{
    const fallback=new URL(active.preview_url,location.href).href;
    if(original.src===fallback)return;
    original.src=fallback;message('Playing the audio preview for this source format.');
  };
  if(!el('downloads').childElementCount)el('downloads').append(node('span','Caption and media downloads appear as each step finishes.','note'));
}
function phase() {
  el('phase').textContent=active.error||active.phase||active.status;
  el('cancelOp').hidden=!activeOp(active)||!!dubRequest();setBusy(busy);
}
async function display(){
  el('demo').hidden=true;el('project').hidden=false;el('projectHeading').textContent=active.name;
  el('projectName').value=active.name;
  if(!Array.from(el('editSource').options).some(o=>o.value===active.source_language))el('editSource').add(new Option(active.source_language,active.source_language));
  el('editSource').value=active.source_language;el('editSpeakers').value=String(active.speaker_count??active.speakers.length);
  el('target').replaceChildren(...active.targets.map(t=>new Option(languages[t]||t,t)));
  el('target').value=selectedTarget;el('tone').value=active.tone||'';el('timing').value=active.timing||'natural';el('mix').value=Math.round((active.original_mix||0)*100);
  el('translator').value=active.translator||'qwen';el('toneField').hidden=el('translator').value==='argos';
  el('bedControls').hidden=!active.has_bed;el('originalLevel').hidden=!!active.has_bed;
  el('bedMix').value=Math.round((active.bed_mix??1)*100);el('bedName').textContent=active.bed_name||'';
  playback.release(el('bedPreview'));
  if(active.bed_url){
    el('bedPreview').src=active.bed_url+'?v='+active.revision;
    attachClip(el('bedClip'),{url:el('bedPreview').src,title:active.bed_name,detail:'Backing track'},el('bedPreview'));
  }
  else el('bedPreview').removeAttribute('src');
  phase();media();timeline.refresh(undefined,true);await showCast();
}
function collect(){
  for(const speaker of active.speakers){
    const c=castControls.get(speaker.id);
    if(!c?.voice.value)throw Error('Choose an available voice for each speaker.');
    if(!speaker.name.trim())throw Error('Give each speaker a name.');
    speaker.overrides??={};speaker.overrides[selectedTarget]={engine:c.engine.value,voice:c.voice.value,transcript:c.transcript.value};
  }
  for(const s of active.segments)if(!Number.isFinite(s.start)||!Number.isFinite(s.end)||s.end<=s.start||s.start<0||!s.text.trim())throw Error('Each caption needs dialogue and an end time after its start.');
  const name=el('projectName').value.trim();if(!name)throw Error('Enter a project name.');
  return {revision:active.revision,name,source_language:el('editSource').value,speaker_count:Number(el('editSpeakers').value),
    segments:active.segments,speakers:active.speakers,targets:active.targets,
    tone:el('tone').value,translator:el('translator').value,timing:el('timing').value,
    original_mix:Number(el('mix').value)/100,bed_mix:Number(el('bedMix').value)/100};
}
async function save() {
  const data=collect();active=await api(route(),'PUT',data);dirty=false;phase();
}
function dubKey(){return 'formant.renderDub.'+active.id;}
function dubRequest(){return JSON.parse(sessionStorage.getItem(dubKey())||'null');}
function dubProgress(request,detail,cancel=true){
  setRender('dub',request?{title:request.target?(languages[request.target]||request.target)+' · dubbed audio':active.name,
    detail,cancel:cancel?()=>el('cancelOp').click():null}:null);
}
function startDubRow(target){
  const before=Object.fromEntries(Object.entries(active.exports||{}).map(([lang,out])=>[lang,out.id]));
  const request={target,before};
  sessionStorage.setItem(dubKey(),JSON.stringify(request));
  el('previewMonitors').open=true;
  dubProgress(request,'Submitting recording…',false);
}
function syncDubRow(){
  const request=dubRequest();
  if(!request){setRender('dub',null);return;}
  if(activeOp(active)){dubProgress(request,active.phase);return;}
  const created=Object.entries(active.exports||{}).filter(([lang,out])=>
    (!request.target||request.target===lang) && out.id && out.id!==request.before[lang]);
  if(created.length){
    markReady('dub',created.map(([,out])=>out.id));
    if(!created.some(([lang])=>lang===selectedTarget))selectedTarget=created[0][0];
    el('previewMonitors').open=true;
  }else setRender('dub',null);
  sessionStorage.removeItem(dubKey());
}
function schedule() {
  clearTimeout(poll);if(!activeOp(active))return;
  const id=active.id;poll=setTimeout(async()=>{
    if(active?.id!==id)return;
    try{const fresh=await api(route());if(active?.id!==id)return;active=fresh;syncDubRow();phase();
      if(!activeOp(fresh)){await display();await listProjects();}
    }catch(e){message(e.message);}schedule();
  },1200);
}
async function start(op){
  if(op==='transcribe'&&active.segments.length&&!confirm('Replace the current captions with a new transcription?'))return;
  const overwrite=op==='translate'&&active.segments.some(s=>s.translations?.[selectedTarget]);
  if(overwrite&&!confirm('Replace the translation for this language?'))return;
  setBusy(true);
  try{if(dirty)await save();if(op==='render')startDubRow(selectedTarget);active=await api(route('/'+op+(op==='transcribe'?'':'?target='+encodeURIComponent(selectedTarget)+(overwrite?'&overwrite=true':''))),'POST',{});syncDubRow();phase();if(!activeOp(active))await display();schedule();}
  catch(error){sessionStorage.removeItem(dubKey());setRender('dub',null);throw error;}
  finally{setBusy(false);}
}
action(el('save'),async()=>{setBusy(true);try{await save();await display();message('Project saved.');}finally{setBusy(false);}});
for(const op of ['render','translate','transcribe'])action(el(op),()=>start(op));
action(el('dubAll'),async()=>{
  setBusy(true);
  try {if(dirty)await save();startDubRow(null);active=await api(route('/dub-all'),'POST',{});syncDubRow();phase();if(!activeOp(active))await display();schedule();}
  catch(error){sessionStorage.removeItem(dubKey());setRender('dub',null);throw error;}
  finally {setBusy(false);}
});
action(el('cancelOp'),async()=>{active=await api(route('/cancel'),'POST',{});phase();schedule();});
action(el('deleteProject'),async()=>{if(!confirm('Delete this project and its media exports?'))return;
  for(const player of el('project').querySelectorAll('audio,video')){player.pause();player.removeAttribute('src');player.load();}
  try{await api(route(),'DELETE');location.replace('/dubbing.html');}
  catch(error){delete el('sourcePlayer').dataset.project;await display();throw error;}});
el('target').onchange=async()=>{
  const target=el('target').value;
  setBusy(true);
  try{if(dirty)await save();selectedTarget=target;media();timeline.refresh(undefined,true);await showCast();}
  catch(e){el('target').value=selectedTarget;message(e.message);}
  finally{setBusy(false);}
};
action(el('addLanguage'),async()=>{
  const raw=el('newLang').value.trim();if(!/^[a-z]{2,3}(-[a-zA-Z]{2})?$/.test(raw))throw Error('Enter a language code such as ro, fr or es-MX.');
  const [base,region]=raw.split('-'),lang=region?base+'-'+region.toUpperCase():base;
  const data=collect();
  if(!data.targets.includes(lang)&&data.targets.length>=12)throw Error('A project supports twelve target languages.');
  data.targets=[...new Set([...data.targets,lang])];
  active=await api(route(),'PUT',data);dirty=false;selectedTarget=lang;el('newLang').value='';await display();
});
action(el('removeLanguage'),async()=>{
  if(active.targets.length<2)throw Error('Keep at least one target language.');
  if(!confirm('Remove this target, its translations and its exports?'))return;
  const data=collect();
  data.targets=data.targets.filter(t=>t!==selectedTarget);
  const segments=data.segments.map(s=>({...s,translations:Object.fromEntries(Object.entries(s.translations).filter(([k])=>k!==selectedTarget))}));
  const speakers=data.speakers.map(s=>({...s,overrides:Object.fromEntries(Object.entries(s.overrides||{}).filter(([k])=>k!==selectedTarget))}));
  active=await api(route(),'PUT',{...data,segments,speakers});dirty=false;selectedTarget=active.targets[0];await display();
});
action(el('addSpeaker'),async()=>{
  if(active.speakers.length>=8)throw Error('A project supports eight speakers.');
  collect();
  active.speakers.push({id:'sp'+Date.now().toString(36),name:'Speaker '+(active.speakers.length+1),engine:'fish',voice:'default',overrides:{}});
  markDirty();await showCast(active.speakers.at(-1).id);timeline.refresh();
});
for(const key of ['mix','tone','timing','bedMix','projectName','editSource','editSpeakers'])el(key).oninput=markDirty;
el('translator').onchange=()=>{el('toneField').hidden=el('translator').value==='argos';markDirty();};
el('bedFile').onchange=async()=>{
  const file=el('bedFile').files[0];if(!file)return;
  setBusy(true);
  try{
    if(file.size>256*1024**2)throw Error('Choose a backing track under 256 MiB.');
    if(dirty)await save();
    const form=new FormData();form.append('file',file);
    active=await api(route('/bed'),'POST',form);await display();message('Backing track imported.');
  }catch(error){message(error.message);}finally{el('bedFile').value='';setBusy(false);}
};
action(el('removeBed'),async()=>{
  setBusy(true);
  try{if(dirty)await save();el('bedPreview').pause();el('bedPreview').removeAttribute('src');el('bedPreview').load();
    active=await api(route('/bed'),'DELETE');await display();message('Backing track removed.');
  }finally{setBusy(false);}
});
action(el('addSegment'),()=>{
  const start = Math.min(timeline.position, Math.max(0,active.duration - .5));
  const segment = {id:'s'+Date.now().toString(36), start, end:Math.min(active.duration,start+3),
    speaker:active.speakers[0].id, text:'', translations:{}};
  active.segments.push(segment);
  markDirty();timeline.refresh(segment.id);el('segments').querySelector('textarea').focus();

});
action(el('copyTranscript'),async()=>{
  const text=[...active.segments].sort((a,b)=>a.start-b.start).map(s=>s.text).join('\n');
  if(navigator.clipboard?.writeText){await navigator.clipboard.writeText(text);message('Transcript copied.');}
  else{const blob=new Blob([text],{type:'text/plain'});const href=URL.createObjectURL(blob);const a=node('a');a.href=href;a.download='transcript.txt';a.click();setTimeout(()=>URL.revokeObjectURL(href),2000);}
});
el('importSrt').onclick=()=>el('srtFile').click();
el('srtFile').onchange=async()=>{
 try{const f=el('srtFile').files[0];if(!f||f.size>1024*1024)throw Error('Choose an SRT file under 1 MiB.');
 const text=(await f.text()).trim().replace(/\r/g,'');const timestamp=t=>{const [h,m,s]=t.replace(',','.').split(':').map(Number);return h*3600+m*60+s;};
 const list=text.split(/\n\s*\n/).map((b,i)=>{const m=b.match(/^(?:\d+\n)?(\d{2}:\d{2}:\d{2}[,.]\d{3})\s*-->\s*(\d{2}:\d{2}:\d{2}[,.]\d{3})[^\n]*\n([\s\S]+)$/);
 if(!m)throw Error('Check the caption timing in SRT block '+(i+1)+'.');
 return {id:'s'+(i+1),start:timestamp(m[1]),end:timestamp(m[2]),text:m[3].trim(),speaker:active.speakers[0].id,translations:{}};});
 if(active.segments.length&&!confirm('Replace existing captions with the imported subtitles?'))return;
 active.segments=list;markDirty();timeline.refresh(list[0]?.id);}catch(err){message(err.message);}finally{el('srtFile').value='';}
};
async function reuseDub(id){
  if(busy || !canLeave())return;
  const record=await api('library/'+encodeURIComponent(id));
  if(record.kind!=='dub')return;
  try{await openProject(record.project);}catch(err){if(err.status===404)throw Error("Reusing this dub requires its source project and media.");throw err;}
  if(active.status==='running')throw Error('Wait for this project to finish before reusing a dub.');
  selectedTarget=record.target;
  if(!active.targets.includes(selectedTarget))active.targets.push(selectedTarget);
  for(const key of ['speakers','segments','tone','timing','original_mix'])if(record[key]!=null)active[key]=record[key];
  window.history.replaceState(null,"",location.pathname+"#"+active.id);await display();markDirty();
}
async function init(){
  await listProjects();
  const id=new URLSearchParams(location.search).get("reuse");
  if(id)await reuseDub(id);
  else if(/^[a-f0-9]{32}$/.test(location.hash.slice(1)))await openProject(location.hash.slice(1));
}
init().catch(e=>message(e.message)).finally(workspaceReady);
