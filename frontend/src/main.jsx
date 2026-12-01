import {jobState, markReady} from '/generation.js';
import {Startup} from './startup.jsx';
import {RenderSlot} from './generation.jsx';
import {RecordingLibrary} from './library.jsx';
import { VoiceBrowser } from './voices.jsx';
import { useEffect, useEffectEvent, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { Layers3, Users } from 'lucide-react';
import { VoiceInspector, SpeechSettings, ModelRail, Navigation } from './layout.jsx';
import { Player, usePlayer } from './player.jsx';
import { Editor, TakeDetails, WorkspaceNotice } from './workspace.jsx';
import { DEFAULT_SCRIPT, MODELS, SCRIPT_LIMIT, api, audioTrack, getConfig, nativeKokoro, needsTranscript, openTraining, post, storedJSON, upload } from './studio.js';
import './app.css';

const cachedEngine = localStorage.getItem('formant.engine');
const initialEngine = Object.hasOwn(MODELS, cachedEngine) ? cachedEngine : 'chatterbox';
const initialJob = sessionStorage.getItem('formant.job');
const voiceKey = (engine, id) => 'formant.voice.' + engine + '.' + id;
const getView = () => new URLSearchParams(location.search).get('view') === 'trash' ? 'trash' : 'studio';

function App() {
  const [startupSettled, setStartupSettled] = useState(false);
  const [feedSettled, setFeedSettled] = useState(false);
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem('formant.navCollapsed') === 'true');
  const [tab, setTab] = useState(getView);
  const [view, setView] = useState('');
  const [draft, setDraft] = useState(() => (localStorage.getItem('formant.script') ?? DEFAULT_SCRIPT).slice(0, SCRIPT_LIMIT));
  const [lastSeed,setLastSeed] = useState(()=>storedJSON("formant.lastSeed",{}));
  const [status, setStatus] = useState(null);
  const [online, setOnline] = useState(false);
  const [connectionFailed, setConnectionFailed] = useState(false);
  const [training, setTraining] = useState(false);
  const [engine, setEngine] = useState(initialEngine);
  const [language, setLanguage] = useState(MODELS[initialEngine].language[0]);
  const [voices, setVoices] = useState([]);
  const [voice, setVoice] = useState(null);
  const [voiceLoading, setVoiceLoading] = useState(true);
  const [voiceError, setVoiceError] = useState('');
  const [config, setConfig] = useState(() => getConfig(initialEngine, null, false));
  const [sources, setSources] = useState([]);
  const [source, setSource] = useState(null);
  const [pending, setPending] = useState(false);
  const [job, setJob] = useState(initialJob ? { id: initialJob, status: 'running' } : null);
  const [cancelling, setCancelling] = useState(false);
  const [detail, setDetail] = useState(null);
  const [notice, setNotice] = useState(null);
  const editorRef = useRef(null);
  const importRef = useRef(null);
  const centerRef = useRef(null);
  const jobId = useRef(initialJob);
  const submitting = useRef(false);
  const loadingEngine = useRef(false);
  const operation = useRef(false);
  const deviceStatus = useRef(null);
  const initialData = useRef(false);
  const choice = useRef(null);
  const player = usePlayer(message => inform(message, true));
  const model = MODELS[engine];
  const busy = !!job;
  const disabled = busy || pending || voiceLoading;
  const canGenerate = online && !disabled && !!voice && (engine === 'applio' ? !!source : !!draft.trim());

  function inform(text, error = false) {
    setNotice({ text, error });
  }

  function writeDraft(text) {
    setDraft(text);
    localStorage.setItem('formant.script', text);
  }

  function navigate(next) {
    if (next !== tab) history.pushState(null, '', next === 'studio' ? '/' : '/?view='+next);
    setTab(next);
    setView('');
    centerRef.current?.scrollTo(0, 0);
  }

  function pickVoice(next, activeEngine = engine, settings) {
    choice.current = next;
    setVoice(next);
    if (next) localStorage.setItem('formant.selectedVoice.' + activeEngine, next.id);
    const saved = settings ?? (next ? storedJSON(voiceKey(activeEngine, next.id), {}) : {});
    setConfig(getConfig(activeEngine, next, !!deviceStatus.current?.cuda, {...saved,device:saved.requested_device || saved.device}));
  }

  function updateConfig(name, value) {
    const next = { ...config, [name]: value };
    setConfig(next);
    if (voice) localStorage.setItem(voiceKey(engine, voice.id), JSON.stringify(next));
  }

  function reset() {
    const next = getConfig(engine, voice, !!status?.cuda);
    setConfig(next);
    if (voice) localStorage.setItem(voiceKey(engine, voice.id), JSON.stringify(next));
  }

  function storeLanguage(activeEngine, code) {
    setLanguage(code);
    localStorage.setItem('formant.language.' + activeEngine, code);
  }

  async function loadEngine(id, requestedVoice, settings, strict = false, keepView = false) {
    if (loadingEngine.current) return false;
    loadingEngine.current = true;
    setVoiceLoading(true);
    setVoiceError('');
    try {
      const [list, recordings] = await Promise.all([api('voices?engine=' + id), id === 'applio' ? api('performance') : []]);
      const preferred = requestedVoice ?? localStorage.getItem('formant.selectedVoice.' + id);
      const match = list.find(item => item.id === preferred);
      if (strict && !match) throw Error('This take or manifest uses a voice that is missing from the studio.');
      const fallback = id === 'kokoro' ? list.find(item => item.id === 'af_heart') : null;
      setEngine(id);
      setVoices(list);
      pickVoice(match || fallback || list[0] || null, id, settings);
      localStorage.setItem('formant.engine', id);
      const available = MODELS[id].language;
      const language = settings?.speech_language ?? localStorage.getItem('formant.language.' + id);
      setLanguage(available.includes(language) ? language : available[0]);
      if (id === 'applio') {
        setSources(recordings);
        setSource(previous => recordings.find(item => item.id === (settings ? settings.source : previous?.id)) || null);
      }

      if (!keepView) setView('');
      return true;
    } finally {
      setVoiceLoading(false);
      loadingEngine.current = false;
    }
  }

  async function acceptJob(next) {
    if (next.id !== jobId.current) return;
    if (['queued', 'running'].includes(next.status)) {
      setJob(next);
      return;
    }
    jobId.current = null;
    sessionStorage.removeItem('formant.job');
    setJob(null);
    if (next.status === 'completed' && next.take) {
      player.select(audioTrack(next.take, voices));
      markReady('studio',[next.take.id]);
      if(next.take.fallback)inform(next.take.fallback);
      if(!['kokoro','applio'].includes(next.take.engine) && next.take.seed != null){
        const seeds={...lastSeed,[next.take.engine]:next.take.seed};
        setLastSeed(seeds);localStorage.setItem('formant.lastSeed',JSON.stringify(seeds));
      }
      window.dispatchEvent(new CustomEvent('recordings-changed',{detail:{record:{...next.take,kind:'studio'}}}));
    } else {
      inform(next.status === 'cancelled' ? 'Render cancelled.' : next.error || 'The render failed. You can retry.', next.status !== 'cancelled');
    }
  }

  const poll = useEffectEvent(async () => {
    try {
      const current = await api('status', { signal: AbortSignal.timeout(8000) });
      setStatus(current);
      deviceStatus.current = current;
      setOnline(true);
      setConnectionFailed(false);
    } catch {
      setOnline(false);
      setStatus(null);
      setConnectionFailed(true);

      return;
    }
    if (!initialData.current) {
      initialData.current = true;
      const reuseId=new URLSearchParams(location.search).get('reuse');
      const initialVoices = (reuseId ? api('library/'+encodeURIComponent(reuseId)).then(restore) : loadEngine(initialEngine))
        .catch(error=>{setVoiceError(error.message);inform(error.message,true);});
      const initialTrack = api('library?kind=studio&limit=1').then(page=>{
        const latest=page.items[0];
        if(latest && !jobId.current && !submitting.current) selectInitialTrack(latest);
        if(latest?.seed!=null && lastSeed[latest.engine]==null) setLastSeed(prev=>({...prev,[latest.engine]:latest.seed}));
      }).catch(()=>{});
      Promise.allSettled([initialVoices, initialTrack]).then(() => setStartupSettled(true));

    }
    const id = jobId.current;
    if (!id) return;
    try {
      await acceptJob(await api('jobs/' + encodeURIComponent(id), { signal: AbortSignal.timeout(8000) }));
    } catch (error) {
      if ([403, 404].includes(error.status)) {
        await acceptJob({ id, status: 'failed', error: 'This job is no longer available. Check your recordings in Voice studio.' });
      } else {
        setOnline(false);
      }
    }
  });

  const selectInitialTrack = useEffectEvent(take => {
    if (!player.track) player.select(audioTrack(take, voices));
  });

  useEffect(() => {
    let timer;
    let active = true;
    async function cycle() {
      await poll();
      if (active) timer = setTimeout(cycle, jobId.current ? 1000 : 3200);
    }
    cycle();
    const updateView = () => { setTab(getView()); setView(''); };
    window.addEventListener('popstate', updateView);
    return () => {
      active = false;
      clearTimeout(timer);
      window.removeEventListener('popstate', updateView);
    };
  }, []);

  async function chooseEngine(id) {
    if (busy || operation.current) return;
    if (id === engine && !voiceError && !voiceLoading) { setView(''); return; }
    try { await loadEngine(id, undefined, undefined, false, true); }
    catch (error) { inform(error.message, true); }
  }

  async function refreshVoices() {
    try { await loadEngine(engine, voice?.id, null, false, true); }
    catch (error) { setVoiceError(error.message); }
  }

  async function run(action) {
    if (operation.current || submitting.current || jobId.current || loadingEngine.current) return;
    operation.current = true;
    setPending(true);
    setNotice(null);
    try { await action(); }
    catch (error) { inform(error.message, true); }
    finally { operation.current = false; setPending(false); }
  }

  function manifest() {
    const device = nativeKokoro(engine, voice) || !status?.cuda ? 'cpu' : config.device;
    return {
      ...config, seed: config.seed === '' ? -1 : Number(config.seed), version: 1, engine, device,
      voice: voice?.id || '', speech_language: language,
      text: engine === 'applio' ? (source?.name || '').slice(0, SCRIPT_LIMIT) : draft,
      source: source?.id || '',
    };
  }

  async function generate() {
    if (!canGenerate || submitting.current || operation.current || jobId.current) return;
    if (needsTranscript(engine, voice) && !config.transcript.trim()) {
      if (matchMedia('(max-width: 1100px)').matches) setView('settings');
      return inform('Enter the exact spoken words in the reference transcript.', true);
    }
    const data = manifest();
    if (!Number.isInteger(data.seed) || data.seed < -1 || data.seed > 2147483647) return inform('Use a whole seed from −1 to 2147483647.', true);
    submitting.current = true;
    player.pause();
    setNotice(null);
    setJob({ status: 'submitting' });
    try {
      const next = await post('jobs', { ...data, text: data.text.trim() });
      jobId.current = next.id;
      sessionStorage.setItem('formant.job', next.id);
      await acceptJob(next);
    } catch (error) {
      setJob(null);
      inform(error.message, true);
    } finally {
      submitting.current = false;
    }
  }

  async function cancelJob() {
    if (!jobId.current || cancelling) return;
    setCancelling(true);
    try { await acceptJob(await api('jobs/' + encodeURIComponent(jobId.current), { method: 'DELETE' })); }
    catch (error) { inform(error.message, true); }
    finally { setCancelling(false); }
  }

  const shortcut = useEffectEvent(event => {
    if (event.key === 'Escape' && view && !detail) {
      setView('');
      return;
    }
    if ((event.ctrlKey || event.metaKey) && event.key === 'Enter' && tab === 'studio' && !detail && !event.repeat) {
      event.preventDefault();
      void generate();
    }
  });
  useEffect(() => {
    const listener = event => shortcut(event);
    window.addEventListener('keydown', listener);
    return () => window.removeEventListener('keydown', listener);
  }, []);

  async function launchTraining() {
    if (training) return;
    setTraining(true);
    try { await openTraining(); }
    catch (error) { inform(error.message, true); }
    finally { setTraining(false); }
  }

  function preview(item, description = 'Voice preview') {
    if (item.url) player.select({ id: description + item.id, url: item.url, title: item.name, detail: description, artwork:item }, true);
  }

  function addVoice(file) {
    if (!file) return;
    void run(async () => {
      if (file.size > 12000000) throw Error('Choose a voice reference under 12 MB.');
      if (engine === 'turbo') {
        const context = new OfflineAudioContext(1, 1, 24000);
        const decoded = await context.decodeAudioData(await file.arrayBuffer()).catch(() => null);
        if (decoded && decoded.duration <= 5) throw Error('Turbo needs a voice reference longer than five seconds.');
      }
      const result = await upload('voices', file);
      await loadEngine(engine, result.id);
      inform(choice.current?.id === result.id ? 'Reference voice added.' : 'Reference saved. This model could not use the recording.');
    });
  }

  function removeVoice(item) {
    if (!confirm('Permanently remove the reference “' + item.name + '”?')) return;
    void run(async () => {
      if (player.track?.url === item.url) player.select(null);
      await api('voices/' + encodeURIComponent(item.id), { method: 'DELETE' });
      for (const key of Object.keys(MODELS)) {
        localStorage.removeItem(voiceKey(key, item.id));
        if (localStorage.getItem('formant.selectedVoice.' + key) === item.id) localStorage.removeItem('formant.selectedVoice.' + key);
      }
      await loadEngine(engine);
      inform('Reference removed.');
    });
  }

  function saveSource(recording) {
    setSources(previous => [recording, ...previous.filter(item => item.id !== recording.id)]);
    setSource(recording);
  }

  function addSource(file) {
    if (!file) return;
    void run(async () => {
      if (file.size > 40000000) throw Error('Choose a recording under 40 MB.');
      saveSource(await upload('performance', file));
      inform('Recording ready.');
    });
  }

  function removeSource(item) {
    if (!confirm('Permanently remove “' + item.name + '” from your recordings?')) return;
    void run(async () => {
      if (player.track?.url === item.url) player.select(null);
      try { await api('performance/' + encodeURIComponent(item.id), { method: 'DELETE' }); }
      catch (error) { if (error.status !== 404) throw error; }
      setSources(previous => previous.filter(recording => recording.id !== item.id));
      setSource(null);
      inform('Recording removed.');
    });
  }

  async function restore(data) {
    const target = data?.engine;
    if (!Object.hasOwn(MODELS, target) || typeof data.text !== 'string' || data.text.length > SCRIPT_LIMIT || typeof data.voice !== 'string') {
      throw Error('Choose a Xync Voice Design manifest with a supported model, script, and voice.');
    }
    if (!await loadEngine(target, data.voice, data, true)) return;
    if (target !== 'applio') writeDraft(data.text);
    setDetail(null);
    navigate('studio');
    if(location.search.includes('reuse='))history.replaceState(null,'','/');
    inform('Script and settings restored.');
  }

  function loadManifest(file) {
    if (!file) return;
    void run(async () => {
      if (file.size > 100000) throw Error('Choose a smaller voice manifest.');
      await restore(JSON.parse(await file.text()));
    });
  }

  function exportSettings() {
    const url = URL.createObjectURL(new Blob([JSON.stringify(manifest(), null, 2)], { type: 'application/json' }));
    const link = document.createElement('a');
    link.href = url;
    link.download = 'formant-' + engine + '-voice.json';
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1500);
  }

  function convertTake(take) {
    void run(async () => {
      if (!await loadEngine('applio')) return;
      const response = await fetch(audioTrack(take).url);
      if (!response.ok) throw Error('The original take is unavailable.');
      saveSource(await upload('performance', await response.blob(), 'Take ' + take.id.slice(0, 8) + '.wav'));
      setDetail(null);
      navigate('studio');
      inform('Source ready. Choose a trained voice to convert it.');
    });
  }

  const pageTitle = tab === 'trash' ? 'Trash' : 'Voice studio';
  const connection = online ? status?.started || status?.external ? 'Engine busy' : 'Engine online' : connectionFailed ? 'Reconnecting…' : 'Connecting…';
  const openVoices = () => {
    if (matchMedia('(max-width: 1100px)').matches) setView('settings');
    requestAnimationFrame(() => document.querySelector('.inspector .vb-search input')?.focus());
  };
  const referenceUpload = useRef(null);
  const closeView = () => setView('');
  return (
    <div className={'app-shell' + (collapsed ? ' nav-collapsed' : '') + (tab !== 'studio' ? ' history-view' : '') + (view ? ' drawer-open' : '')}>
      <Startup ready={connectionFailed || (startupSettled && feedSettled)}/>
      <Navigation collapsed={collapsed} toggle={() => { localStorage.setItem('formant.navCollapsed', String(!collapsed)); setCollapsed(!collapsed); }} tab={tab} openStudio={() => navigate('studio')} openTrash={()=>navigate('trash')} status={status} launchTraining={launchTraining} training={training} />
      <header className="topbar">
        <div className="topbar-actions">
          {tab === 'studio' && <><button className="button secondary responsive-button" aria-expanded={view === 'models'} onClick={() => setView(view === 'models' ? '' : 'models')}><Layers3 size={15} /> Create</button><button className="button secondary responsive-button" aria-expanded={view === 'settings'} onClick={() => setView(view === 'settings' ? '' : 'settings')}><Users size={15} /> Voices</button></>}
          <span className="connection" role="status" title={connection}><span className={'status-dot' + (online ? ' online' : '')} /><span className="connection-text">{connection}</span><span className="connection-mobile">{online ? 'Online' : 'Offline'}</span></span>
        </div>
      </header>
      <ModelRail engine={engine} selectEngine={chooseEngine} disabled={disabled} {...{ status, online, view }} onClose={closeView}>
        {tab === 'studio' && <Editor key={engine} {...{ engine, model, voice, draft, editorRef, disabled, canGenerate, busy, openVoices }} setDraft={writeDraft} onGenerate={generate} idleLabel={engine === 'applio' ? 'Convert recording' : 'Generate speech'} sourceProps={{ source, sources, choose: setSource, onUpload: addSource, onRemove: removeSource, onPreview: item => preview(item, 'Source recording'), pending, player }} />}
        {tab === 'studio' && <SpeechSettings lastSeed={lastSeed[engine]} {...{engine,model,voice,config,language,status,disabled,reset,importRef,exportSettings}} change={updateConfig} setLanguage={code=>storeLanguage(engine,code)} />}
      </ModelRail>
      <main className="work-area" ref={centerRef}>
        <div className="work-heading"><div><h1>{pageTitle}</h1><p>{tab === 'trash' ? 'Restore removed recordings to their workspace.' : 'Write a script, choose a voice, and generate audio locally.'}</p></div></div>
        <WorkspaceNotice notice={detail ? null : notice} onClose={() => setNotice(null)} />

        <RecordingLibrary onFirstPage={setFeedSettled} generation={tab==='trash' ? null : jobState(job,engine==='applio'?'Converting recording':'Rendering speech',cancelJob,online,cancelling)} key={tab} trash={tab==='trash'} reuse={item=>run(()=>restore({...item,engine:item.engine || 'chatterbox'}))} details={tab==='trash'?undefined:setDetail}/>

      </main>
      {view && <button className="drawer-scrim" aria-label="Close panel" onClick={closeView} />}
      <VoiceInspector {...{engine,voice,config,disabled,view}} change={updateConfig} remove={removeVoice} closeView={closeView}>
        <VoiceBrowser key={engine} voices={voices} selected={voice?.id} onSelect={pickVoice} onPreview={preview} playingUrl={player.playing ? player.track?.url : ''} disabled={disabled} loading={voiceLoading} error={voiceError}/>
        <div className="inline-actions vb-management">{engine!=='applio' && <button className="button secondary" disabled={disabled} onClick={()=>referenceUpload.current.click()}>Add reference</button>}<button className="quiet" disabled={disabled} onClick={refreshVoices}>Refresh voices</button></div>
        <input hidden type="file" ref={referenceUpload} accept=".wav,.flac" onChange={e=>{addVoice(e.target.files[0]);e.target.value='';}}/>
      </VoiceInspector>
      <Player player={player} />
      <input ref={importRef} type="file" accept=".json" hidden onChange={event => { loadManifest(event.target.files[0]); event.target.value = ''; }} />
      {detail && <TakeDetails take={detail} busy={disabled} notice={notice} dismissNotice={() => setNotice(null)} onClose={() => setDetail(null)} restore={() => run(() => restore({ ...detail, engine: detail.engine || 'chatterbox' }))} convert={() => convertTake(detail)} />}
    </div>
  );
}

function ToolNavigation() {
  useEffect(() => {
    const panel = document.querySelector('.voice-casting-panel');
    const dock = document.querySelector('#tool-navigation > .transport');
    if (!panel || !dock) return;
    function fitPanel() {
      const top = Math.max(0, panel.getBoundingClientRect().top);
      const space = dock.getBoundingClientRect().top - top - 8;
      panel.style.setProperty('--casting-space', Math.round(space) + 'px');
    }
    const observer = new ResizeObserver(fitPanel);
    for (const element of [dock, document.querySelector('studio-banner'), document.querySelector('.studio-body > .message')]) {
      if (element) observer.observe(element);
    }
    fitPanel();
    window.addEventListener('scroll', fitPanel, {passive:true});
    window.addEventListener('resize', fitPanel);
    return () => {
      observer.disconnect();
      window.removeEventListener('scroll', fitPanel);
      window.removeEventListener('resize', fitPanel);
    };
  }, []);
  const [healthSettled, setHealthSettled] = useState(false);
  const [pageSettled, setPageSettled] = useState(() => !document.body.hasAttribute('data-initializing'));
  useEffect(() => {
    if (!document.body.hasAttribute('data-initializing')) { setPageSettled(true); return; }
    const observer = new MutationObserver(() => {
      if (!document.body.hasAttribute('data-initializing')) { setPageSettled(true); observer.disconnect(); }
    });
    observer.observe(document.body, {attributes:true, attributeFilter:['data-initializing']});
    return () => observer.disconnect();
  }, []);
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem('formant.navCollapsed') === 'true');
  const [status, setStatus] = useState(null);
  const [training, setTraining] = useState(false);
  const [error, setError] = useState('');
  const player = usePlayer(setError);
  useEffect(() => {
    let timer;
    let active = true;
    async function refresh() {
      try {
        const state = await api('status', { signal: AbortSignal.timeout(8000) });
        if (active) {
          setStatus(state);
          window.dispatchEvent(new CustomEvent('studio-health', { detail: state }));
        }
      } catch {
        if (active) setStatus(null);
      }
      if (active) { setHealthSettled(true); timer = setTimeout(refresh, 5000); }
    }
    refresh();
    return () => { active = false; clearTimeout(timer); };
  }, []);
  useEffect(() => {
    document.body.classList.toggle('tools-nav-collapsed', collapsed);
  }, [collapsed]);
  return <>
    <Startup ready={healthSettled && pageSettled}/>
    <div className={'tools-navigation' + (collapsed ? ' nav-collapsed' : '')}><Navigation path={location.pathname} {...{ collapsed, status, training }} toggle={() => { localStorage.setItem('formant.navCollapsed', String(!collapsed)); setCollapsed(!collapsed); }} launchTraining={async () => {
      setTraining(true);
      setError('');
      try { await openTraining(); }
      catch (failure) { setError(failure.message); }
      finally { setTraining(false); }
    }} /></div>
    <Player player={player} />
    {error && <div className="tool-feedback"><WorkspaceNotice notice={{ text: error, error: true }} onClose={() => setError('')} /></div>}
  </>;
}

const root = document.getElementById('root');
const toolNavigation = document.getElementById('tool-navigation');
if (root) createRoot(root).render(<App />);
if (toolNavigation) createRoot(toolNavigation).render(<ToolNavigation />);

function PopupPlayer() {
  const player = usePlayer(message => { document.getElementById('message').textContent = message; });
  return <Player player={player}/>;
}
const popupPlayer = document.getElementById('popup-player');
if (popupPlayer) createRoot(popupPlayer).render(<PopupPlayer/>);

const auditions=document.getElementById('recent');
if(auditions)createRoot(auditions).render(<RecordingLibrary kind="design" edit={take=>window.dispatchEvent(new CustomEvent('edit-audition',{detail:take}))} reuse={take=>window.dispatchEvent(new CustomEvent('reuse-audition',{detail:take}))}/>);

for(const host of document.querySelectorAll('[data-render-slot]'))createRoot(host).render(<RenderSlot channel={host.dataset.renderSlot}/>);
