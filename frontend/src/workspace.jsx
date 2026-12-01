import { VoiceInitials } from './artwork.jsx';
import { useEffect, useRef, useState } from 'react';
import { AudioLines, Check, ChevronDown, CircleAlert, Download, FileAudio, FileText, LoaderCircle, Repeat2, RotateCcw, Tag, Trash2, Upload, X } from 'lucide-react';
import { SCRIPT_LIMIT, audioTrack, formatTime } from './studio.js';

export function WorkspaceNotice({ notice, onClose }) {
  if (!notice) return null;
  return <div className={'notice ' + (notice.error ? 'notice-error' : '')} role={notice.error ? 'alert' : 'status'}>{notice.error ? <CircleAlert size={16} /> : <Check size={16} />}<span>{notice.text}</span><button className="icon-button" aria-label="Dismiss message" onClick={onClose}><X size={14} /></button></div>;
}

function Performance({ source, sources, choose, onUpload, onRemove, onPreview, disabled, pending, player }) {
  return (
    <div className="source-body">
      <label className={'source-drop ' + (disabled ? 'disabled' : '')}>
        <span className="track-mark"><Upload size={18} /></span>
        <span><strong>{pending ? 'Preparing recording…' : 'Upload a recording'}</strong><small>WAV or FLAC · up to 5 minutes · 40 MB</small></span>
        <input type="file" accept=".wav,.flac" aria-label="Upload source recording" disabled={disabled} onChange={event => { onUpload(event.target.files[0]); event.target.value = ''; }} />
      </label>
      {!!sources.length && <label className="field">Saved recordings<select className="input" value={source?.id || ''} disabled={disabled} onChange={event => choose(sources.find(item => item.id === event.target.value))}><option value="">Choose a recording</option>{sources.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>}
      {source && <div className="source-selected"><FileAudio size={18} /><strong className="truncate">{source.name}</strong><button className="quiet" onClick={() => onPreview(source)}>{player.playing && player.track?.url === source.url ? 'Pause' : 'Preview'}</button>{source.removable && <button className="icon-button" title="Remove recording" aria-label="Remove recording" disabled={disabled} onClick={() => onRemove(source)}><Trash2 size={15} /></button>}</div>}
    </div>
  );
}

export function Editor({ engine, model, voice, draft, setDraft, openVoices,  editorRef, disabled, canGenerate, onGenerate, sourceProps, busy, idleLabel }) {
  const [tools, setTools] = useState('');
  const conversion = engine === 'applio';
  function insertCue(cue) {
    const editor = editorRef.current;
    const { selectionStart, selectionEnd } = editor;
    const tag = (selectionStart > 0 && !/\s/.test(draft[selectionStart - 1]) ? ' ' : '') + '[' + cue + '] ';
    const next = draft.slice(0, selectionStart) + tag + draft.slice(selectionEnd);
    if (next.length > SCRIPT_LIMIT) return;
    editor.setRangeText(tag, selectionStart, selectionEnd, 'end');
    setDraft(next);
    editor.focus();
  }
  return (
    <section className="editor-card" aria-labelledby="script-title">
      <div className="editor-top">
        <h2 id="script-title">{conversion ? <FileAudio size={17} /> : <FileText size={17} />}{conversion ? 'Source recording' : 'Script editor'}</h2>
        <button className="button voice-chip" disabled={disabled} onClick={openVoices}><VoiceInitials voice={voice} /><span className="truncate">{voice?.name || 'Choose voice'}</span><ChevronDown size={13} /></button>
      </div>
      {conversion ? <Performance {...sourceProps} disabled={disabled} /> : <>
        <textarea className="script-input" ref={editorRef} aria-label="Script text" value={draft} maxLength={SCRIPT_LIMIT} readOnly={busy} onChange={event => setDraft(event.target.value)} placeholder="Type the words you want to hear…" />
        <div className="editor-tools">
          <div className="inline-actions">
            {model.cues && <button className="quiet" disabled={busy} aria-expanded={tools === 'cues'} onClick={() => setTools(tools === 'cues' ? '' : 'cues')}><Tag size={14} /> Audio cues</button>}
          </div>
          <span className="count">{draft.length.toLocaleString()} / {SCRIPT_LIMIT.toLocaleString()}</span>
        </div>
        {tools === 'cues' && model.cues && <div className="tool-pills">{model.cues.map(cue => <button key={cue} className="button secondary" disabled={busy} onClick={() => insertCue(cue)}>[{cue}]</button>)}</div>}
      </>}
      <div className="editor-foot">
        
        <div className="editor-actions">
          {!conversion && draft && <button className="quiet clear-button" disabled={busy} onClick={() => { setDraft(''); editorRef.current.focus(); }}>Clear</button>}
          <button className="button primary" disabled={!canGenerate} onClick={onGenerate}>{busy ? <LoaderCircle className="spinner" size={16} /> : <AudioLines size={17} />}{busy ? 'Generating…' : idleLabel}<span className="shortcut" aria-hidden="true">Ctrl ↵</span></button>
        </div>
      </div>
    </section>
  );
}

export function Dialog({ title, onClose, children }) {
  const dialog = useRef(null);
  useEffect(() => {
    const element = dialog.current;
    element.showModal();
    return () => element.close();
  }, []);
  return <dialog ref={dialog} className="studio-dialog" aria-label={title} onCancel={event => { event.preventDefault(); onClose(); }} onClick={event => { if (event.target === event.currentTarget) onClose(); }}><div className="dialog-content"><header><h2>{title}</h2><button className="icon-button" aria-label="Close dialog" onClick={onClose}><X size={20} /></button></header>{children}</div></dialog>;
}

export function TakeDetails({ take, busy, notice, dismissNotice, onClose, restore, convert, remove }) {
  const track = audioTrack(take);
  return <Dialog title="Take details" onClose={onClose}><div className="dialog-body"><WorkspaceNotice notice={notice} onClose={dismissNotice} /><small className="take-detail-meta">{track.detail} · {formatTime(take.duration)}{take.sr ? ' · ' + take.sr / 1000 + ' kHz' : ''}</small><p className="assistant-answer">{track.title}</p><div className="dialog-actions"><button className="button secondary" disabled={busy} onClick={restore}><RotateCcw size={14} /> Reuse settings</button><button className="button secondary" disabled={busy} onClick={convert}><Repeat2 size={14} /> Convert take</button><a className="button secondary" href={track.url} download={track.filename}><Download size={14} /> WAV</a></div></div></Dialog>;
}
