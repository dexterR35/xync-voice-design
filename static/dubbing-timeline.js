import {el, node, field, select, languages, message} from './workspace-tools.js';

const clamp = (value, low, high) => Math.max(low, Math.min(high, value));
const round = value => Math.round(value * 1000) / 1000;
const minClip = .021;

function stamp(seconds, precise = false) {
  const ticks = Math.round(seconds * (precise ? 100 : 1));
  const whole = precise ? Math.floor(ticks / 100) : ticks;
  const time = Math.floor(whole / 60) + ':' + String(whole % 60).padStart(2, '0');
  return precise ? time + '.' + String(ticks % 100).padStart(2, '0') : time;
}

// The studio's preview is a 16 kHz mono PCM WAV. Reduce it once per project,
// independent of zoom, without allocating a decoded multichannel audio buffer.
async function sourceWave(url, signal) {
  const response = await fetch(url, {signal});
  if (!response.ok) return;
  const bytes = new DataView(await response.arrayBuffer());
  for (let offset = 12; offset + 8 <= bytes.byteLength;) {
    const length = bytes.getUint32(offset + 4, true);
    if (bytes.getUint32(offset) === 0x64617461) {
      const samples = Math.floor(Math.min(length, bytes.byteLength - offset - 8) / 2);
      const bars = new Float32Array(Math.min(4096, samples));
      for (let i = 0; i < bars.length; i++) {
        const start = Math.floor(i * samples / bars.length);
        const end = Math.floor((i + 1) * samples / bars.length);
        for (let j = start; j < end; j += Math.max(1, Math.floor((end - start) / 160))) {
          bars[i] = Math.max(bars[i], Math.abs(bytes.getInt16(offset + 8 + 2 * j, true)) / 32768);
        }
      }
      return {bars, duration:samples / 16000};
    }
    offset += 8 + length + (length % 2);
  }
}

export function createTimeline(getProject, getTarget, changed, editSpeakerTrack) {
  const scroll = el('seqScroll'), board = el('seqBoard'), inspector = el('segments');
  let projectId, selectedId, pixelsPerSecond, scale, position = 0, currentTrack = 'source';
  let tracks = {}, mediaEvents, waveRequest, waveform, frame, playhead, cueEnd;
  const project = () => getProject();
  const selected = () => project().segments.find(s => s.id === selectedId);
  const targetName = () => languages[getTarget()] || getTarget();
  const locked = () => el('editing').disabled;
  const trackName = key => ({source:'Source audio', dub:targetName() + ' mix', bed:'Music & effects'})[key];
  const clips = new Map();
  let inField, outField;

  function transport() {
    const player = tracks[currentTrack];
    const playing = player && !player.paused;
    el('seqPlay').textContent = playing ? 'Ⅱ' : '▶';
    const label = (playing ? 'Pause ' : 'Play ') + trackName(currentTrack);
    el('seqPlay').setAttribute('aria-label', label);
    el('seqPlay').title = label;
    el('seqTime').textContent = stamp(position, true);
    el('overviewHead').style.left = (100 * position / project().duration) + '%';
    if (playhead) playhead.style.left = (position * scale) + 'px';
  }

  function seek(time, key = currentTrack) {
    if (!tracks[key]) return;
    if (key !== currentTrack) tracks[currentTrack]?.pause();
    currentTrack = key;
    cueEnd = null;
    position = clamp(time, 0, project().duration);
    const media = tracks[key];
    media.currentTime = Number.isFinite(media.duration) ? Math.min(position, media.duration) : position;
    transport();
    highlightTrack();
  }

  function highlightTrack() {
    board.querySelectorAll('[data-monitor]').forEach(button => {
      button.setAttribute('aria-pressed', String(button.dataset.monitor === currentTrack));
    });
  }

  function tick() {
    cancelAnimationFrame(frame);
    const player = tracks[currentTrack];
    if (!player) return;
    position = Math.min(player.currentTime, project().duration);
    if (cueEnd !== null && position >= cueEnd) {
      const stop = cueEnd;
      cueEnd = null;
      player.pause();
      player.currentTime = position = stop;
    }
    transport();
    if (!player.paused) {
      const x = position * scale;
      if (x > scroll.scrollLeft + visibleWidth() || x < scroll.scrollLeft) scroll.scrollLeft = x;
      frame = requestAnimationFrame(tick);
    }
  }

  function bindMedia() {
    mediaEvents?.abort();
    cancelAnimationFrame(frame);
    mediaEvents = new AbortController();
    const opts = {signal:mediaEvents.signal};
    tracks = {source:el('sourcePlayer').firstElementChild};
    if (el('dubPlayer').firstElementChild) tracks.dub = el('dubPlayer').firstElementChild;
    if (project().has_bed) tracks.bed = el('bedPreview');
    if (!tracks[currentTrack]) currentTrack = 'source';
    for (const [key, player] of Object.entries(tracks)) {
      player.addEventListener('play', () => {
        for (const other of Object.values(tracks)) if (other !== player) other.pause();
        if (key !== currentTrack) cueEnd = null;
        currentTrack = key;
        highlightTrack();
        tick();
      }, opts);
      player.addEventListener('seeked', () => { if (currentTrack === key) tick(); }, opts);
      player.addEventListener('pause', () => { if (currentTrack === key) tick(); }, opts);
      if (key !== 'source') player.addEventListener('loadedmetadata', drawBoard, opts);
    }
    seek(position);
  }

  el('seqPlay').onclick = () => {
    const player = tracks[currentTrack];
    cueEnd = null;
    if (!player.paused) player.pause();
    else player.play().catch(error => message(error.message));
  };

  function paintWave() {
    const canvas = board.querySelector('canvas');
    if (!waveform?.bars.length || !canvas) return;
    const peaks = waveform.bars;
    canvas.style.width = (Math.min(waveform.duration,project().duration) * scale) + 'px';
    canvas.width = peaks.length;
    canvas.height = 50;
    const ctx = canvas.getContext('2d');
    ctx.fillStyle = '#a99a88';
    for (let i = 0; i < peaks.length; i++) {
      const height = Math.max(1, Math.min(48, Math.sqrt(peaks[i]) * 48));
      ctx.fillRect(i, (50 - height) / 2, 1, height);
    }
  }

  function visibleWidth() {
    return Math.max(40, scroll.clientWidth - parseFloat(getComputedStyle(scroll).getPropertyValue('--track-head')));
  }

  const pan = el('overviewPan');
  function updateOverview() {
    const max = Math.max(0,scroll.scrollWidth - scroll.clientWidth);
    const total = max + visibleWidth();
    const window = el('overviewWindow');
    window.style.width = (100 * visibleWidth() / total) + '%';
    window.style.left = (100 * scroll.scrollLeft / total) + '%';
    pan.disabled = max <= 1;
    pan.value = max ? Math.round(1000 * scroll.scrollLeft / max) : 0;
    pan.setAttribute('aria-valuetext',stamp(scroll.scrollLeft / scale) + ' visible start');
  }
  scroll.addEventListener('scroll',updateOverview,{passive:true});
  pan.oninput = () => {scroll.scrollLeft = (scroll.scrollWidth - scroll.clientWidth) * Number(pan.value) / 1000;};
  pan.onpointerdown = event => {
    if (event.button !== 0 || locked()) return;
    event.preventDefault();
    pan.focus({preventScroll:true});
    const rect = pan.getBoundingClientRect(), viewport = el('overviewWindow').getBoundingClientRect();
    const offset = event.clientX >= viewport.left && event.clientX <= viewport.right
      ? event.clientX - viewport.left : viewport.width / 2;
    const move = e => {
      const fraction = (e.clientX - rect.left - offset) / rect.width;
      scroll.scrollLeft = fraction * (scroll.scrollWidth - scroll.clientWidth + visibleWidth());
    };
    move(event);
    pan.setPointerCapture(event.pointerId);
    pan.onpointermove = move;
    pan.onlostpointercapture = () => {pan.onpointermove = null;};
  };

  let orderedClips = [];
  function selectionStatus() {
    const seg = selected(), index = orderedClips.findIndex(s => s.id === selectedId);
    el('editRange').textContent = seg ? stamp(seg.start,true) + ' – ' + stamp(seg.end,true) +
      '  ·  ' + (seg.end - seg.start).toFixed(2) + ' s' : 'No caption selected';
    el('prevClip').disabled = index <= 0;
    el('nextClip').disabled = index < 0 || index >= orderedClips.length - 1;
  }

  function jumpClip(direction) {
    const index = orderedClips.findIndex(s => s.id === selectedId);
    const seg = orderedClips[index + direction];
    if (!seg) return;
    selectClip(seg);
    const x = seg.start * scale;
    if (x < scroll.scrollLeft || x + Math.min(80,(seg.end - seg.start) * scale) > scroll.scrollLeft + visibleWidth()) {
      scroll.scrollLeft = x - visibleWidth() / 4;
      updateOverview();
    }
  }
  el('prevClip').onclick = () => jumpClip(-1);
  el('nextClip').onclick = () => jumpClip(1);
  const snap = el('seqSnap');
  snap.onclick = () => snap.setAttribute('aria-pressed',String(snap.getAttribute('aria-pressed') !== 'true'));

  function row(code, name, kind, color, monitor, speakerId) {
    const header = node(monitor || speakerId ? 'button' : 'div', undefined, 'seq-track-head');
    const badge = node('span', code, 'track-code');
    header.append(badge, node('span', name, 'track-name'));
    header.style.setProperty('--track-color', color);
    header.title = name;
    if (monitor) {
      header.dataset.monitor = monitor;
      header.title = 'Monitor ' + name;
      header.onclick = () => seek(position, monitor);
    } else if (speakerId) {
      header.title = 'Edit voice for ' + name;
      header.setAttribute('aria-label', header.title);
      header.onclick = () => editSpeakerTrack(speakerId);
    }
    const lane = node('div', undefined, 'seq-lane ' + kind);
    lane.style.setProperty('--track-color', color);
    lane.onpointerdown = event => {
      if (locked() || event.button !== 0 || event.target.closest('.seq-clip')) return;
      const time = e => (e.clientX - lane.getBoundingClientRect().left) / scale;
      seek(time(event), monitor || currentTrack);
      lane.setPointerCapture(event.pointerId);
      lane.onpointermove = e => seek(time(e), monitor || currentTrack);
      lane.onlostpointercapture = () => {lane.onpointermove = null;};
    };
    board.append(header, lane);
    return lane;
  }

  function geometry(button, seg) {
    button.style.left = (seg.start * scale) + 'px';
    button.style.width = (Math.max(0, seg.end - seg.start) * scale) + 'px';
  }

  function updateClip(seg) {
    for (const button of clips.get(seg.id) || []) {
      const source = button.dataset.layer === 'source';
      const text = (source ? seg.text : seg.translations?.[getTarget()]) || (source ? 'New caption' : 'Untranslated');
      button.querySelector('.clip-text').textContent = text;
      button.title = stamp(seg.start, true) + ' – ' + stamp(seg.end, true) + ' · ' + text;
      button.setAttribute('aria-label', (source ? 'Source' : targetName()) + ' · ' + button.title);
      button.setAttribute('aria-pressed', String(seg.id === selectedId));
      geometry(button, seg);
    }
  }

  function selectClip(seg, doSeek = true) {
    const old = selected();
    selectedId = seg.id;
    if (old) updateClip(old);
    updateClip(seg);
    drawInspector();
    selectionStatus();
    if (doSeek) seek(seg.start);
  }

  function dragClip(event, button, seg) {
    if (locked() || event.button !== 0) return;
    event.preventDefault();
    button.focus({preventScroll:true});
    selectClip(seg);
    const originalStart = seg.start, originalEnd = seg.end;
    const origin = event.clientX, initialScroll = scroll.scrollLeft;
    const edge = event.target.dataset.edge;
    const anchors = [0,project().duration,...project().segments.filter(s => s.id !== seg.id).flatMap(s => [s.start,s.end])];
    const movingEdges = edge === 'start' ? [originalStart] : edge === 'end' ? [originalEnd] : [originalStart,originalEnd];
    let moved = false;
    button.setPointerCapture(event.pointerId);
    button.onpointermove = e => {
      const dx = e.clientX - origin + scroll.scrollLeft - initialScroll;
      if (!moved && Math.abs(dx) < 3) return;
      moved = true;
      let dt = dx / scale;
      if (snap.getAttribute('aria-pressed') === 'true' && !e.altKey) {
        let best = 6 / scale, correction = 0;
        for (const boundary of movingEdges) {
          for (const anchor of anchors) {
            const distance = anchor - (boundary + dt);
            if (Math.abs(distance) < best) {best = Math.abs(distance); correction = distance;}
          }
        }
        dt += correction;
      }
      if (edge === 'start') seg.start = round(clamp(originalStart + dt, 0, originalEnd - minClip));
      else if (edge === 'end') seg.end = round(clamp(originalEnd + dt, originalStart + minClip, project().duration));
      else {
        const shift = clamp(dt, -originalStart, project().duration - originalEnd);
        seg.start = round(originalStart + shift);
        seg.end = round(originalEnd + shift);
      }
      inField.value = seg.start;
      outField.value = seg.end;
      updateClip(seg);
      selectionStatus();
    };
    button.onlostpointercapture = () => {
      button.onpointermove = button.onlostpointercapture = null;
      if (!moved) return;
      changed();
      seek(edge === 'end' ? seg.end : seg.start);
      const layer = button.dataset.layer;
      drawBoard();
      clips.get(seg.id)?.find(b => b.dataset.layer === layer)?.focus({preventScroll:true});
    };
  }

  function dialogueLane(lane, segments, source) {
    const ends = [];
    const sorted = [...segments].sort((a,b) => a.start - b.start || a.end - b.end);
    for (const seg of sorted) {
      let level = ends.findIndex(end => end <= seg.start);
      if (level < 0) level = ends.length;
      ends[level] = seg.end;
      const button = node('button', undefined, 'seq-clip');
      button.dataset.layer = source ? 'source' : 'translation';
      button.style.top = (6 + level * 33) + 'px';
      const left = node('span', undefined, 'trim'), right = left.cloneNode();
      left.dataset.edge = 'start';
      right.dataset.edge = 'end';
      button.append(left, node('span', '', 'clip-text'), right);
      button.onpointerdown = e => dragClip(e, button, seg);
      button.onclick = e => { if (e.detail === 0) selectClip(seg); };
      if (!clips.has(seg.id)) clips.set(seg.id, []);
      clips.get(seg.id).push(button);
      lane.append(button);
      updateClip(seg);
    }
    lane.style.minHeight = (12 + Math.max(1, ends.length) * 33) + 'px';
  }

  function drawBoard() {
    const p = project();
    if (!p) return;
    orderedClips = [...p.segments].sort((a,b) => a.start - b.start || a.end - b.end);
    const width = visibleWidth();
    scale = Math.max(width / p.duration, pixelsPerSecond || width / p.duration);
    const extent = Math.max(width, Math.ceil(p.duration * scale));
    board.style.setProperty('--sequence-width', extent + 'px');
    board.replaceChildren();
    clips.clear();
    const ruler = row('','Tracks','seq-ruler','#c1c4bb');
    const steps = [.1,.25,.5,1,2,5,10,15,30,60,120,300,600,1800];
    const step = steps.find(t => t * scale >= 70) || 1800;
    board.style.setProperty('--tick', step * scale + 'px');
    for (let i = 0; i * step * scale < extent - 28; i++) {
      const tick = node('span', stamp(i * step, step < 1), 'seq-tick');
      tick.style.left = (i * step * scale) + 'px';
      ruler.append(tick);
    }
    const source = row('A1','Source audio','audio-lane','#a99a88','source');
    source.append(node('canvas'));
    paintWave();
    dialogueLane(row('CC','Source text','text-lane','#e8c380'),p.segments,true);
    const colors = ['#b9aa95','#caa084','#abb2aa','#d69b80','#b6ad9c','#bca8a0','#a7b0b4','#d5b591'];
    p.speakers.forEach((speaker,i) => dialogueLane(row('D' + (i+1),speaker.name || 'Speaker','voice-lane',colors[i % colors.length],null,speaker.id),
      p.segments.filter(seg => seg.speaker === speaker.id),false));
    for (const [key, code, color] of [['bed','FX','#b5cb91'],['dub','MX','#c38566']]) {
      if (!tracks[key]) continue;
      const name = trackName(key);
      const lane = row(code,name,'mix-lane',color,key);
      const region = node('div',key === 'bed' ? p.bed_name || name : name,'audio-region');
      const length = tracks[key].duration;
      region.style.width = (scale * Math.min(p.duration,Number.isFinite(length) ? length : p.duration)) + 'px';
      lane.append(region);
    }
    const overlay = node('div', undefined, 'seq-overlay');
    playhead = node('div', undefined, 'seq-head');
    overlay.append(playhead);
    board.append(overlay);
    highlightTrack();
    transport();
    el('seqDuration').textContent = '/ ' + stamp(p.duration, true);
    selectionStatus();
    updateOverview();
    el('trackSummary').textContent = targetName() + ' · ' + p.speakers.length + (p.speakers.length === 1 ? ' speaker' : ' speakers') + ' · ' + p.segments.length + (p.segments.length === 1 ? ' caption' : ' captions');
    el('zoomOut').disabled = scale <= width / p.duration + .001;
    el('zoomIn').disabled = scale >= 640;
  }

  scroll.onkeydown = event => {
    if (locked() || (event.target !== scroll && !event.target.closest('.seq-clip'))) return;
    if (event.key === '[' || event.key === ']') {
      event.preventDefault(); jumpClip(event.key === '[' ? -1 : 1); return;
    }
    if (event.key === ' ') {
      event.preventDefault();
      el('seqPlay').click();
      return;
    }
    const step = event.shiftKey ? 1 : .1;
    const times = {ArrowLeft:position - step, ArrowRight:position + step, Home:0, End:project().duration};
    if (!Object.hasOwn(times,event.key)) return;
    event.preventDefault();
    seek(times[event.key]);
    if (position * scale < scroll.scrollLeft || position * scale > scroll.scrollLeft + visibleWidth()) {
      scroll.scrollLeft = position * scale - visibleWidth() / 2;
    }
  };

  function zoom(factor) {
    const width = visibleWidth(), offset = position * scale - scroll.scrollLeft;
    pixelsPerSecond = factor ? Math.min(640, scale * factor) : 0;
    drawBoard();
    scroll.scrollLeft = factor ? position * scale - clamp(offset,0,width) : 0;
    updateOverview();
  }
  el('zoomIn').onclick = () => zoom(2);
  el('zoomOut').onclick = () => zoom(.5);
  el('zoomFit').onclick = () => zoom(0);

  function drawInspector() {
    inspector.replaceChildren();
    const seg = selected(), p = project();
    if (!seg) {
      inspector.append(node('p','Add a caption at the playhead, import an SRT, or transcribe the source to start editing.','note'));
      return;
    }
    const bar = node('div',undefined,'inspector-bar');
    const label = node('h3','Clip inspector');
    bar.append(label);
    for (const key of ['source','dub']) {
      if (!tracks[key]) continue;
      const audition = node('button','Audition ' + key);
      audition.onclick = () => {
        seek(seg.start,key);
        cueEnd = seg.end;
        tracks[key].play().catch(error => message(error.message));
      };
      bar.append(audition);
    }
    const remove = node('button','Remove','subtle danger');
    remove.onclick = () => {
      const index = p.segments.indexOf(seg);
      p.segments.splice(index,1);
      selectedId = p.segments[Math.min(index,p.segments.length-1)]?.id;
      changed();
      refresh();
    };
    bar.append(remove);
    const fields = node('div',undefined,'clip-fields');
    for (const [key,title] of [['start','In (seconds)'],['end','Out (seconds)']]) {
      const input = node('input');
      input.type = 'number'; input.step = '.001'; input.min = '0'; input.max = p.duration; input.value = seg[key];
      if (key === 'start') inField = input; else outField = input;
      input.onchange = () => {
        const lower = key === 'start' ? 0 : seg.start + minClip;
        const upper = key === 'start' ? seg.end - minClip : p.duration;
        const value = input.valueAsNumber;
        if (!Number.isFinite(value) || value < lower || value > upper) {
          input.value = seg[key];
          message('Choose a time inside the source and keep at least 0.02 seconds between In and Out.');
          return;
        }
        seg[key] = value;
        changed(); drawBoard();
      };
      fields.append(field(title,input));
    }
    const who = select(p.speakers.map(s => [s.id,s.name]),seg.speaker);
    who.setAttribute('aria-label','Speaker');
    who.onchange = () => {seg.speaker = who.value; changed(); drawBoard();};
    fields.append(field('Speaker',who));
    const texts = node('div',undefined,'cols');
    for (const source of [true,false]) {
      const input = node('textarea');
      input.rows = 2; input.maxLength = 5000;
      input.value = (source ? seg.text : seg.translations?.[getTarget()]) || '';
      input.oninput = () => {
        if (source) seg.text = input.value;
        else {seg.translations ??= {}; seg.translations[getTarget()] = input.value;}
        changed(); updateClip(seg);
      };
      texts.append(field(source ? 'Source dialogue' : targetName() + ' dialogue',input));
    }
    inspector.append(bar,fields,texts);
  }

  function refresh(id, mediaChanged = false) {
    const p = project();
    if (p.id !== projectId) {
      projectId = p.id;
      selectedId = null;
      position = 0; currentTrack = 'source'; cueEnd = null;
      pixelsPerSecond = Math.min(68, 32000 / p.duration);
      scroll.scrollLeft = 0;
      waveRequest?.abort();
      waveRequest = new AbortController();
      waveform = null;
      el('overviewWave').getContext('2d').clearRect(0,0,el('overviewWave').width,el('overviewWave').height);
      const request = waveRequest;
      sourceWave(p.preview_url,request.signal).then(data => {
        if (request !== waveRequest) return;
        waveform = data; paintWave();
        const preview = board.querySelector('.audio-lane canvas');
        if (preview && data) {
          const overview = el('overviewWave');
          overview.width = 1600; overview.height = 28;
          overview.getContext('2d').drawImage(preview,0,0,overview.width * Math.min(1,data.duration / p.duration),overview.height);
        }
      }).catch(() => {});
    }
    if (mediaChanged) bindMedia();
    selectedId = id || selectedId;
    if (!selected()) selectedId = p.segments[0]?.id;
    drawBoard(); drawInspector();
  }

  new ResizeObserver(() => { if (project() && scroll.clientWidth) drawBoard(); }).observe(scroll);
  return {refresh, get position() {return position;}};
}
