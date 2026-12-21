const {html,hooks,state,registerWidget,openSheet,closeSheet,Icon}=window.DashHub;
const {useState,useEffect,useRef}=hooks;
const localItems=()=>state.value.gifstudio?.items||[];
function read(key,fallback){try{return JSON.parse(localStorage.getItem(key))??fallback}catch{return fallback}}
function save(key,value){try{localStorage.setItem(key,JSON.stringify(value))}catch{}}
const favoriteKey='dashhub.gifstudio.favorites';
const legacyKey='dashhub.gifstudio.giphyKey';
let giphyConfig={key:'',revision:'',ready:false,error:''};
let configRequest=null;
let requestedRevision;
function publishGiphyConfig(data){
  giphyConfig={key:data.key||'',revision:data.revision||'',ready:true,error:''};
  if(giphyConfig.key){try{localStorage.removeItem(legacyKey)}catch{}}
  window.dispatchEvent(new Event('gs-giphy-config'));
  return giphyConfig;
}
function loadGiphyConfig(revision){
  if(giphyConfig.ready&&giphyConfig.revision===revision)return Promise.resolve(giphyConfig);
  if(configRequest&&requestedRevision===revision)return configRequest;
  requestedRevision=revision;
  configRequest=(async()=>{
    try{
      const response=await fetch('/p/gifstudio/giphy-key',{cache:'no-store'});
      if(!response.ok)throw new Error('Could not load the shared GIPHY key.');
      const data=await response.json();
      if(requestedRevision!==revision)return giphyConfig;
      return publishGiphyConfig(data);
    }catch(e){
      if(requestedRevision!==revision)return giphyConfig;
      giphyConfig={...giphyConfig,ready:true,error:e.message};
      window.dispatchEvent(new Event('gs-giphy-config'));
      return giphyConfig;
    }finally{if(requestedRevision===revision)configRequest=null}
  })();
  return configRequest;
}
function useGiphyConfig(){
  const revision=state.value.gifstudio?.key_revision;
  const [config,setConfig]=useState(giphyConfig);
  useEffect(()=>{
    const sync=()=>setConfig(giphyConfig);
    window.addEventListener('gs-giphy-config',sync);sync();
    if(revision)loadGiphyConfig(revision);
    return()=>window.removeEventListener('gs-giphy-config',sync);
  },[revision]);
  return config;
}
const savedKey='dashhub.gifstudio.giphySaved';
const savedIds=()=>read(savedKey,[]);
const giphyId=id=>`giphy:${id}`;
function giphyItem(gif){
  const url=gif.images?.original?.mp4||gif.images?.downsized_small?.mp4;
  return {id:giphyId(gif.id),gifId:gif.id,title:gif.title||'GIPHY animation',url,remote:true};
}
function toggleSaved(id){
  const ids=savedIds(),next=ids.includes(id)?ids.filter(x=>x!==id):[...ids,id];
  if(next.length>100)return ids;
  save(savedKey,next);window.dispatchEvent(new Event('gs-favorites'));return next;
}
async function giphyRequest(path,params,signal){
  const response=await fetch(`https://api.giphy.com/v1/gifs${path}?${new URLSearchParams(params)}`,{signal,cache:'no-store'});
  if(!response.ok)throw new Error('GIPHY is unavailable. Check the API key and rate limit.');
  return (await response.json()).data;
}
function Button({icon,label,active,disabled,onClick,children}){
  return html`<button type="button" class=${`gs-btn${active?' gs-active':''}`} title=${label} aria-label=${label} aria-pressed=${active===undefined?undefined:active} disabled=${disabled} onPointerDown=${e=>e.stopPropagation()} onClick=${e=>{e.stopPropagation();onClick?.()}}>${icon&&html`<${Icon} name=${icon} size=${19}/>`}${children}</button>`;
}
function Player({w}){
  const items=localItems(),key=`dashhub.gifstudio.${w.id}`,prefsKey=`${key}.prefs`;
  const prefs=read(prefsKey,{});
  const [selected,setSelected]=useState(()=>read(key,w.scene||'')),[remote,setRemote]=useState(null),[playing,setPlaying]=useState(!matchMedia('(prefers-reduced-motion: reduce)').matches),[rotate,setRotate]=useState(prefs.configuredRotate===Boolean(w.rotate)?(prefs.rotate??Boolean(w.rotate)):Boolean(w.rotate)),[shuffle,setShuffle]=useState(prefs.shuffle??false),[favoritesOnly,setFavoritesOnly]=useState(prefs.favoritesOnly??false),[favorites,setFavorites]=useState(()=>read(favoriteKey,[])),[saved,setSaved]=useState(savedIds),[failed,setFailed]=useState(false);
  const video=useRef(null),hideTimer=useRef(null);
  const [controlsVisible,setControlsVisible]=useState(false);
  const giphyKey=useGiphyConfig().key;
  const local=favoritesOnly?items.filter(x=>favorites.includes(x.id)):items;
  const references=giphyKey?saved.map(id=>({id:giphyId(id),gifId:id,title:'Loading GIPHY animation',remote:true})):[];
  const playlist=[...local,...references];
  const entry=remote?.id===selected?remote:playlist.find(x=>x.id===selected)||playlist[0];
  const current=entry?.remote&&remote?.id===entry.id?remote:entry;
  const isSaved=current?.remote?saved.includes(current.gifId):favorites.includes(current?.id);
  const canStep=playlist.length>1||(playlist.length===1&&playlist[0].id!==current?.id);
  function choose(item){
    setFailed(false);setSelected(item.id);setRemote(item.remote&&item.url?item:null);
    if(!item.remote||savedIds().includes(item.gifId))save(key,item.id);
    if(!item.remote&&favoritesOnly&&!favorites.includes(item.id))setFavoritesOnly(false);
    setPlaying(true);
  }
  function step(delta){
    if(!playlist.length)return;
    const index=playlist.findIndex(x=>x.id===current?.id);
    const next=index<0?(delta>0?0:playlist.length-1):shuffle&&playlist.length>1?(index+1+Math.floor(Math.random()*(playlist.length-1)))%playlist.length:(index+delta+playlist.length)%playlist.length;
    choose(playlist[next]);
  }
  useEffect(()=>{save(prefsKey,{rotate,shuffle,favoritesOnly,configuredRotate:Boolean(w.rotate)})},[rotate,shuffle,favoritesOnly,w.rotate]);
  useEffect(()=>{
    if(!entry?.remote||entry.url||!giphyKey)return;
    const controller=new AbortController();setFailed(false);
    giphyRequest(`/${encodeURIComponent(entry.gifId)}`,{api_key:giphyKey,rating:'g'},controller.signal).then(gif=>{
      if(controller.signal.aborted)return;
      const resolved=gif?.id?giphyItem(gif):null;
      if(!resolved?.url){setFailed(true);return}
      setRemote(resolved);
    }).catch(e=>{if(e.name!=='AbortError')setFailed(true)});
    return()=>controller.abort();
  },[entry?.id,entry?.url,giphyKey]);
  useEffect(()=>{
    if(!rotate||!playing||!canStep)return;
    const timer=setInterval(()=>{if(!document.hidden)step(1)},Math.max(10,Math.min(3600,Number(w.seconds)||60))*1000);
    return()=>clearInterval(timer);
  },[rotate,playing,current?.id,playlist.map(x=>x.id).join(','),shuffle,w.seconds]);
  useEffect(()=>{const el=video.current;if(!el)return;if(playing)el.play().catch(()=>{setPlaying(false)});else el.pause()},[playing,current?.url]);
  useEffect(()=>{
    const sync=()=>{setFavorites(read(favoriteKey,[]));setSaved(savedIds())};
    window.addEventListener('gs-favorites',sync);window.addEventListener('storage',sync);
    return()=>{window.removeEventListener('gs-favorites',sync);window.removeEventListener('storage',sync)};
  },[]);
  function mark(){
    if(!current)return;
    if(current.remote){
      const next=toggleSaved(current.gifId);setSaved(next);
      if(next.includes(current.gifId))save(key,current.id);
      else if(read(key,'')===current.id)save(key,items[0]?.id||'');
    }else{
      const next=favorites.includes(current.id)?favorites.filter(id=>id!==current.id):[...favorites,current.id];
      save(favoriteKey,next);setFavorites(next);window.dispatchEvent(new Event('gs-favorites'));
    }
  }
  function hideControls(){clearTimeout(hideTimer.current);setControlsVisible(false)}
  function showControls(){clearTimeout(hideTimer.current);setControlsVisible(true);hideTimer.current=setTimeout(()=>setControlsVisible(false),6500)}
  useEffect(()=>()=>clearTimeout(hideTimer.current),[]);
  function browse(){hideControls();openSheet(Library,{choose,currentId:current?.id})}
  function tapArt(){if(w.controls===false||!current||failed){browse();return}if(controlsVisible)hideControls();else showControls()}
  const appearance=["gs-player",w.bg||w.bgImage?"gs-custom-bg":"",w.bg||w.textColor?"gs-custom-ink":"",w.textColor&&!w.bg?"gs-custom-text":""].filter(Boolean).join(" ");
  return html`<div class=${appearance} style=${{'--gs-fit':w.fit==='cover'?'cover':'contain',...(w.bg?{'--gs-overlay':w.bg}:{})}}>
    ${current?.url&&!failed?html`<video key=${current.url} ref=${video} src=${current.url} loop muted playsinline preload="metadata" onError=${()=>setFailed(true)} aria-label=${current.title}/>`:html`<div class="gs-empty"><${Icon} name="image" size=${30}/><strong>${failed?'Animation unavailable':current?.remote?'Loading GIPHY animation…':'Add an animation'}</strong></div>`}
    <button class="gs-art-open" type="button" aria-label=${w.controls===false||!current||failed?'Browse GIF library':controlsVisible?'Hide playback controls':'Show playback controls'} aria-expanded=${w.controls===false?undefined:controlsVisible} onPointerDown=${e=>e.stopPropagation()} onClick=${e=>{e.stopPropagation();tapArt()}}>${!controlsVisible&&html`<span class="gs-hint" aria-hidden="true">•••</span>`}</button>
    ${controlsVisible&&html`<div class="gs-title"><span>${current?.title||'GIF Studio'}</span></div>`}
    ${current?.remote&&html`<span class="gs-remote-credit gs-credit">Powered by GIPHY</span>`}
    ${w.controls!==false&&controlsVisible&&html`<div class="gs-controls" onPointerDownCapture=${showControls} onKeyDownCapture=${showControls}><${Button} label="Previous animation" icon="chevron-left" disabled=${!canStep} onClick=${()=>step(-1)}/><${Button} label=${playing?'Pause animation':'Play animation'} icon=${playing?'pause':'play'} onClick=${()=>setPlaying(p=>!p)}/><${Button} label="Next animation" icon="chevron-right" disabled=${!canStep} onClick=${()=>step(1)}/><${Button} label="Auto-rotate animations" icon="refresh" active=${rotate} onClick=${()=>setRotate(r=>!r)}/><${Button} label="Shuffle animations" icon="shuffle" active=${shuffle} onClick=${()=>setShuffle(s=>!s)}/><${Button} label=${current?.remote?(isSaved?"Remove GIPHY from rotation":"Save GIPHY to rotation"):"Favorite animation"} icon="star" active=${isSaved} disabled=${!current} onClick=${mark}/><${Button} label="Favorites only" icon="filter" active=${favoritesOnly} onClick=${()=>{setRemote(null);setFailed(false);setFavoritesOnly(f=>!f)}}/><${Button} label="Open GIF library" icon="image" onClick=${browse}><span>Library</span><//></div>`}
  </div>`;
}
function Library({choose,currentId}){
  const items=localItems();const [tab,setTab]=useState('local'),[only,setOnly]=useState(false),[favorites,setFavorites]=useState(()=>read(favoriteKey,[])),[message,setMessage]=useState(''),[uploading,setUploading]=useState(false),[query,setQuery]=useState(''),[results,setResults]=useState([]),[searching,setSearching]=useState(false),[saved,setSaved]=useState(savedIds);
  const config=useGiphyConfig();
  const fileInput=useRef(null),request=useRef(null);
  useEffect(()=>()=>request.current?.abort(),[]);
  function select(item){choose(item);closeSheet()}
  function favorite(item){const next=favorites.includes(item.id)?favorites.filter(id=>id!==item.id):[...favorites,item.id];save(favoriteKey,next);setFavorites(next);window.dispatchEvent(new Event('gs-favorites'))}
  async function upload(file){if(!file)return;setMessage('');if(!file.name.toLowerCase().endsWith('.gif')||file.size>10*1024*1024){setMessage('Choose a GIF file up to 10 MB.');return}setUploading(true);try{const r=await fetch('/p/gifstudio/upload',{method:'POST',headers:{'Content-Type':'image/gif','X-Gif-Name':encodeURIComponent(file.name)},body:file});if(!r.ok)throw new Error(await r.text());const {id}=await r.json();setMessage('Animation added to the library.');setOnly(false);setTab('local')}catch(e){setMessage(e.message||'Upload failed.')}finally{setUploading(false);if(fileInput.current)fileInput.current.value=''}}
  async function loadGiphy(mode,e){
    e?.preventDefault();setMessage('');request.current?.abort();setResults([]);setSearching(false);
    if(mode==='saved'&&!savedIds().length){setMessage('Save GIFs with the star button to add them to rotation.');return}
    const key=config.key;
    if(!key){setMessage(config.ready?'Set the GIPHY API key in Extensions → GIF Studio.':'Loading the shared GIPHY key.');return}
    const controller=new AbortController();request.current=controller;setSearching(true);
    try{
      const params={api_key:key,rating:'g'};
      let path='';
      if(mode==='saved')params.ids=savedIds().join(',');
      else{path=query.trim()?'/search':'/trending';params.limit='24';if(query.trim())params.q=query.trim()}
      const data=await giphyRequest(path,params,controller.signal);
      if(controller.signal.aborted)return;
      setResults(Array.isArray(data)?data:[]);
      if(!data?.length)setMessage('No GIFs found.');
    }catch(e){if(e.name!=='AbortError')setMessage(e.message)}finally{if(request.current===controller)setSearching(false)}
  }
  function switchTab(next){request.current?.abort();setSearching(false);setTab(next);setMessage('');setResults([]);if(next==='saved')loadGiphy('saved')}
  function saveGiphy(gif){
    const next=toggleSaved(gif.id);setSaved(next);
    if(next.includes(gif.id))setMessage('Saved to your rotation.');
    else if(next.length>=100)setMessage('You can save up to 100 GIPHY animations.');
    else setMessage('Removed from your rotation.');
  }
  const shown=only?items.filter(x=>favorites.includes(x.id)):items;
  return html`<div class="sheet-body gs-sheet"><header><div><h2 class="sheet-title">GIF Studio</h2><p class="sheet-sub">${tab==='giphy'?'Star a GIF to add it to rotation.':tab==='saved'?'Select a saved animation or remove it with the star.':'Choose an animation for this widget.'}</p></div><nav><${Button} active=${tab==='local'} onClick=${()=>switchTab('local')}>Local library<//><${Button} active=${tab==='giphy'} onClick=${()=>switchTab('giphy')}>GIPHY search<//><${Button} active=${tab==='saved'} onClick=${()=>switchTab('saved')}>Saved GIPHY (${saved.length})<//></nav></header>
  ${tab==='local'?html`<div class="gs-tools"><${Button} icon="plus" disabled=${uploading} onClick=${()=>fileInput.current?.click()}>${uploading?'Converting…':'Upload GIF'}<//><input ref=${fileInput} type="file" accept="image/gif,.gif" hidden onChange=${e=>upload(e.currentTarget.files[0])}/><${Button} icon="star" active=${only} onClick=${()=>setOnly(o=>!o)}>Favorites<//><span>${shown.length} animations</span></div>`:tab==='giphy'?html`<form class="gs-search" onSubmit=${e=>loadGiphy('search',e)}>${config.key?html`<span class="gs-config-status">Shared key saved</span>`:html`<span>Set the GIPHY API key in Extensions → GIF Studio.</span>`}<input aria-label="Search GIPHY" value=${query} placeholder="Search GIFs" onInput=${e=>setQuery(e.currentTarget.value)}/><button class="gs-btn" type="submit" disabled=${searching||!config.key}>${searching?'Searching…':query.trim()?'Search':'Trending'}</button><span class="gs-credit">Powered by GIPHY</span></form>`:html`<div class="gs-tools"><span>${saved.length} saved GIFs · Included in rotation</span><${Button} icon="refresh" disabled=${searching||!config.key} onClick=${()=>loadGiphy('saved')}>Refresh<//><span class="gs-credit">Powered by GIPHY</span></div>`}
  ${(message||(tab!=='local'&&config.error))&&html`<p class="gs-message" role="status">${message||config.error}</p>`}
  <div class="gs-library" data-noswipe>${tab==='local'?shown.map(item=>html`<div class=${`gs-card${currentId===item.id?' gs-selected':''}`} key=${item.id}><button class="gs-preview" aria-label=${`Select ${item.title}`} onClick=${()=>select(item)}><video src=${item.url} preload="metadata" muted playsinline/><strong>${item.title}</strong></button><${Button} icon="star" label=${`Favorite ${item.title}`} active=${favorites.includes(item.id)} onClick=${()=>favorite(item)}/></div>`):(tab==='saved'?results.filter(gif=>saved.includes(gif.id)):results).map(gif=>{const item=giphyItem(gif),preview=gif.images?.fixed_height?.mp4||item.url;return html`<div class=${`gs-card${currentId===item.id?' gs-selected':''}`} key=${gif.id}><button class="gs-preview" disabled=${!item.url} aria-label=${`Select ${gif.title||'GIF'}`} onClick=${()=>select(item)}><video src=${preview} muted autoplay loop playsinline preload="metadata"/><strong>${gif.title||'GIF'}</strong></button><${Button} icon="star" label=${saved.includes(gif.id)?'Remove from rotation':'Save to rotation'} active=${saved.includes(gif.id)} onClick=${()=>saveGiphy(gif)}/></div>`})}</div>
  </div>`;
}
registerWidget('gifstudio.player',Player);
