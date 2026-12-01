import {markReady,setRender} from './generation.js';
import { playback } from "./playback.js";
import {workspaceReady, attachClip,offerVoice,castingLibrary,el,node,api,action,message,engineNames,saveText} from './workspace-tools.js';
const base='production/books';
let book,dirty=false,locking=false,epoch=0,timer;
let selected=0,voicesLoading=false;
let pendingChapter=null;
const cache=new Map();
const chapter=()=>({title:'Chapter 1',engine:'turbo',voice:'default',text:'',transcript:'',speed:1});
function fresh(){return {name:'Untitled narration',chapters:[chapter()],pause:.7,status:'idle',revision:0,downloads:{}};}
function mark(){dirty=true;el('progress').textContent='Unsaved edits';}
const url=(suffix='')=>base+'/'+book.id+suffix;
const canLeave=()=>!dirty||confirm('Discard unsaved chapter edits?');
window.addEventListener('beforeunload',e=>{if(dirty){e.preventDefault();e.returnValue='';}});
async function list(){
 const rows=await api(base);
 const picker=el('books');
 picker.replaceChildren(new Option('Choose a project',''),...rows.map(row=>new Option(row.name,row.id)));
 picker.value=book.id || '';
}
el('books').onchange=async()=>{
 const id=el('books').value;
 el('books').value=book.id || '';
 if(id && id!==book.id && canLeave() && !locking){
   try{await open(id);}catch(error){message(error.message);}
 }
};
async function open(id){
 const serial=++epoch;
 clearTimeout(timer);
 const project=await api(base+'/'+id);
 if(serial!==epoch)return;
 book=project;selected=0;
 const savedChapter=sessionStorage.getItem('formant.chapter.'+id);
 pendingChapter=savedChapter?Number(savedChapter):null;dirty=false;location.hash=id;
 await draw();if(savedChapter!==null && project.status!=='running')finishRender(project);await list();poll();
}
function lock(){
 const disabled=locking || book.status==='running';
 for(const id of ['title','pause','castChapter','chapterTitle','chapterScript','add','duplicate','generateChapter','render','save','manuscript','delete'])el(id).disabled=disabled;
 for(const id of ['save','generateChapter','render'])el(id).disabled=disabled || voicesLoading;
 el('earlier').disabled=disabled || selected===0;
 el('later').disabled=disabled || selected===book.chapters.length-1;
 el('removeChapter').disabled=disabled || book.chapters.length===1;
 el('chapterCast').disabled=disabled || voicesLoading;
 el('newBook').disabled=el('books').disabled=locking;
 el('delete').hidden=!book.id;
}
async function voiceList(engine){
 if(!cache.has(engine))cache.set(engine,await api('voices?engine='+engine));
 return cache.get(engine);
}
const current=()=>book.chapters[selected];
const chapterLabel=(ch,index)=>(index+1)+' · '+ch.title;
for(const [id,name] of Object.entries(engineNames))el('chapterEngine').add(new Option(name,id));
function syncReference(voices){
 const ch=current();
 el('referenceField').hidden=!['fish','f5'].includes(ch.engine) || ch.voice==='default' || !!voices.find(v=>v.id===ch.voice)?.transcript;
}
async function editChapter(){
 const serial=++epoch,ch=current();
 const picker=el('castChapter');
 picker.replaceChildren(...book.chapters.map((item,index)=>new Option(chapterLabel(item,index),String(index))));
 picker.value=String(selected);
 el('chapterTitle').value=ch.title;el('chapterScript').value=ch.text;
 el('castingTarget').textContent=chapterLabel(ch,selected);
 el('chapterEngine').value=ch.engine;el('referenceText').value=ch.transcript || '';
 const voice=el('chapterVoice'),browser=el('chapterVoiceBrowser');
 voicesLoading=true;lock();browser.options={voices:[],loading:true};
 browser.refreshVoiceList=null;
 try{
   const voices=await voiceList(ch.engine);
   if(serial!==epoch)return;
   voice.replaceChildren(...voices.map(v=>new Option(v.name,v.id)));
   if(voices.some(v=>v.id===ch.voice))voice.value=ch.voice;
   else if(!ch.voice)ch.voice=voice.value;
   else {
     voice.add(new Option('Unavailable voice',ch.voice));voice.value=ch.voice;
     message('This chapter’s voice is unavailable. Choose a voice before generating it.');
   }
   voice.onchange=()=>{ch.voice=voice.value;ch.transcript='';el('referenceText').value='';syncReference(voices);mark();};
   castingLibrary(voice,voices,browser);syncReference(voices);
 }finally{if(serial===epoch){voicesLoading=false;lock();}}
}
el('castChapter').onchange=()=>{selected=Number(el('castChapter').value);editChapter().catch(e=>message(e.message));};
el('chapterTitle').oninput=()=>{
 current().title=el('chapterTitle').value;
 el('castChapter').selectedOptions[0].textContent=el('castingTarget').textContent=chapterLabel(current(),selected);mark();
};
el('chapterScript').oninput=()=>{current().text=el('chapterScript').value;mark();};
el('referenceText').oninput=()=>{current().transcript=el('referenceText').value;mark();};
el('chapterEngine').onchange=()=>{
 Object.assign(current(),{engine:el('chapterEngine').value,voice:'',transcript:''});mark();
 editChapter().catch(e=>message(e.message));
};
function showRecordings(){
 const host=el('chapterRecordings');
 const clips=new Map([...host.querySelectorAll('formant-clip')].map(clip=>[clip.dataset.slot,clip]));
 const rows=[];
 for(const item of book.recordings || []){
   const key=item.chapter+'|'+item.url;
   const clip=clips.get(key) || node('formant-clip');
   const voice=cache.get(item.engine)?.find(v=>v.id===item.voice);
   const detail=['Chapter '+item.chapter,voice?.name,engineNames[item.engine]].filter(Boolean).join(' · ');
   if(clip.clip?.track.title!==item.title || clip.clip?.track.detail!==detail){
     attachClip(clip,{url:'/api/library/'+item.id+'/audio',libraryId:item.id,transcript:book.chapters[item.chapter-1].text,
       reuse:()=>reuseRecording(item.id),changed:()=>{book.recordings=book.recordings.filter(r=>r.id!==item.id);showRecordings();},title:item.title,detail,duration:item.duration,artwork:voice || {id:item.voice,name:item.voice,detail:'Narration'}});
   }
   clip.dataset.slot=key;rows.push(clip);
 }
 if(!rows.length){
   if(!host.querySelector('p'))host.replaceChildren(node('p','Generated chapters appear here.','note'));
   return;
 }
 const keep=new Set(rows);
 for(const child of [...host.children])if(!keep.has(child))child.remove();
 rows.forEach((clip,index)=>{if(host.children[index]!==clip)host.insertBefore(clip,host.children[index] || null);});
}
async function draw(){
 renderProgress(book.status==="running"?book.phase:null);
 selected=Math.min(selected,book.chapters.length-1);
 el('progress').textContent=dirty?'Unsaved edits':book.error || book.phase || 'Draft';
 el('title').value=book.name;el('pause').value=book.pause;
 showRecordings();
 const files=book.downloads || {};
 el('files').hidden=!files.wav;el('links').replaceChildren();
 if(files.wav){
   attachClip(el('masterClip'),{url:'/api/library/'+book.master_id+'/audio',libraryId:book.master_id,transcript:book.chapters.map(c=>c.text).join('\n'),
     reuse:()=>reuseRecording(book.master_id),changed:()=>{book.downloads={};el('files').hidden=true;},title:book.name,detail:'Audiobook master',filename:'audiobook.wav'});
   for(const [id,label] of [['m4b','Chaptered audiobook · M4B'],['wav','WAV master'],['zip','Chapter tracks · ZIP']]){
     const link=node('a',label,'act');link.href=files[id];link.download='';el('links').append(link);
   }
 }
 await editChapter();showRecordings();
}
function draft(){return {name:book.name,chapters:book.chapters,pause:book.pause,revision:book.revision};}
async function save(){
 if(!book.name.trim()||book.chapters.some(c=>!c.title.trim()||!c.voice))throw Error('Give the project and each chapter a title and choose a voice.');
 book=book.id?await api(url(),'PUT',draft()):await api(base,'POST',draft());
 dirty=false;location.hash=book.id;await list();
}
function renderProgress(detail, cancel=true){
 const single=pendingChapter!==null;
 setRender(single?'master':'chapter',null);
 setRender(single?'chapter':'master',detail?{
   title:single?(book.chapters[pendingChapter-1]?.title || 'Rendering chapter'):book.name,
   detail,cancel:cancel?cancelRender:null
 }:null);
}
function finishRender(project){
 const chapter=project.phase?.match(/^Chapter (\d+) ready$/);
 const item=chapter && project.recordings?.find(row=>row.chapter===Number(chapter[1]));
 if(!project.error && (item || project.phase==='Audiobook ready')){
   const id=item?item.id:project.master_id;
   markReady(item?'chapter':'master',[id]);
   const clip=item?[...el('chapterRecordings').children].find(row=>row.dataset.slot?.startsWith(item.chapter+'|')):el('masterClip');
   if(clip?.clip)playback.select(clip.clip.track);
 }
 renderProgress(null);
 sessionStorage.removeItem('formant.chapter.'+project.id);
 pendingChapter=null;
}
function poll(){
 clearTimeout(timer);
 if(book.status!=='running')return;
 renderProgress(book.phase);
 const id=book.id;
 timer=setTimeout(async()=>{
   try{
     const updated=await api(base+'/'+id);
     if(book.id!==id)return;
     book=updated;el('progress').textContent=book.error||book.phase;
     if(book.status!=='running'){
       await draw();if(book.id!==id)return;
       finishRender(book);await list();return;
     }
     showRecordings();
   }catch(error){if(book.id!==id)return;message(error.message);}
   poll();
 },1200);
}
action(el('newBook'),async()=>{if(!canLeave()||locking)return;clearTimeout(timer);selected=0;pendingChapter=null;book=fresh();dirty=false;history.replaceState(null,'',location.pathname);await draw();await list();});
el('title').oninput=()=>{book.name=el('title').value;mark();};el('pause').oninput=()=>{book.pause=el('pause').valueAsNumber;mark();};
async function insertChapter(copy){
 if(book.chapters.length>=100)throw Error('A project supports 100 chapters.');
 const ch=copy?{...current(),title:(current().title+' (copy)').slice(0,100)}:{...chapter(),title:'Chapter '+(book.chapters.length+1)};
 book.chapters.splice(++selected,0,ch);mark();await editChapter();
}
action(el('add'),()=>insertChapter(false));action(el('duplicate'),()=>insertChapter(true));
for(const [id,delta] of [['earlier',-1],['later',1]]){
 action(el(id),async()=>{
   const chapters=book.chapters,next=selected+delta;
   [chapters[selected],chapters[next]]=[chapters[next],chapters[selected]];selected=next;mark();await editChapter();
 });
}
action(el('removeChapter'),async()=>{
 if(!confirm('Remove this chapter from the draft?'))return;
 book.chapters.splice(selected,1);selected=Math.min(selected,book.chapters.length-1);mark();await editChapter();
});
action(el('save'),async()=>{locking=true;lock();try{await save();await draw();message('Draft saved.');}finally{locking=false;lock();}});
async function generate(single){
 if(single ? !current().text.trim() : book.chapters.some(ch=>!ch.text.trim()))
   throw Error(single?'Enter a script for this chapter.':'Enter a script for each chapter.');
 locking=true;lock();
 try{
   pendingChapter=single?selected+1:null;
   renderProgress('Submitting recording…',false);
   if(dirty || !book.id)await save();
   sessionStorage.setItem('formant.chapter.'+book.id,pendingChapter??'');
   const path=single?'/render/chapter/'+pendingChapter:'/render';
   book=await api(url(path)+'?revision='+book.revision,'POST',{});
   await draw();
   if(book.status==='running')poll();else finishRender(book);
 }catch(error){
   if(book.status==='running')poll();
   else{renderProgress(null);pendingChapter=null;if(book.id)sessionStorage.removeItem('formant.chapter.'+book.id);}
   throw error;
 }finally{locking=false;lock();}
}
action(el('generateChapter'),()=>generate(true));
action(el('render'),()=>generate(false));
async function cancelRender(){
 try{await api(url('/cancel'),'POST',{});message('Cancelling render…');}
 catch(error){message(error.message);}
}
action(el('delete'),async()=>{if(!confirm('Delete this narration and its chapter exports?'))return;
 if(playback.getSnapshot().track?.url.startsWith('/api/'+url()+'/')) playback.select(null);await api(url(),'DELETE');dirty=false;location.replace('/production.html');});
action(el('export'),()=>saveText((book.name||'Narration')+'.json',JSON.stringify(draft(),null,2),'application/json'));
function splitText(value){
 const result=[];let name='Chapter 1',buf='';
 function flush(){let text=buf.trim();let n=0;while(text){
   let cut=Math.min(5000,text.length);if(cut<text.length){const space=text.lastIndexOf(' ',cut);if(space>0)cut=space;}
   result.push({...chapter(),title:(name+(n?' · '+(n+1):'')).slice(0,100),text:text.slice(0,cut).trim()});text=text.slice(cut).trim();n++;
 }buf='';}
 for(const line of value.split(/\r?\n/)){const heading=line.match(/^#{1,3}\s+(.+)$/);if(heading){flush();name=heading[1];}else buf+=line+'\n';}flush();return result;
}
el('manuscript').onchange=async()=>{
 try{const f=el('manuscript').files[0];if(!f||!canLeave())return;if(f.size>1800000)throw Error('Choose a manuscript under 1.8 MB.');
 const raw=await f.text();let p=fresh();p.name=f.name.replace(/\.[^.]+$/,'').slice(0,120);
 if(f.name.toLowerCase().endsWith('.json')){const data=JSON.parse(raw);
 if(typeof data.name!=='string'||!Array.isArray(data.chapters)||data.chapters.some(c=>!c||typeof c.text!=='string'||c.text.length>5000||typeof c.title!=='string'||!Object.hasOwn(engineNames,c.engine)||typeof c.voice!=='string'))throw Error('Choose a Xync Voice Design narration project JSON.');
 p.name=data.name.slice(0,120);p.pause=Math.max(0,Math.min(10,Number(data.pause)||0));p.chapters=data.chapters.map(c=>({...chapter(),...c}));}
 else p.chapters=splitText(raw);
 if(p.chapters.length<1||p.chapters.length>100)throw Error('Import between 1 and 100 chapters.');
 clearTimeout(timer);selected=0;pendingChapter=null;book=p;mark();history.replaceState(null,'',location.pathname);await draw();await list();
 }catch(e){message(e.message);}finally{el('manuscript').value='';}
};
action(el('dictate'),()=>{
 const windowRef=window.open('/dictation.html','formant-dictation','popup,width=460,height=650');
 if(windowRef)windowRef.focus();else throw Error('Allow a popup for the dictation window.');
});
offerVoice(el('applyChapter'),async id=>{
 if(locking || book.status==='running')throw Error('Wait for the render to finish.');
 const chapter=book.chapters[Number(el('castChapter').value)];
 const voices=await voiceList(chapter.engine);
 if(!voices.some(v=>v.id===id))chapter.engine='chatterbox';
 chapter.voice=id;chapter.transcript='';mark();await draw();
});
async function reuseRecording(id){
 const record=await api('library/'+encodeURIComponent(id));
 if(!canLeave()||locking)return;
 if(record.kind==='chapter'){
   book=fresh();book.name=record.name;book.chapters=[{...chapter(),title:record.title,text:record.text,engine:record.engine,
     voice:record.voice,transcript:record.transcript||'',speed:record.speed||1,speech_language:record.speech_language||'auto'}];
 }else if(record.kind==='master'){
   book={...fresh(),name:record.name,chapters:record.chapters,pause:record.pause};
 }else return;
 clearTimeout(timer);selected=0;pendingChapter=null;history.replaceState(null,"",location.pathname);mark();await draw();el('chapterScript').focus();
}
book=fresh();
(async()=>{const id=new URLSearchParams(location.search).get('reuse');if(id){await list();await reuseRecording(id);}else if(/^[a-f0-9]{32}$/.test(location.hash.slice(1)))await open(location.hash.slice(1));else{await draw();await list();}})().catch(e=>message(e.message)).finally(workspaceReady);
