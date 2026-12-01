import {playback} from './playback.js';
import {el,api,action,recordButton,message,languageOptions} from './workspace-tools.js';
let current, timer;
for(const [code,name] of languageOptions())el('language').add(new Option(name,code));
function update(p){
  if(p.preview_url && playback.getSnapshot().track?.url!==p.preview_url) playback.select({url:p.preview_url,title:p.name,detail:'Dictation',duration:p.duration});
  current=p;const running=p.status==='running';
  el('record').disabled=running;el('cancel').hidden=!running;
  el('edit').href='/dubbing.html#'+p.id;el('edit').hidden=false;
  message(p.error||p.phase);
  if(running){timer=setTimeout(check,1000);return;}
  if(p.segments?.length)el('text').value=p.segments.map(s=>s.text).join('\n');
  sessionStorage.removeItem('formant-dictation-pending');
}
async function check(){try{update(await api('dubbing/projects/'+current.id));}
  catch(e){message(e.message);if(e.status!==404)timer=setTimeout(check,2500);else{el('record').disabled=false;sessionStorage.removeItem('formant-dictation-pending');}}}
action(el('record'),()=>recordButton(el('record'),async file=>{
  const form=new FormData();form.append('file',file);form.append('name','Dictation '+new Date().toLocaleString());
  form.append('speakers','1');form.append('source_language',el('language').value);
  el('record').disabled=true;message('Importing recording…');
  try{const p=await api('dubbing/projects','POST',form);
    el('edit').href='/dubbing.html#'+p.id;el('edit').hidden=false;
    sessionStorage.setItem('formant-dictation-pending',p.id);
    update(await api('dubbing/projects/'+p.id+'/transcribe','POST',{}));}
  catch(e){el('record').disabled=false;message(e.message);}
}));
action(el('cancel'),async()=>{await api('dubbing/projects/'+current.id+'/cancel','POST',{});message('Cancelling transcription…');});
action(el('copy'),async()=>{if(!el('text').value.trim())throw Error('Record or enter a transcript first.');
  await navigator.clipboard.writeText(el('text').value);message('Transcript copied.');});
const prior=sessionStorage.getItem('formant-dictation-pending');if(prior){current={id:prior};check();}

