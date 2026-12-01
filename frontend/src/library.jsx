import {renderState,subscribeRenders} from '/generation.js';
import {GenerationRow} from './generation.jsx';
import {useCallback, useEffect, useRef, useState, useSyncExternalStore} from 'react';
import {ChevronDown, Download, FileText, LoaderCircle, Pencil, RotateCcw, Search, Sparkles, Trash2} from 'lucide-react';
import {enhanceTake} from './enhance.js';
import {api, audioTrack, MODELS} from './studio.js';
import {RecordingRow} from './player.jsx';
import {playback} from '/playback.js';

const labels = {studio:'Studio take', design:'Audition', chapter:'Chapter', master:'Audiobook', dub:'Dubbed audio'};
const pages = {studio:'/',design:'/design.html',chapter:'/production.html',master:'/production.html',dub:'/dubbing.html'};
const OWN_PAGES = ['design'];

export function RecordActions({track, onReuse, onEdit, onEnhance, enhanceBusy=false, onChange, trashed=false, fullTranscript}) {
  const [open,setOpen] = useState(false);
  const [busy,setBusy] = useState(false);
  const [transcript,setTranscript]=useState(null);
  const [error,setError] = useState('');
  const dialog = useRef(null);
  const button = (title,Icon,handler) => <button type="button" className="icon-button" title={title} aria-label={title} disabled={busy} onClick={()=>perform(handler)}><Icon size={15}/></button>;
  async function change(operation) {
    setBusy(true); setError('');
    try {
      if(operation==='purge' && playback.getSnapshot().track?.url===track.url) playback.select(null);
      await api('library/'+track.id+'/'+operation,{method:'POST',body:'{}',headers:{'Content-Type':'application/json'}});
      if(operation!=='restore' && playback.getSnapshot().track?.url===track.url) playback.select(null);
      dialog.current?.close();
      onChange?.();
      window.dispatchEvent(new CustomEvent('recordings-changed',{detail:{id:track.id,operation}}));
    } catch(err) {setError(err.message);}
    finally {setBusy(false);}
  }
  async function disclosure(){
    if(open){setOpen(false);return;}
    try {
      if(fullTranscript && transcript===null)setTranscript((await fullTranscript()).text);
      setOpen(true);setError('');
    }catch(err){setError(err.message);}
  }
  async function perform(handler){
    try{await handler();}catch(err){setError(err.message);}
  }
  return <div className="record-actions"><div className="record-buttons">
    {trashed ? button('Restore recording',RotateCcw,()=>change('restore')) : <>
      {onReuse && button('Reuse prompt and settings',RotateCcw,onReuse)}
      {onEdit && button('Open editor',Pencil,onEdit)}
      {onEnhance && <button type="button" className="icon-button enhance-button" title="Enhance to studio quality (creates a new take)" aria-label="Enhance to studio quality" disabled={busy || enhanceBusy} onClick={()=>perform(onEnhance)}><Sparkles size={15}/></button>}
    </>}
    <a className="icon-button" href={track.url} download={track.filename || 'recording.wav'} title="Download WAV" aria-label="Download WAV"><Download size={15}/></a>
    {track.transcript && <button className="icon-button" type="button" title="Transcript" aria-label="Transcript" aria-expanded={open} onClick={disclosure}><FileText size={15}/></button>}
    {button(trashed?'Delete permanently':'Move to Trash',Trash2,()=>dialog.current.showModal())}</div>
    {open && <div className="record-transcript"><strong>Transcript</strong><p>{transcript ?? track.transcript}</p></div>}
    <dialog className="studio-dialog removal-dialog" ref={dialog} aria-label={trashed?"Delete recording permanently":"Move recording to Trash"}>
      <h2>{trashed?'Delete permanently?':'Move to Trash?'}</h2><p>{track.title}</p><small>{trashed?'This removes the recording from your library permanently.':'You can restore this recording from Trash.'}</small>
      <div className="dialog-actions"><button className="button secondary" autoFocus onClick={()=>dialog.current.close()}>No, keep it</button><button className="button primary" disabled={busy} onClick={()=>change(trashed?'purge':'trash')}>{trashed?'Yes, delete':'Yes, move to Trash'}</button></div>
      {error && <p role="alert">{error}</p>}
    </dialog>
    {error && !dialog.current?.open && <span role="alert">{error}</span>}
  </div>;
}

export function RecordingLibrary({onFirstPage, kind='', trash=false, generation:studioJob, reuse, edit, details}) {
  const designJob=useSyncExternalStore(subscribeRenders,()=>kind==='design'?renderState('design'):null);
  const enhanceJob=useSyncExternalStore(subscribeRenders,()=>!kind&&!trash?renderState('enhance'):null);
  const pending=designJob || studioJob;
  const [items,setItems]=useState([]);
  const [query,setQuery]=useState('');
  const [engine,setEngine]=useState('');
  const [category,setCategory]=useState('');
  const [version,setVersion]=useState(0);
  const [next,setNext]=useState(null);
  const [loading,setLoading]=useState(true);
  const [error,setError]=useState('');
  const generation=useRef(0), loadingMore=useRef(false), sentinel=useRef(null);
  const load=useCallback(async(cursor, current)=>{
    loadingMore.current=true;setLoading(true);setError('');
    try {
      const params=new URLSearchParams({kind:kind||category,trash:String(trash),q:query,engine,limit:'20',cursor:String(cursor||0),exclude:!kind&&!trash?OWN_PAGES.join(','):''});
      const page=await api('library?'+params);
      if(current!==generation.current)return;
      setItems(prev=>{
        const seen=new Set(prev.map(row=>row.id));
        return [...prev,...page.items.filter(row=>!seen.has(row.id))];
      });
      setNext(page.next);
    }catch(err){if(current===generation.current)setError(err.message);}
    finally{if(current===generation.current){loadingMore.current=false;setLoading(false);if(!cursor)onFirstPage?.(true);}}
  },[kind,category,trash,query,engine,onFirstPage]);
  useEffect(()=>{
    const current=++generation.current;
    setNext(null);setItems([]);setLoading(true);setError('');
    const timer=setTimeout(()=>load(null,current),query?180:0);
    return ()=>{clearTimeout(timer);generation.current++;};
  },[load,version]);
  useEffect(()=>{
    const refresh=event=>{
      const record=event.detail?.record;
      if(record){
        if(trash || (kind && record.kind!==kind) || (!kind && OWN_PAGES.includes(record.kind)))return;
        if(!query && !engine && (!category || category===record.kind)){
          setItems(rows=>[record,...rows.filter(row=>row.id!==record.id)]);
        }else setVersion(n=>n+1);
        return;
      }
      if(event.detail?.id && (trash?event.detail.operation!=='trash':event.detail.operation!=='restore')){
        setItems(rows=>rows.filter(row=>row.id!==event.detail.id));
      }else setVersion(n=>n+1);
    };
    window.addEventListener('recordings-changed',refresh);
    return ()=>window.removeEventListener('recordings-changed',refresh);
  },[trash,kind,query,engine,category]);
  useEffect(()=>{
    if(!next || !sentinel.current || error)return;
    const observer=new IntersectionObserver(([entry])=>{
      if(entry.isIntersecting && !loadingMore.current)load(next,generation.current);
    },{rootMargin:'180px'});
    observer.observe(sentinel.current);return ()=>observer.disconnect();
  },[next,load,error]);
  const title=trash?'Removed recordings':kind==='design'?'Recent auditions':'Recordings';
  async function useRecord(item){
    if(reuse && (item.kind===kind || item.kind==='studio')) return reuse(await api('library/'+item.id));
    const page=pages[item.kind];
    location.assign(page+'?reuse='+encodeURIComponent(item.id));
  }
  return <section className="history-section"><div className="section-heading"><h2>{title}</h2>
    </div>
    {kind!=='design' && <div className="list-toolbar"><label className="search-box"><Search size={15}/><input type="search" aria-label="Search recordings" placeholder="Search recordings…" value={query} onChange={e=>setQuery(e.target.value)}/></label>
      {!kind && <><select className="input" aria-label="Recording type" value={category} onChange={e=>setCategory(e.target.value)}><option value="">All types</option>{Object.entries(labels).filter(([k])=>trash||!OWN_PAGES.includes(k)).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select>
      <select className="input" aria-label="Filter by model" value={engine} onChange={e=>setEngine(e.target.value)}><option value="">All models</option>{Object.entries(MODELS).map(([k,v])=><option key={k} value={k}>{v.name}</option>)}{trash && <option value="design">Voice design</option>}</select></>}</div>}
    <div className="take-list"><GenerationRow state={pending}/><GenerationRow state={enhanceJob}/>{items.map(item=>{
      const track={...audioTrack(item),engine:item.engine,kind:item.kind,url:'/api/library/'+item.id+'/audio',title:item.title||item.text||item.name||'Recording',transcript:item.text,
        artwork:{id:item.voice||item.id,name:item.voice_name || item.title || labels[item.kind]},
        kindLabel:labels[item.kind] || 'Recording', voiceName:item.voice_name, enhanced:!!item.enhanced,
        detail:[!item.voice_name && (item.language||item.target), item.created && new Date(item.created*1000).toLocaleDateString(undefined,{month:'short',day:'numeric'})].filter(Boolean).join(' · ')};
      return <RecordingRow showReady={!trash} key={item.id} track={track} onTitle={details && item.kind==='studio'?async()=>details(await api("library/"+item.id)):undefined}
        action={<RecordActions track={track} fullTranscript={()=>api('library/'+item.id)} trashed={trash} onReuse={pages[item.kind] ? ()=>useRecord(item) : undefined} enhanceBusy={!!enhanceJob} onEnhance={!trash && item.kind==='studio' && !item.enhanced ? ()=>enhanceTake(item.id) : undefined} onEdit={item.kind==='design' ? async()=>edit?edit(await api('library/'+item.id)):location.assign('/design.html?edit='+item.id) : undefined}/>}/>;
    })}</div>
    {loading && <p className="library-state" role="status"><LoaderCircle className="spinner" size={15}/> Loading recordings…</p>}
    {error && <p className="library-state" role="alert">{error}<button className="quiet" onClick={()=>load(next,generation.current)}>Retry</button></p>}
    {!loading && !error && !items.length && !pending && !enhanceJob && <p className="library-state">{query||engine||category?'No matching recordings.':trash?'Trash is empty.':kind==='design'?'Generated auditions will appear here.':'Generated recordings will appear here.'}</p>}
    {next && <button className="quiet more-records" ref={sentinel} disabled={loading} onClick={()=>load(next,generation.current)}>Load more <ChevronDown size={14}/></button>}
  </section>;
}

