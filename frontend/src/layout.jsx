import { Activity, Trash2, BookAudio, ChevronDown, BrainCircuit, Languages, MicVocal, PanelLeftClose, PanelLeftOpen, WandSparkles } from 'lucide-react';

const Glyph = ({ icon: Icon, tone }) => <span className="nav-glyph" data-tone={tone} aria-hidden="true"><Icon size={15} strokeWidth={2.1} /></span>;
import { useState } from 'react';
import { BrandMark } from './startup.jsx';

const themeKey = 'formant.theme';
function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  document.querySelector('meta[name=theme-color]')?.setAttribute('content', theme === 'dark' ? '#101011' : '#f3f3f0');
}
applyTheme(localStorage.getItem(themeKey) === 'light' ? 'light' : 'dark');

function ThemeSwitch() {
  const [theme, setTheme] = useState(() => document.documentElement.dataset.theme || 'dark');
  const dark = theme === 'dark';
  function flip() {
    const next = dark ? 'light' : 'dark';
    localStorage.setItem(themeKey, next); applyTheme(next); setTheme(next);
  }
  return <button type="button" className="nav-item theme-toggle" role="switch" aria-checked={dark} onClick={flip} title={dark ? 'Switch to light mode' : 'Switch to dark mode'}>
    <span className="nav-label">Dark mode</span><span className="theme-switch" aria-hidden="true"><i/></span>
  </button>;
}
import { ENGINE_CONTROLS, MODELS, controlSpec, languageLabel, nativeKokoro, needsTranscript } from './studio.js';


export function Navigation({ collapsed, toggle, tab, openStudio, openTrash, status, launchTraining, training, path = '/', base = '' }) {
  const online = !!status;
  const percent = status?.total ? Math.max(0, Math.min(100, 100 * status.used / status.total)) : 0;
  const CollapseIcon = collapsed ? PanelLeftOpen : PanelLeftClose;
  return (
    <aside className="navigation" aria-label="Workspace navigation">
      <div className="brand-row">
        <a className="brand" href={base+'/'} title="Xync Voice Design" aria-label="Xync Voice Design home"><BrandMark/><span className="nav-label">Xync Voice Design</span></a>
        <button className="icon-button collapse-nav" onClick={toggle} title={collapsed ? 'Expand navigation' : 'Collapse navigation'} aria-label={collapsed ? 'Expand navigation' : 'Collapse navigation'} aria-expanded={!collapsed}><CollapseIcon size={16} /></button>
      </div>
      <div className="nav-body">
        <div className="nav-group">
          <span className="nav-heading">Workspace</span>
          {openStudio ? <button className="nav-item" onClick={openStudio} aria-current={tab === 'studio' ? 'page' : undefined} title="Voice studio"><Glyph icon={MicVocal} tone="studio" /><span className="nav-label">Voice studio</span></button> : <a className="nav-item" href={base+'/'} title="Voice studio"><Glyph icon={MicVocal} tone="studio" /><span className="nav-label">Voice studio</span></a>}
        </div>
        <div className="nav-group">
          <span className="nav-heading">Tools</span>
          <a className="nav-item" href={base+'/design.html'} aria-current={path === '/design.html' ? 'page' : undefined} title="Voice design"><Glyph icon={WandSparkles} tone="design" /><span className="nav-label">Voice design</span></a>
          <a className="nav-item" href={base+'/dubbing.html'} aria-current={path === '/dubbing.html' ? 'page' : undefined} title="Dubbing"><Glyph icon={Languages} tone="dub" /><span className="nav-label">Dubbing</span></a>
          <a className="nav-item" href={base+'/production.html'} aria-current={path === '/production.html' ? 'page' : undefined} title="Production"><Glyph icon={BookAudio} tone="production" /><span className="nav-label">Production</span></a>
          {(status?.local || path==='training') && <button aria-current={path==='training'?'page':undefined} className="nav-item" onClick={launchTraining} disabled={training} title="Training"><Glyph icon={BrainCircuit} tone="training" /><span className="nav-label">{training ? 'Opening…' : 'Training'}</span></button>}
          <a className="nav-item" onClick={openTrash?event=>{if(!event.ctrlKey && !event.metaKey && !event.shiftKey){event.preventDefault();openTrash();}}:undefined} href={base+'/?view=trash'} aria-current={tab==='trash'?'page':undefined} title="Trash"><Glyph icon={Trash2} tone="trash" /><span className="nav-label">Trash</span></a>
        </div>
      </div>
      <div className="nav-bottom nav-group">
      <section className="engine-monitor" aria-label="Engine monitor" title={[status?.gpu,status?.total ? status.used+" / "+status.total+" GB" : "",status?.phase].filter(Boolean).join(" · ")}>
        <div className="monitor-heading"><Activity size={14} /><strong>Engine monitor</strong><span className={'status-dot' + (online ? ' online' : '')} /></div>
        <p title={status?.gpu}>{status?.gpu || (online ? 'Checking compute' : 'Waiting for studio')}</p>
        {!!status?.total && <><div className="meter-label"><span>GPU memory</span><span>{status.used} / {status.total} GB</span></div><progress value={percent} max="100" aria-label="GPU memory used" /></>}
        <small title={status?.phase}>{status?.waiting ? status.waiting + ' waiting in queue' : status?.started || status?.external ? status.phase : online ? 'Queue clear' : 'Offline'}</small>
      </section>
        <a className="nav-item" href={base+'/connections.html'} aria-current={path === '/connections.html' ? 'page' : undefined} title="Connections"><span className="nav-label">Connections</span></a>
        <a className="nav-item" href={base+'/voice-credits.html'} aria-current={path === '/voice-credits.html' ? 'page' : undefined} title="Voice credits"><span className="nav-label">Voice credits</span></a>
        <ThemeSwitch />
      </div>
    </aside>
  );
}

export function ModelRail({ engine, selectEngine, disabled, status, online, view, onClose, children }) {
  return (
    <aside className={'model-rail' + (view === 'models' ? ' mobile-open' : '')} aria-label="Models">
      <div className="rail-top model-rail-top"><button className="quiet mobile-dismiss" onClick={onClose}>Done</button></div>
      <div className="composer-scroll">
      <label className="composer-model">Model<select className="input" value={engine} disabled={disabled} onChange={event=>selectEngine(event.target.value)}>
        {Object.entries(MODELS).map(([id,model])=><option key={id} value={id}>{model.name}</option>)}
      </select></label>

      {children}
      </div>
    </aside>
  );
}

function Control({ engine, name, config, change }) {
  const [label, min, max, step, low, high] = controlSpec(engine, name);
  const value = config[name];
  const valueLabel = name === 'speed' ? value.toFixed(2) + '×' : name === 'pitch' ? value + ' st' : step === 1 ? value : value.toFixed(2);
  return (
    <label className="slider">
      <span className="field-label">{label}<output>{valueLabel}</output></span>
      <input type="range" aria-label={label} aria-valuetext={String(valueLabel)} min={min} max={max} step={step} value={value} style={{ '--filled': ((value - min) / (max - min) * 100) + '%' }} onChange={event => change(name, Number(event.target.value))} />
      <span className="range-labels"><span>{low}</span><span>{high}</span></span>
    </label>
  );
}

export function VoiceInspector({ engine, voice, children, config, change, disabled, remove, view, closeView }) {
  return (
    <aside className={'inspector' + (view === 'settings' ? ' mobile-open' : '')} aria-label="Voice library">
      <div className="rail-top inspector-top"><button className="quiet inspector-close mobile-dismiss" onClick={closeView}>Done</button></div>
      <div className="inspector-scroll">
        <section className="inspector-section">
          {children}
          <div className="voice-actions">
            {voice?.removable && engine !== 'applio' && <button className="quiet" disabled={disabled} onClick={() => remove(voice)}>Remove reference</button>}
          </div>
          {needsTranscript(engine, voice) && <label className="field">Reference transcript<textarea className="input transcript" maxLength={4000} value={config.transcript} readOnly={!!voice?.transcript} disabled={disabled} onChange={event => change('transcript', event.target.value)} placeholder="Exact words in the selected recording" /></label>}
        </section>
      </div>
    </aside>
  );
}

export function SpeechSettings({ engine, model, voice, lastSeed, config, change, language, setLanguage, status, disabled, reset, importRef, exportSettings }) {
  const [primary, advanced] = ENGINE_CONTROLS[engine];
  const native = nativeKokoro(engine, voice);
  return (
    <section className="composer-settings" aria-label="Generation settings">
      <div className="settings-heading"><h2>Settings</h2><button className="quiet" disabled={disabled} onClick={reset}>Reset</button></div>
      <fieldset className="inspector-section settings-fields" disabled={disabled}>
        <h3>{engine === 'applio' ? 'Conversion' : 'Speech controls'}</h3>
        {engine !== 'applio' && <label className="field">Language<select className="input" disabled={model.language.length === 1} value={language} onChange={event => setLanguage(event.target.value)}>{model.language.map(code => <option key={code} value={code}>{languageLabel(engine, code)}</option>)}</select></label>}
        <p className="field-hint">{engine === 'kokoro' && voice?.uses_reference ? 'Kokoro reads your script and applies the reference voice’s timbre.' : model.hint}</p>
        {primary.map(name => <Control key={name} {...{ engine, name, config, change }} />)}
      </fieldset>
      <details className="inspector-section advanced">
        <summary>Advanced settings <ChevronDown size={15} /></summary>
        <fieldset className="advanced-fields" disabled={disabled}>
          {advanced.map(name => <Control key={name} {...{ engine, name, config, change }} />)}
          <label className="field">Compute device<select className="input" disabled={native || !status?.cuda} value={native || status?.cuda === false ? 'cpu' : config.device} onChange={event => change('device', event.target.value)}><option value="cuda">NVIDIA · CPU fallback</option><option value="cpu">CPU only</option></select></label>
          {!['kokoro', 'applio'].includes(engine) && <label className="field">Seed<input className="input" type="number" min="-1" max="2147483647" step="1" value={config.seed} onChange={event => change('seed', event.target.value)} /><span className="field-hint">Use −1 for a random seed.{lastSeed != null && <><br/>Last generated seed <strong>{lastSeed}</strong></>}</span></label>}
          <div className="inline-actions"><button className="quiet" onClick={() => importRef.current.click()}>Import manifest</button><button className="quiet" onClick={exportSettings}>Export manifest</button></div>
        </fieldset>
      </details>
      <div className="inspector-section export-format"><span>Output format</span><span className="format-badge">WAV</span></div>
    </section>
  );
}
