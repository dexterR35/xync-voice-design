import {isNewRecording,subscribeRenders} from '/generation.js';
import {RecordActions} from './library.jsx';
import {VoiceInitials} from './artwork.jsx';
import { useEffect, useId, useMemo, useRef, useState, useSyncExternalStore } from 'react';
import { AudioLines, Download, Pause, Play, RotateCcw, RotateCw, Sparkles, Volume2, VolumeX, WandSparkles } from 'lucide-react';
import { createRoot } from 'react-dom/client';
import { formatTime, modelName } from './studio.js';

import { playback } from '/playback.js';

const cache = new Map();
let work = Promise.resolve();

// Long PCM masters can span hours. Reduce them as bytes arrive so previewing
// a chaptered render never requires a full uncompressed copy in browser memory.
async function pcmEnvelope(response) {
  const reader = response.body.getReader();
  const bars = new Float32Array(1024);
  let header = new Uint8Array(), carry = new Uint8Array();
  let frame = 0, frames = 0, sampleRate, channels, stride, bits, format;
  try {
    while (true) {
      const {done,value} = await reader.read();
      if (done) break;
      let bytes = value;
      if (!frames) {
        const buffer = new Uint8Array(header.length + bytes.length);
        buffer.set(header); buffer.set(bytes,header.length); header = buffer;
        const view = new DataView(header.buffer);
        for (let p = 12; p + 8 <= header.length;) {
          const key = view.getUint32(p), size = view.getUint32(p + 4,true);
          if (key === 0x666d7420 && size >= 16 && p + 8 + size <= header.length) { // fmt
            format = view.getUint16(p + 8,true);
            channels = view.getUint16(p + 10,true);
            sampleRate = view.getUint32(p + 12,true);
            stride = view.getUint16(p + 20,true);
            bits = view.getUint16(p + 22,true);
            if (format === 65534 && size >= 40) format = view.getUint16(p + 32,true);
          }
          if (key === 0x64617461 && stride) { // data
            if (!(format === 1 && [16,24,32].includes(bits) || format === 3 && bits === 32) ||
                !channels || stride !== channels * bits / 8) return {peaks:[]};
            frames = Math.floor(size / stride);
            bytes = header.subarray(p + 8);
            header = new Uint8Array();
            break;
          }
          p += 8 + size + size % 2;
        }
        if (!frames) { if (header.length > 1048576) return {peaks:[]}; continue; }
      }
      if (carry.length) {
        const joined = new Uint8Array(carry.length + bytes.length);
        joined.set(carry); joined.set(bytes,carry.length); bytes = joined;
      }
      const view = new DataView(bytes.buffer,bytes.byteOffset,bytes.byteLength);
      const count = Math.min(frames - frame, Math.floor(bytes.length / stride));
      const step = Math.max(1,Math.floor(frames / (bars.length * 512)));
      for (let i = (step - frame % step) % step; i < count; i += step) {
        const bin = Math.min(bars.length - 1,Math.floor((frame+i) / frames * bars.length));
        for (let c = 0; c < channels; c++) {
          const offset = i * stride + c * bits / 8;
          // For integer PCM, the most significant 16 bits suffice for display.
          const sample = format === 3 ? view.getFloat32(offset,true) : view.getInt16(offset + bits/8 - 2,true) / 32768;
          bars[bin] = Math.max(bars[bin], Math.abs(sample));
        }
      }
      frame += count;
      if (frame >= frames) break;
      carry = bytes.slice(count * stride);
    }
  } finally { await reader.cancel(); }
  const max = Math.max(.01,...bars);
  return {peaks:bars.map(peak=>peak/max), duration:frames/sampleRate};
}

function waveform(url) {
  if (cache.has(url)) return cache.get(url);
  const result = work.then(async () => {
    if(/^\/api\/library\/[a-z0-9_-]+\/audio$/.test(url)){
      const response=await fetch(url.replace(/audio$/,'waveform'));
      if(!response.ok)throw Error('Waveform unavailable');
      return response.json();
    }
    const response = await fetch(url);
    if (!response.ok) throw Error('Audio unavailable');
    if (response.body && Number(response.headers.get('content-length')) > 16 * 1024 * 1024) {
      return pcmEnvelope(response);
    }
    const context = new OfflineAudioContext(1, 1, 24000);
    const decoded = await context.decodeAudioData(await response.arrayBuffer());
    const channels = Array.from({ length: decoded.numberOfChannels }, (_, index) => decoded.getChannelData(index));
    const bars = Array.from({ length: 1024 }, (_, index) => {
      let peak = 0;
      const start = Math.floor(index * decoded.length / 1024);
      const end = Math.floor((index + 1) * decoded.length / 1024);
      const step = Math.max(1, Math.floor((end - start) / 512));
      for (const samples of channels) {
        for (let i = start; i < end; i += step) peak = Math.max(peak, Math.abs(samples[i]));
      }
      return peak;
    });
    const max = Math.max(.01, ...bars);
    return {peaks:bars.map(peak => peak / max), duration:decoded.duration};
  }).catch(() => {cache.delete(url);return {peaks:[]};});
  work = result;
  if (cache.size >= 32) cache.delete(cache.keys().next().value);
  cache.set(url, result);
  return result;
}

export function Waveform({ url, current = 0, onSeek, onMeasure, compact = false }) {
  const container = useRef(null);
  const [visible, setVisible] = useState(false);
  const [data, setData] = useState(null);
  useEffect(() => {
    const observer = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting) {
        setVisible(true);
        observer.disconnect();
      }
    });
    observer.observe(container.current);
    return () => observer.disconnect();
  }, []);
  useEffect(() => {
    if (!visible || !url) return;
    let active = true;
    waveform(url).then(result => {
      if (active) { setData({ url, peaks:result.peaks }); onMeasure?.({url,duration:result.duration}); }
    });
    return () => { active = false; };
  }, [url, visible, onMeasure]);

  const peaks = data?.url === url ? data?.peaks : null;
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width));
    observer.observe(container.current);
    return () => observer.disconnect();
  }, []);
  const pitch = compact ? 5 : 4;
  const count = Math.min(1024, Math.max(1, Math.round(width / pitch)));
  const clip = 'wave-' + useId().replace(/:/g, '');
  const path = useMemo(() => {
    if (!peaks?.length) return '';
    return Array.from({ length: count }, (_, index) => {
      const start = Math.floor(index * peaks.length / count);
      const end = Math.floor((index + 1) * peaks.length / count);
      // A gentle curve keeps quiet passages visible without loud peaks dominating.
      const height = Math.max(.9, 15 * Math.pow(Math.max(...peaks.slice(start, end)), .8));
      return 'M' + (index * pitch + pitch / 2) + ' ' + (18 - height) + 'v' + (height * 2);
    }).join('');
  }, [peaks, count, pitch]);
  const fraction = Math.max(0, Math.min(1, current));
  function point(event) {
    const bounds = event.currentTarget.getBoundingClientRect();
    onSeek(Math.max(0, Math.min(1, (event.clientX - bounds.left) / bounds.width)));
  }
  return (
    <div ref={container} className={'waveform' + (compact ? ' compact-wave' : '')}>
      <svg className="signal-wave" aria-hidden="true" viewBox={'0 0 ' + count * pitch + ' 36'} preserveAspectRatio="none">
        {path ? <>
          <clipPath id={clip}><rect x="0" y="0" height="36" width={fraction * count * pitch} /></clipPath>
          <path d={path} />
          {fraction > 0 && <path className="wave-played" d={path} clipPath={'url(#' + clip + ')'} />}
        </> : <line x1="0" y1="18" x2="100%" y2="18" className="signal-baseline" />}
      </svg>
      {fraction > 0 && <span aria-hidden="true" className="wave-playhead" style={{left: (fraction * 100) + '%'}}/>}
      {onSeek && <input aria-label={compact ? 'Seek take' : 'Seek playback'} className="wave-seek" type="range" min="0" max="1000" value={Math.round(fraction * 1000)}
        onPointerDown={event => { if (event.button !== 0) return; event.preventDefault(); event.currentTarget.setPointerCapture(event.pointerId); point(event); }}
        onPointerMove={event => { if (event.currentTarget.hasPointerCapture(event.pointerId)) point(event); }}
        onChange={event => onSeek(Number(event.target.value) / 1000)} />}
    </div>
  );
}

export function usePlayer(onError) {
  const state = useSyncExternalStore(playback.subscribe, playback.getSnapshot);
  useEffect(() => {
    const report = event => onError(event.detail);
    // Playback failures and background studio work (such as Enhance) surface through the page notice.
    window.addEventListener('formant-playback-error',report);
    window.addEventListener('formant-notice',report);
    return () => { window.removeEventListener('formant-playback-error',report); window.removeEventListener('formant-notice',report); };
  }, [onError]);
  return { ...playback, ...state };
}

export function RecordingRow({ track, media, detail = track.detail, onTitle, action, showReady=true }) {
  const state = useSyncExternalStore(playback.subscribe, () => {
    const current = playback.getSnapshot();
    return current.track?.url === track.url ? current : null;
  });
  const [measurement,setMeasurement] = useState(null);
  const measured = measurement?.url === (track.waveUrl || track.url) ? measurement.duration : undefined;
  const duration = [track.duration,media?.duration,state?.duration,measured].find(value=>Number.isFinite(value) && value>0);
  const playing = state?.playing;
  const ready = useSyncExternalStore(subscribeRenders,()=>showReady && isNewRecording(track.libraryId || track.id));
  const actionLabel = playing ? 'Pause ' : 'Play ';
  const artwork = track.artwork || {id:track.id || track.url,name:track.title,detail:track.detail};
  const designed = track.kind === 'design' || track.engine === 'design';
  return <article className={'recording-row'+(playing?' is-playing':'')+(ready?' recording-ready':'')} data-engine={designed ? 'design' : track.engine || undefined}>
    <button type="button" className="cover-play" aria-label={actionLabel + track.title} title={actionLabel + track.title} onClick={() => playback.select(track,true,undefined,media)}>
      <VoiceInitials voice={artwork}/>
      <span className="cover-control" aria-hidden="true">{playing ? <Pause size={18} fill="currentColor"/> : <Play size={18} fill="currentColor"/>}</span>
      {duration && <span className="cover-duration">{formatTime(duration)}</span>}
    </button>
    <header className="recording-heading">
      {onTitle ? <button className="recording-title" title={track.title} onClick={onTitle}>{track.title}</button>
        : <strong className="recording-title" title={track.title}>{track.title}</strong>}
    </header>
    <div className="recording-controls audio-clip">
      <Waveform url={track.waveUrl || track.url} current={state?.fraction || 0} onMeasure={setMeasurement} compact onSeek={fraction => playback.select(track,true,fraction,media)}/>
    </div>
    <div className="recording-meta">
      {(track.kindLabel || designed) && <span className="kind-tag" data-kind={designed ? 'design' : track.kind}>{designed && <WandSparkles size={11}/>}{designed ? 'Voice design' : track.kindLabel}</span>}
      {track.enhanced && <span className="enhanced-tag" title="Restored with Resemble Enhance"><Sparkles size={11}/> Enhanced</span>}
      {track.voiceName && <span className="voice-tag" title={'Voice: ' + track.voiceName}>{track.voiceName}</span>}
      {!designed && modelName(track.engine) && <span className="model-tag" data-engine={track.engine} title={'Generated with ' + modelName(track.engine)}>{modelName(track.engine)}</span>}
      {detail && <small title={detail}>{detail}</small>}
    </div>
    {action || (track.libraryId && <RecordActions track={{...track,id:track.libraryId}} onReuse={track.reuse} onChange={track.changed}/>)}
  </article>;
}

// Static tool pages attach the original media element so timeline and linked seeks use the same clock.
class FormantClip extends HTMLElement {
  get clip() { return this._clip; }
  set clip(value) { this._clip = value; this.renderClip(); }
  connectedCallback() {
    if (Object.hasOwn(this,'clip')) { const value = this.clip; delete this.clip; this._clip = value; }
    this.root = createRoot(this);
    this.renderClip();
  }
  disconnectedCallback() {
    this.events?.abort();
    if (this._clip?.media) playback.release(this._clip.media);
    this.root?.unmount();
    this.root = null;
  }
  renderClip() {
    if (!this.root || !this._clip) return;
    const { track, media } = this._clip;
    this.events?.abort();
    this.events = new AbortController();
    if (media) {
      media.addEventListener('play', () => playback.select(track,false,undefined,media), {signal:this.events.signal});
      media.addEventListener('loadedmetadata', () => this.root?.render(<RecordingRow {...this._clip}/>), {signal:this.events.signal});
    }
    this.root.render(<RecordingRow {...this._clip}/>);
  }
}
customElements.define('formant-clip',FormantClip);

export function Player({ player, idleDetail = 'Select a take or preview a voice' }) {
  const { track, playing, time, duration, fraction, muted, rate } = player;
  return (
    <section className={playing?"transport is-playing":"transport"} aria-label="Audio player">
      <div className="now-playing">
        <span className="track-mark">{track ? <VoiceInitials voice={track.artwork || {id:track.url,name:track.title,detail:track.detail}}/> : <AudioLines size={20}/>}</span>
        <div className="dock-caption truncate"><strong title={track?.title}>{track?.title || 'Audio player'}</strong><small title={track?.detail || idleDetail}>{track?.detail || idleDetail}</small></div>
      </div>
      <div className="transport-controls">
        <button className="icon-button skip" title="Back 10 seconds" aria-label="Back 10 seconds" disabled={!track} onClick={() => player.skip(-10)}><RotateCcw size={16} /></button>
        <button className="player-play" title={playing ? 'Pause' : 'Play'} aria-label={playing ? 'Pause playback' : 'Play playback'} disabled={!track} onClick={player.toggle}>{playing ? <Pause size={17} fill="currentColor" /> : <Play size={17} fill="currentColor" />}</button>
        <button className="icon-button skip" title="Forward 10 seconds" aria-label="Forward 10 seconds" disabled={!track} onClick={() => player.skip(10)}><RotateCw size={16} /></button>
      </div>
      <Waveform url={track?.waveUrl || track?.url} current={fraction} onSeek={track ? player.playAt : undefined} />
      <div className="timecode"><span>{formatTime(time)}</span><span> / {formatTime(duration)}</span></div>
      <div className="transport-end">
        <select title="Playback speed" aria-label="Playback speed" value={rate} onChange={event => player.setRate(Number(event.target.value))}>
          {[.75, 1, 1.25, 1.5, 2].map(value => <option key={value} value={value}>{value}×</option>)}
        </select>
        <button className="icon-button" title={muted ? 'Unmute' : 'Mute'} aria-label={muted ? 'Unmute' : 'Mute'} onClick={() => player.setMuted(!muted)}>{muted ? <VolumeX size={17} /> : <Volume2 size={17} />}</button>
        {track?.filename && <a className="icon-button download" href={track.url} download={track.filename} title="Download WAV" aria-label="Download WAV"><Download size={17} /></a>}
      </div>
    </section>
  );
}
