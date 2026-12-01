import {workspaceReady, el,node,api,action,message} from './workspace-tools.js';
let watching=false;
const delay=ms=>new Promise(resolve=>setTimeout(resolve,ms));
let packs=[], packJob=localStorage.getItem('formant.packJob')||'';
function showPack(){
  const p=packs.find(item=>item.engine===el('pack').value);if(!p)return;
  el('packState').textContent=p.installed?'Installed':'Available on demand';
  el('packDetail').textContent=p.description;
  el('prepare').textContent=p.installed?'Verify pack':'Download and prepare';
  el('prepare').disabled=!!packJob;el('pack').disabled=!!packJob;el('cancelPack').hidden=!packJob;
}
async function refreshPacks(){
  const previous=el('pack').value;packs=await api('packs');
  el('pack').replaceChildren(...packs.map(p=>new Option(p.name,p.engine)));
  if(packs.some(p=>p.engine===previous))el('pack').value=previous;
  showPack();
}
async function checkPack(){
  try{const job=await api('jobs/'+packJob);el('packProgress').textContent=job.error||job.phase;
    if(['completed','cancelled','failed'].includes(job.status)){packJob='';localStorage.removeItem('formant.packJob');await refreshPacks();return;}
  }catch(e){el('packProgress').textContent=e.message;if(e.status===404){packJob='';localStorage.removeItem('formant.packJob');showPack();return;}}
  if(packJob)setTimeout(checkPack,1200);
}
el('pack').onchange=showPack;
action(el('prepare'),async()=>{const job=await api('packs','POST',{engine:el('pack').value});packJob=job.id;localStorage.setItem('formant.packJob',packJob);showPack();checkPack();});
action(el('cancelPack'),()=>api('jobs/'+packJob,'DELETE'));
refreshPacks().then(()=>{if(packJob)checkPack();}).catch(e=>message(e.message)).finally(workspaceReady);
api('mcp-config').then(data=>{const entry=data.mcpServers.formant;
  const quote=s=>"'"+s.replaceAll("'","''")+"'";
  function showClient(){
    const client=el('client').value,desktop=client==='Claude Desktop';
    const prefix=client==='Codex'?'codex mcp add formant --':'claude mcp add --transport stdio --scope user formant --';
    el('config').textContent=desktop?JSON.stringify(data,null,2):prefix+' '+[entry.command,...entry.args].map(quote).join(' ');
    el('clientHelp').textContent=desktop?'Merge the formant entry into mcpServers in Claude Desktop’s local configuration, then restart Claude Desktop.':'Run this command in PowerShell, then open a new chat.';
    el('copy').textContent=desktop?'Copy configuration':'Copy command';
  }
  el('client').onchange=showClient;showClient();el('copy').hidden=false;el('prepare').hidden=false;})
  .catch(()=>{el('config').textContent='Open Connections on the studio PC to get its MCP client configuration.';});
action(el('copy'),async()=>{await navigator.clipboard.writeText(el('config').textContent);message('Configuration copied.');});

async function fingerprint(name,buffer){
  const bytes=await new Blob([name,'\n',buffer]).arrayBuffer();
  const digest=await crypto.subtle.digest('SHA-256',bytes);
  return Array.from(new Uint8Array(digest),v=>v.toString(16).padStart(2,'0')).join('');
}
async function exists(dir,name){try{return (await (await dir.getFileHandle(name)).getFile()).size>0;}catch(e){if(e.name==='NotFoundError')return false;throw e;}}
async function renderRecipe(file,dir,tag){
  const name=file.name,raw=await file.arrayBuffer(),hash=await fingerprint(name,raw),storage='formant-watch-'+hash;
  const output=name.slice(0,-5).slice(0,80)+'-'+hash.slice(0,12)+'.m4b';
  if(await exists(dir,output))return;
  const recipe=JSON.parse(new TextDecoder().decode(raw));
  if(!Array.isArray(recipe.chapters))return;
  let id=localStorage.getItem(storage),p;
  if(id){try{p=await api('production/books/'+id);}catch(e){if(e.status!==404)throw e;}}
  if(!p){p=await api('production/books','POST',recipe);localStorage.setItem(storage,p.id);}
  const url='production/books/'+p.id;
  const row=node('a',name+' · rendering','act');row.href='/production.html#'+p.id;tag.prepend(row);
  if(!p.downloads.m4b && p.status!=='running')p=await api(url+'/render','POST',{});
  while(watching && p.status==='running'){await delay(1200);p=await api(url);row.textContent=name+' · '+(p.phase||p.status);}
  if(!watching)return;
  if(!p.downloads.m4b)throw Error(p.error||p.phase||'Project render failed.');
  const res=await fetch(p.downloads.m4b);if(!res.ok||!res.body)throw Error('Audiobook download failed.');
  const handle=await dir.getFileHandle(output,{create:true});
  try{await res.body.pipeTo(await handle.createWritable());}
  catch(error){await dir.removeEntry(output);throw error;}
  row.textContent=name+' · exported';localStorage.removeItem(storage);
}
el('stop').onclick=()=>{watching=false;el('stop').disabled=true;el('watchStatus').textContent='Stopping after the current request…';};
action(el('pick'),async()=>{
  if(!window.showDirectoryPicker||!navigator.locks)throw Error('Open this workspace in Chrome or Edge using localhost or HTTPS to choose a folder.');
  let folder;try{folder=await showDirectoryPicker({mode:'readwrite',id:'formant-recipes'});}catch(e){if(e.name==='AbortError')return;throw e;}
  await navigator.locks.request('formant-folder-watcher',{ifAvailable:true},async lock=>{
    if(!lock)throw Error('Another tab is already watching a folder.');
    const exports=await folder.getDirectoryHandle('Xync exports',{create:true}),seen=new Map();
    watching=true;el('pick').disabled=true;el('stop').disabled=false;el('stop').hidden=false;el('activity').replaceChildren();
    try{while(watching){
      el('watchStatus').textContent='Watching '+folder.name;
      for await(const [name,handle] of folder.entries()){
        if(!watching)break;if(handle.kind!=='file'||!name.toLowerCase().endsWith('.json'))continue;
        const file=await handle.getFile(),stamp=file.size+'-'+file.lastModified;
        if(file.size>1800000||seen.get(name)===stamp)continue;
        if(Date.now()-file.lastModified<2000)continue;
        try{await renderRecipe(file,exports,el('activity'));seen.set(name,stamp);}
        catch(e){if(e.status===429){el('watchStatus').textContent='Waiting for queue capacity';break;}
          seen.set(name,stamp);el('activity').prepend(node('p',name+' · '+e.message));}
      }
      if(watching)await delay(2400);
    }}finally{watching=false;el('pick').disabled=false;el('stop').hidden=true;el('watchStatus').textContent='Watching stopped.';}
  });
});
