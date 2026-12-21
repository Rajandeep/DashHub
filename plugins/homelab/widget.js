const {html,state,registerWidget,Icon}=window.DashHub;
const data=()=>state.value.homelab||{};
const records=()=>state.value.homeassistant_entities?.[0]||{};
const numeric=value=>value!==null&&value!==undefined&&value!==''&&Number.isFinite(Number(value))?Number(value):null;
const percentage=(used,total)=>numeric(used)!=null&&numeric(total)>0?100*Number(used)/Number(total):null;
const percent=value=>numeric(value)==null?'—':`${Math.round(Number(value))}%`;
const readable=value=>value==='sys_partition_normal'?'System partition normal':String(value||'').replace(/_/g,' ').replace(/^./,c=>c.toUpperCase());
const present=value=>value!==null&&value!==undefined&&value!==''&&!['unavailable','unknown'].includes(String(value).toLowerCase());
function bytes(value){
  const n=numeric(value);if(n===null)return '—';
  const units=['B','KiB','MiB','GiB','TiB'];const i=n===0?0:Math.min(4,Math.max(0,Math.floor(Math.log(n)/Math.log(1024))));
  return `${(n/1024**i).toLocaleString('en-US',{maximumFractionDigits:i>2?1:0})} ${units[i]}`;
}
function usedLabel(used,total){return numeric(used)===null?(numeric(total)===null?'—':`${bytes(total)} capacity`):`${bytes(used)} / ${bytes(total)}`}
function uptime(seconds){const n=numeric(seconds);if(n===null)return '—';const days=Math.floor(n/86400),hours=Math.floor(n%86400/3600),minutes=Math.floor(n%3600/60);return days?`${days}d ${hours}h`:hours?`${hours}h ${minutes}m`:`${minutes}m`}
function tone(status){return ['running','online','available','normal','sys_partition_normal'].includes(status)?'good':status==='unavailable'||status==='unknown'||!status?'neutral':['stopped','offline','error','degraded','crashed','critical','failing','unhealthy'].includes(status)?'bad':'warn'}
function Status({value}){return html`<span class="hl-status"><i class=${`hl-dot hl-${tone(value)}`}/>${present(value)?readable(value):'Unavailable'}</span>`}
function Header({title,icon,children}){return html`<header class="hl-header"><strong><${Icon} name=${icon} size=${20}/>${title}</strong><div>${children}</div></header>`}
function Bar({value}){const n=numeric(value);const width=n==null?0:Math.max(0,Math.min(100,n));return html`<div class="hl-bar" role="img" aria-label=${n==null?'Usage unavailable':`${Math.round(n)} percent used`}><i class=${`hl-${n==null?'neutral':n>=90?'bad':n>=75?'warn':'good'}`} style=${{width:`${width}%`}}/></div>`}
function Metric({label,icon,value,detail}){return html`<div class="hl-metric"><span><${Icon} name=${icon} size=${15}/>${label}</span><strong>${percent(value)}</strong><${Bar} value=${value}/><small>${detail}</small></div>`}
function Empty({text='Waiting for Proxmox data'}){return html`<div class="hl-empty"><${Icon} name="pulse" size=${24}/>${text}</div>`}
function Fresh({field}){const d=data();return d.errors?.includes(field)?html`<span class="hl-stale">${d.updated?.[field]?'Stale data':'Data unavailable'}</span>`:d.updated?.[field]?html`<span class="hl-update">${new Date(d.updated[field]*1000).toLocaleTimeString('en-US',{hour:'numeric',minute:'2-digit'})}</span>`:null}
function Host({w}){const node=data().nodes?.[0];return html`<div class="hl-tile"><${Header} title=${node?.name||'Proxmox host'} icon="computer"><${Fresh} field="nodes"/><//>${node?html`<div class="hl-host-state"><${Status} value=${node.status}/><span>Uptime ${uptime(node.uptime)}</span></div>${(w.show_cpu!==false||w.show_ram!==false)&&html`<div class="hl-host-metrics">
  ${w.show_cpu!==false&&html`<${Metric} label="CPU" icon="cpu" value=${node.cpu} detail=${node.cores==null?'':`${node.cores} logical cores`}/>`}
  ${w.show_ram!==false&&html`<${Metric} label="RAM" icon="memory" value=${percentage(node.ram,node.ram_total)} detail=${usedLabel(node.ram,node.ram_total)}/>`}
</div>`}
${w.show_root_disk!==false&&html`<div class="hl-disk-line"><span>Root disk</span><${Bar} value=${percentage(node.disk,node.disk_total)}/><strong>${percent(percentage(node.disk,node.disk_total))}</strong></div>`}
${w.show_cpu===false&&w.show_ram===false&&w.show_root_disk===false&&html`<${Empty} text="No resources selected"/>`}`:html`<${Empty}/>`}</div>`}
function selection(w,key){
  return (w[key]||[]).map(value=>String(typeof value==='object'?value?.value??'':value)).filter(Boolean);
}
function visibleItems(w,key,items,id){
  if(w[`all_${key}`]!==false)return items;
  const ids=new Set(selection(w,key));
  return items.filter(item=>ids.has(String(id(item))));
}
function Storage({w}){
  const all=data().storage||[];
  const items=visibleItems(w,'storage',all,item=>item.name);return html`<div class="hl-tile"><${Header} title="Server storage" icon="disk"><${Fresh} field="storage"/><//>${items.length?html`<div class="hl-storage-list" data-noswipe>${items.map(item=>html`<div class="hl-storage-row" key=${item.name}><div><strong>${item.name}</strong><small>${item.kind||'Storage'} · ${present(item.status)?readable(item.status):'Unavailable'}</small></div><div><span>${usedLabel(item.disk,item.disk_total)}</span><${Bar} value=${percentage(item.disk,item.disk_total)}/></div><b>${percent(percentage(item.disk,item.disk_total))}</b></div>`)}</div>`:html`<${Empty} text=${w.all_storage===false?'No selected storage available':undefined}/>`}</div>`}
function GuestMetric({value,text}){return html`<div class="hl-guest-metric"><span>${text}</span><${Bar} value=${value}/></div>`}
function Guests({w}){
  const all=data().guests||[];
  const list=visibleItems(w,'guests',all,g=>g.id);return html`<div class="hl-tile"><${Header} title="VMs & containers" icon="layers"><span>${list.filter(g=>g.status==='running').length}/${list.length} running</span><${Fresh} field="guests"/><//>${list.length?html`<div class="hl-guest-head"><span>Guest</span><span>CPU</span><span>RAM</span><span>Disk</span></div><div class="hl-guests" data-noswipe>${list.map(g=>html`<div class="hl-guest-row" key=${g.id}><div class="hl-guest-name"><strong>${g.name}</strong><small><i class=${`hl-dot hl-${tone(g.status)}`}/>${g.kind==='qemu'?'VM':'CT'} ${g.id} · ${readable(g.status)}</small></div><${GuestMetric} value=${g.status==='running'?g.cpu:null} text=${g.status==='running'?percent(g.cpu):'—'}/><${GuestMetric} value=${percentage(g.ram,g.ram_total)} text=${usedLabel(g.ram,g.ram_total)}/><${GuestMetric} value=${percentage(g.disk,g.disk_total)} text=${usedLabel(g.disk,g.disk_total)}/></div>`)}</div>`:html`<${Empty} text=${w.all_guests===false?'No selected guests available':undefined}/>`}</div>`}
function selected(w){return selection(w,'entities')}
function find(ids,suffix){return records()[ids.find(id=>id.endsWith(suffix))]||{}}
function sensorText(sensor){return present(sensor.state)?`${sensor.state}${sensor.unit?` ${sensor.unit}`:''}`:'—'}
function groups(ids,part){const pattern=new RegExp(`_${part}_(\\d+)_`);return [...new Set(ids.map(id=>id.match(pattern)?.[1]).filter(Boolean))].sort((a,b)=>Number(a)-Number(b))}
function NAS({w}){const ids=selected(w),cpu=find(ids,'_cpu_utilization_total'),ram=find(ids,'_memory_usage_real'),volumes=visibleItems(w,'volumes',groups(ids,'volume'),index=>index);return html`<div class="hl-tile"><${Header} title="Synology NAS" icon="disk"><span>Home Assistant</span><//>${(w.show_cpu!==false||w.show_ram!==false)&&html`<div class="hl-nas-mini">
  ${w.show_cpu!==false&&html`<span><${Icon} name="cpu" size=${17}/> CPU <b>${percent(cpu.state)}</b></span>`}
  ${w.show_ram!==false&&html`<span><${Icon} name="memory" size=${17}/> RAM <b>${percent(ram.state)}</b></span>`}
</div>`}${volumes.length?html`<div class="hl-nas-volumes" data-noswipe>${volumes.map(index=>{const base=`_volume_${index}_`,usage=find(ids,base+'volume_used'),used=find(ids,base+'used_space'),status=find(ids,base+'status'),temp=find(ids,base+'average_disk_temp');return html`<div class="hl-volume" key=${index}><div><strong>Volume ${index}</strong><${Status} value=${status.state}/></div><div><span>${present(used.state)?`${sensorText(used)} used`:'Usage unavailable'}${present(temp.state)?` · ${sensorText(temp)}`:''}</span><b>${percent(usage.state)}</b></div><${Bar} value=${usage.state}/></div>`})}</div>`:w.all_volumes!==false?html`<${Empty} text="Select Synology sensors in widget settings"/>`:w.show_cpu===false&&w.show_ram===false?html`<${Empty} text="No resources selected"/>`:null}</div>`}
function Drives({w}){const ids=selected(w),drives=groups(ids,'drive');return html`<div class="hl-tile"><${Header} title="Synology drives" icon="shield"><span>${drives.length} drives</span><//><div class="hl-drives" data-noswipe>${drives.length?drives.map(index=>{const base=`_drive_${index}_`,status=find(ids,base+'status'),temp=find(ids,base+'temperature'),bad=find(ids,base+'exceeded_max_bad_sectors'),life=find(ids,base+'below_min_remaining_life');const alert=bad.state==='on'||life.state==='on',allClear=bad.state==='off'&&life.state==='off';return html`<div class="hl-drive" key=${index}><div><strong>Drive ${index}</strong><span>${sensorText(temp)}</span></div><div><${Status} value=${alert?'Alert':status.state}/></div><small>${alert?'Drive warning':allClear?'No drive alerts':'Alerts unavailable'}</small></div>`}):html`<${Empty} text="Select drive sensors in widget settings"/>`}</div></div>`}
registerWidget('homelab.host',Host);
registerWidget('homelab.storage',Storage);
registerWidget('homelab.guests',Guests);
registerWidget('homelab.nas',NAS);
registerWidget('homelab.drives',Drives);
