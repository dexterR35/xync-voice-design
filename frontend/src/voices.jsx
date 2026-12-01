import {identity, VoiceInitials} from './artwork.jsx';
import { useEffect, useMemo, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { Check, Heart, Pause, Play, Plus, Search, X } from 'lucide-react';

const storageKey = 'formant.favoriteVoices';
function favoriteIds() {
  try { return new Set(JSON.parse(localStorage.getItem(storageKey)) || []); }
  catch { return new Set(); }
}
const deliveries = {
  Narration: /narrat|audiobook|documentary|storytell/i,
  Broadcast: /broadcast|radio|anchor|news/i,
  Conversation: /conversat|casual|podcast/i,
  Character: /character|scene|theatr|cinema|dramatic|stage/i,
  Whisper: /whisper|hushed/i,
  Instruction: /instruct|tutorial|guide/i,
};
function metadata(v) {
  const text = [v.name, v.detail, v.direction, v.prompt].filter(Boolean).join(' ');
  const character = v.gender || (/\b(female|woman)\b/i.test(text) ? 'Female' : /\b(male|man)\b/i.test(text) ? 'Male' : '');
  const styles = Object.keys(deliveries).filter(key => deliveries[key].test(text));
  const collection = v.removable ? 'My references' : v.id.startsWith('designed-') || v.url?.startsWith('/design-samples/') ? 'Design starters' : 'Studio voices';
  return {character, styles, language:v.language || '', collection, search:[text,character,...styles,v.language,collection].join(' ').toLowerCase()};
}

export function VoiceBrowser({voices=[], selected, onSelect, onPreview, playingUrl, disabled=false, loading=false, error='', label='Voice library'}) {
  const [query, setQuery] = useState('');
  const [filters, setFilters] = useState({});
  const [onlyFavorites, setOnlyFavorites] = useState(false);
  const [favorites,setFavorites] = useState(favoriteIds);
  const [focused,setFocused] = useState(null);
  // Clicking a row auditions the voice; Add commits it to the editor and returns focus to the script.
  function add(v){
    onSelect(v);setFocused(null);
    requestAnimationFrame(()=>document.querySelector('.script-input')?.focus());
  }
  useEffect(()=>{
    const sync=()=>setFavorites(favoriteIds());
    window.addEventListener('storage',sync);
    window.addEventListener('voice-favorites',sync);
    return ()=>{window.removeEventListener('storage',sync);window.removeEventListener('voice-favorites',sync);};
  },[]);
  function toggle(v) {
    const ids=favoriteIds(), key=identity(v);
    if(ids.has(key)) ids.delete(key); else ids.add(key);
    localStorage.setItem(storageKey,JSON.stringify([...ids]));
    window.dispatchEvent(new Event('voice-favorites'));
  }
  const rows=useMemo(()=>voices.map(v=>({v,...metadata(v)})),[voices]);
  const facets=[['character','Character'],['styles','Delivery'],['language','Language'],['collection','Collection']];
  const options=Object.fromEntries(facets.map(([key])=>[key,[...new Set(rows.flatMap(row=>row[key]).filter(Boolean))].sort()]));
  const terms=query.trim().toLowerCase().split(/\s+/);
  const visible=rows.filter(row=>(!onlyFavorites||favorites.has(identity(row.v))) && terms.every(t=>row.search.includes(t)) && facets.every(([key])=>!filters[key] || !options[key].includes(filters[key]) || [].concat(row[key]).includes(filters[key])));
  function reset(){setQuery('');setFilters({});setOnlyFavorites(false);}
  return <section className="voice-browser" aria-label={label}>
    <div className="vb-tabs"><button type="button" aria-pressed={!onlyFavorites} onClick={()=>setOnlyFavorites(false)}>All voices</button><button type="button" aria-pressed={onlyFavorites} onClick={()=>setOnlyFavorites(true)}><Heart size={13}/> Favorites</button></div>
    <label className="vb-search"><Search size={15}/><input type="search" placeholder="Search voices…" aria-label="Search voices" value={query} onChange={e=>setQuery(e.target.value)}/></label>
    <div className="vb-filters">{facets.filter(([key])=>options[key].length>1).map(([key,title])=><select key={key} aria-label={title+' filter'} value={options[key].includes(filters[key])?filters[key]:''} onChange={e=>setFilters({...filters,[key]:e.target.value})}><option value="">{title}</option>{options[key].map(opt=><option key={opt}>{opt}</option>)}</select>)}</div>
    <div className="vb-count"><small>{loading?'Loading voices…':visible.length+' of '+voices.length+' voices'}</small>{(query||onlyFavorites||Object.values(filters).some(Boolean))&&<button type="button" onClick={reset}><X size={12}/> Clear filters</button>}</div>
    <div className="vb-list" tabIndex={0} aria-label="Browse voices">{visible.map(({v,character,styles,language})=>{
      const active=selected===v.id, playing=!!v.url && playingUrl===v.url, fav=favorites.has(identity(v));
      const detail=[...new Set([styles[0],character,language].filter(Boolean))].join(' · ') || v.detail || (v.uses_reference?'Reference voice':'Studio voice');
      const staged=focused===v.id && !active;
      return <div key={v.id} className={'vb-row'+(active?' chosen':'')+(staged?' staged':'')}><button type="button" className="vb-pick" title={'Preview '+v.name} aria-pressed={staged} onClick={()=>{setFocused(v.id);if(v.url && !playing)onPreview?.(v);}}><VoiceInitials voice={v}/><span><strong>{v.name}</strong><small>{detail}</small></span>{active&&<Check size={13} aria-label="In use"/>}</button>{staged&&<button type="button" className="vb-add" disabled={disabled} aria-label={'Add '+v.name+' to the editor'} onClick={()=>add(v)}><Plus size={13}/> Add</button>}{v.url&&<button type="button" className="vb-action" aria-label={(playing?'Pause ':'Preview ')+v.name} onClick={()=>onPreview(v)}>{playing?<Pause size={14}/>:<Play size={14}/>}</button>}<button type="button" className="vb-action" aria-pressed={fav} aria-label={(fav?'Unfavorite ':'Favorite ')+v.name} onClick={()=>toggle(v)}><Heart size={14} fill={fav?'currentColor':'none'}/></button></div>;
    })}{!visible.length&&!loading&&<p>{error || (onlyFavorites?'No favorites match this view.':'No matching voices.')}</p>}</div>
  </section>;
}

class VoiceBrowserElement extends HTMLElement {
  connectedCallback(){
    if(Object.hasOwn(this,'options')){const initial=this.options;delete this.options;this.settings=initial;}
    this.root=createRoot(this);this.draw();
  }
  disconnectedCallback(){this.root?.unmount();this.root=null;}
  set options(value){this.settings=value;this.draw();}
  draw(){if(this.root&&this.settings)this.root.render(<VoiceBrowser {...this.settings}/>);}
}
if(!customElements.get('formant-voices'))customElements.define('formant-voices',VoiceBrowserElement);
