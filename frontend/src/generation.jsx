import {useSyncExternalStore} from 'react';
import {AudioLines, Square} from 'lucide-react';
import {renderState, subscribeRenders} from '/generation.js';

const bars = Array.from({length:88},(_,i)=>{
  const shape = Math.abs(Math.sin(i*.17)*Math.cos(i*.39))*.7 + Math.abs(Math.sin(i*1.8))*.3;
  return <rect key={i} x={i*4+1} y={12-shape*10} width="2" height={2+shape*20} rx="1"
    style={{animationDelay:(-2.6+i*.023)+'s'}}/>;
});

export function GenerationRow({state}){
  if(!state)return null;
  return <article className="recording-row render-pending" aria-label="Recording in progress">
    <span className="render-art" aria-hidden="true"><AudioLines size={22}/></span>
    <header className="recording-heading" role="status"><strong className="recording-title">{state.title}</strong><small>{state.detail}</small></header>
    {state.cancel && <button className="render-cancel quiet" onClick={state.cancel}><Square size={11}/> Cancel</button>}
    <div className="recording-controls render-envelope" aria-hidden="true"><svg viewBox="0 0 352 26" preserveAspectRatio="none">{bars}</svg></div>
  </article>;
}
export function RenderSlot({channel}){
  const state=useSyncExternalStore(subscribeRenders,()=>renderState(channel));
  return <GenerationRow state={state}/>;
}

