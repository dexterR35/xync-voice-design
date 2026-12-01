import {createRoot} from 'react-dom/client';
import {useEffect,useState} from 'react';
import {Startup} from './startup.jsx';
import {Navigation} from './layout.jsx';
import {Player, usePlayer} from './player.jsx';
import {playback} from '/playback.js';
import styles from './studio.css?inline';

(() => {
  const keys = ['setup','recordings','features','training','exports','library'];
  let controlsReady = false;
  function summary() {
    const value = key => document.querySelector('#ft-input-' + key + ' input')?.value.trim();
    const name = document.querySelector('[data-summary=name]');
    if (!name || (!controlsReady && (!value('name') || !value('rate') || !value('vocoder')))) return;
    controlsReady = true;
    name.textContent = value('name') || 'Choose a model';
    const rate = Number(value('rate'));
    document.querySelector('[data-summary=audio]').textContent =
      [rate ? (rate / 1000) + ' kHz' : '', value('vocoder')].filter(Boolean).join(' · ') || 'Choose an output format';
  }
  function openStage(focus = false) {
    const hash = location.hash.slice(1);
    const selected = keys.includes(hash) ? hash : 'setup';
    const panel = document.getElementById('work-' + selected);
    if (!panel || !document.querySelector('[data-stage=setup]') || !document.getElementById('work-library')) return false;
    if (!document.documentElement.classList.contains('ft-stages')) {
      document.documentElement.classList.add('ft-stages');
      window.dispatchEvent(new Event('training-stages-ready'));
    }
    document.querySelectorAll('.ft-stage').forEach(el => el.classList.toggle('ft-active', el === panel));
    document.querySelectorAll('[data-stage]').forEach(a => {
      if (a.dataset.stage === selected) a.setAttribute('aria-current','step');
      else a.removeAttribute('aria-current');
    });
    if (focus) {
      const title = panel.querySelector('h2');
      title?.focus({preventScroll:true});
      if (panel.getBoundingClientRect().top < 0 || innerWidth <= 620) panel.scrollIntoView({block:'start'});
    }
    if (selected === 'library') document.getElementById('ft-refresh-exports')?.click();
    summary();
    return true;
  }
  const observer = new MutationObserver(() => { if (openStage()) observer.disconnect(); });
  if (!openStage()) observer.observe(document.documentElement, {childList:true,subtree:true});
  window.addEventListener('hashchange', () => openStage(true));
  for (const event of ['click','change','input','focusout']) {
    document.addEventListener(event, () => requestAnimationFrame(summary));
  }
})();


// Keep Gradio's form styles out of the transport and preview dataset files locally.
function TrainingPlayer() {
  const [error,setError] = useState('');
  const player = usePlayer(setError);
  return <>{error && <div className="notice notice-error" role="alert">{error}<button onClick={()=>setError('')}>Dismiss</button></div>}
    <Player player={player} idleDetail="Choose an audio file in Recordings to preview it"/></>;
}

const dock = document.createElement('div');
dock.id = 'training-player';
const shadow = dock.attachShadow({mode:'open'});
const sheet = document.createElement('style');
sheet.textContent = styles;
const mount = document.createElement('div');
shadow.append(sheet,mount);
document.body.append(dock);
createRoot(mount).render(<TrainingPlayer/>);

let objectUrl;
document.addEventListener('change', event => {
  const file = event.target.files?.[0];
  if (!file || !event.target.closest('#work-recordings') ||
      !(file.type.startsWith('audio/') || /\.(wav|mp3|flac|ogg|m4a|aiff?)$/i.test(file.name))) return;
  const previous = objectUrl;
  objectUrl = URL.createObjectURL(file);
  playback.select({url:objectUrl,title:file.name,detail:'Training recording'});
  if (previous) URL.revokeObjectURL(previous);
},true);

function TrainingNavigation({studio}) {
  const [collapsed,setCollapsed]=useState(()=>localStorage.getItem('formant.navCollapsed')==='true');
  const [status,setStatus]=useState(null);
  const [healthSettled,setHealthSettled]=useState(false);
  const [stagesReady,setStagesReady]=useState(()=>document.documentElement.classList.contains("ft-stages"));
  useEffect(()=>{
    const ready=()=>setStagesReady(true);
    window.addEventListener("training-stages-ready",ready);
    if(document.documentElement.classList.contains("ft-stages"))ready();
    return ()=>window.removeEventListener("training-stages-ready",ready);
  },[]);
  useEffect(()=>{
    document.body.classList.toggle('training-collapsed',collapsed);
    localStorage.setItem('formant.navCollapsed',String(collapsed));
  },[collapsed]);
  useEffect(()=>{
    let active=true,timer;
    async function poll(){
      try{
        const res=await fetch('/formant-assets/engine-status',{signal:AbortSignal.timeout(7000)});
        if(!res.ok)throw Error();
        const data=await res.json();
        if(active)setStatus(data);
      }catch{if(active)setStatus(null);}
      if(active){setHealthSettled(true);timer=setTimeout(poll,5500);}
    }
    poll();return ()=>{active=false;clearTimeout(timer);};
  },[]);
  return <div className={collapsed?'training-nav nav-collapsed':'training-nav'}>
    <Startup ready={healthSettled && stagesReady}/>
    <Navigation base={new URL(studio).origin} collapsed={collapsed} toggle={()=>setCollapsed(!collapsed)} status={status} path="training" launchTraining={()=>location.hash='setup'}/>
    </div>;
}
function mountNavigation(){
  const header=document.querySelector('studio-header');
  if(!header?.dataset.studio)return false;
  const root=header.shadowRoot || header.attachShadow({mode:'open'});
  const sheet=document.createElement('style');
  sheet.textContent=styles+' .training-nav,.training-nav>.navigation{height:100%;--top-height:55px}:host{display:block;font-family:"DM Sans","Segoe UI",sans-serif}';
  const element=document.createElement('div');element.style.height='100%';root.append(sheet,element);
  createRoot(element).render(<TrainingNavigation studio={header.dataset.studio}/>);
  document.body.classList.add('training-shell');
  const crumb=document.querySelector('.ft-banner .breadcrumbs a');if(crumb)crumb.href=header.dataset.studio;
  return true;
}
if(!mountNavigation()){
  const observer=new MutationObserver(()=>{if(mountNavigation())observer.disconnect();});
  observer.observe(document.body,{childList:true,subtree:true});
}
