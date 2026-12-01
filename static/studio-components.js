/* Shared artwork and controls used on both studio ports. */
(() => {
const paths = {edit:'M5 4h9l4 4v3 M5 4v16h7 M14 4v5h5 M13 17l6-6 2 2-6 6-3 1z',spark:'M12 3l2.2 6.8L21 12l-6.8 2.2L12 21l-2.2-6.8L3 12l6.8-2.2z',sliders:'M3 7h7m5 0h6M3 17h11m5 0h2 M10 4v6m5 4v6',wave:'M3 10v4m4-8v12m5-16v20m5-16v12m4-8v4',plus:'M12 5v14M5 12h14',chip:'M6 6h12v12H6z M9 3v3m6-3v3m-6 12v3m6-3v3M3 9h3m-3 6h3m12-6h3m-3 6h3',down:'M12 3v12m-5-5 5 5 5-5 M4 16v4h16v-4'};
function icon(key) {
  const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
  svg.setAttribute('viewBox','0 0 24 24');svg.setAttribute('aria-hidden','true');
  const line=document.createElementNS(svg.namespaceURI,'path');
  line.setAttribute('d',paths[key]||paths.edit);svg.append(line);return svg;
}
class StudioBanner extends HTMLElement {
  connectedCallback(){
    this.classList.add('studio-banner');
    if(!this.querySelector('h1') || this.querySelector('.breadcrumbs'))return;
    const nav=document.createElement('nav');
    nav.className='breadcrumbs tool-crumb';nav.setAttribute('aria-label','Breadcrumb');
    const home=document.createElement('a');home.href=document.querySelector('studio-header')?.dataset.studio || '/';home.textContent='Workspace';
    const current=document.createElement('span');current.setAttribute('aria-current','page');
    current.textContent=this.querySelector('h1').textContent.replace(/\.$/,'');
    nav.append(home,document.createTextNode(' / '),current);this.prepend(nav);
  }
}
customElements.define('studio-banner',StudioBanner);
const sectionIcons={Projects:'edit',Import:'plus',Dictation:'wave','Master and export':'down','Source media':'wave',Exports:'down','Model packs':'chip','MCP connection':'chip','Starting voices':'wave','Recent auditions':'wave','Watch a folder':'plus','Languages and voices':'sliders'};
document.addEventListener('DOMContentLoaded',()=>{
  for(const heading of document.querySelectorAll('.studio-grid .card h2')){
    if(heading.id)continue;
    heading.prepend(icon(sectionIcons[heading.textContent]||'edit'));
  }
});
function deviceSummary(status){
  return {name:status.gpu||'CPU', memory:status.total?status.used+' / '+status.total+' GB':'CPU only',
          percent:status.total?status.used/status.total*100:0};
}
class StudioMonitor extends HTMLElement {
  connectedCallback(){
    this.innerHTML='<section class="card monitor-card"><h2>Engine monitor</h2><strong></strong><div class="mem"><span>GPU memory</span><small></small></div><progress max="100" aria-label="GPU memory used"></progress><p class="note"></p></section>';
    this.update=event=>{
      const s=event.detail,device=deviceSummary(s);
      this.querySelector('strong').textContent=device.name;this.querySelector('small').textContent=device.memory;
      this.querySelector('progress').value=device.percent;
      this.querySelector('p').textContent=s.waiting?s.waiting+' waiting in queue':s.phase==='Idle'?'Ready':s.phase;
    };
    window.addEventListener('studio-health',this.update);
  }
  disconnectedCallback(){window.removeEventListener('studio-health',this.update);}
}
customElements.define('studio-monitor',StudioMonitor);

})();
