const {html,state,registerWidget,Icon,access,editing}=window.DashHub;
const data=()=>state.value.homelab||{};
const records=()=>state.value.homeassistant_entities?.[0]||{};
const haReady=()=>Boolean(state.value.homeassistant?.connected);
const sensor=id=>records()[id]||{};
const haSetup='Connect Home Assistant in Editor → Extensions. Check its address and token.';
const proxmoxSetup='Connect Proxmox VE in Editor → Extensions. Enter its address, token ID and secret, or choose another source in widget settings.';
const dockerSetup='Connect Docker in Editor → Extensions. Check the Docker host and socket access, or choose Proxmox in widget settings.';
const sensorSetup='Open the widget settings and select sensors from Home Assistant.';
const numeric=value=>value!==null&&value!==undefined&&value!==''&&Number.isFinite(Number(value))?Number(value):null;
const percentage=(used,total)=>numeric(used)!=null&&numeric(total)>0?100*Number(used)/Number(total):null;
const percent=value=>numeric(value)==null?'—':`${Math.round(Number(value))}%`;
const readable=value=>value==='sys_partition_normal'?'System partition normal':String(value||'').replace(/_/g,' ').replace(/^./,c=>c.toUpperCase());
const present=value=>value!==null&&value!==undefined&&value!==''&&!['unavailable','unknown'].includes(String(value).toLowerCase());
function bytes(value){
  const n=numeric(value);if(n===null)return '—';
  const units=['B','KiB','MiB','GiB','TiB'];const i=n===0?0:Math.min(4,Math.max(0,Math.floor(Math.log(n)/Math.log(1024))));
  return `${(n/1024**i).toLocaleString(undefined,{maximumFractionDigits:i>2?1:0})} ${units[i]}`;
}
function usedLabel(used,total){return numeric(used)===null?(numeric(total)===null?'—':`${bytes(total)} capacity`):`${bytes(used)} / ${bytes(total)}`}
function uptime(seconds){const n=numeric(seconds);if(n===null)return '—';const days=Math.floor(n/86400),hours=Math.floor(n%86400/3600),minutes=Math.floor(n%3600/60);return days?`${days}d ${hours}h`:hours?`${hours}h ${minutes}m`:`${minutes}m`}
function tone(status){return ['running','online','available','normal','healthy','sys_partition_normal'].includes(status)?'good':status==='unavailable'||status==='unknown'||!status?'neutral':['stopped','offline','error','degraded','crashed','critical','failing','unhealthy'].includes(status)?'bad':'warn'}
function Status({value}){return html`<span class="hl-status"><i class=${`hl-dot hl-${tone(value)}`}/>${present(value)?readable(value):'Unavailable'}</span>`}
function Header({title,icon,children}){return html`<header class="hl-header"><strong><${Icon} name=${icon} size=${20}/>${title}</strong><div>${children}</div></header>`}
function Bar({value}){const n=numeric(value);const width=n==null?0:Math.max(0,Math.min(100,n));return html`<div class="hl-bar" role="img" aria-label=${n==null?'Usage unavailable':`${Math.round(n)} percent used`}><i class=${`hl-${n==null?'neutral':n>=90?'bad':n>=75?'warn':'good'}`} style=${{width:`${width}%`}}/></div>`}
function Metric({label,icon,value,detail}){return html`<div class="hl-metric"><span><${Icon} name=${icon} size=${15}/>${label}</span><strong>${percent(value)}</strong><${Bar} value=${value}/><small>${detail}</small></div>`}
function Empty({text=proxmoxSetup}){
  const setup=/Editor|widget settings/i.test(text);
  return html`<div class="hl-empty"><${Icon} name="pulse" size=${24}/><span>${text}</span>${setup&&access?.value==='admin'&&!editing?.value&&html`<a href="/edit" onPointerDown=${e=>e.stopPropagation()} onClick=${e=>e.stopPropagation()}>Open editor</a>`}</div>`;
}
function Fresh({field}){const d=data();return d.errors?.includes(field)?html`<span class="hl-stale">${d.updated?.[field]?'Stale data':'Data unavailable'}</span>`:d.updated?.[field]?html`<span class="hl-update">${new Date(d.updated[field]*1000).toLocaleTimeString(undefined,{hour:'numeric',minute:'2-digit'})}</span>`:null}
function Host({w}){
  if(w.source==='ha')return html`<${SensorHost} w=${w}/>`;
  if(w.source==='system')return html`<${LocalHost} w=${w}/>`;
  const nodes=data().nodes||[],node=w.node?nodes.find(n=>n.name===w.node):nodes[0];return html`<div class="hl-tile"><${Header} title=${node?.name||'Proxmox host'} icon="computer"><${Fresh} field="nodes"/><//>${node?html`<div class="hl-host-state"><${Status} value=${node.status}/><span>Uptime ${uptime(node.uptime)}</span></div>${(w.show_cpu!==false||w.show_ram!==false)&&html`<div class="hl-host-metrics">
  ${w.show_cpu!==false&&html`<${Metric} label="CPU" icon="cpu" value=${node.cpu} detail=${node.cores==null?'':`${node.cores} logical cores`}/>`}
  ${w.show_ram!==false&&html`<${Metric} label="RAM" icon="memory" value=${percentage(node.ram,node.ram_total)} detail=${usedLabel(node.ram,node.ram_total)}/>`}
</div>`}
${w.show_root_disk!==false&&html`<div class="hl-disk-line"><span>Root disk</span><${Bar} value=${percentage(node.disk,node.disk_total)}/><strong>${percent(percentage(node.disk,node.disk_total))}</strong></div>`}
${w.show_cpu===false&&w.show_ram===false&&w.show_root_disk===false&&html`<${Empty} text="No resources selected"/>`}`:html`<${Empty} text=${w.node?'Selected node unavailable. Check the connection or select another node in widget settings.':data().proxmox_status==='ready'?'No Proxmox nodes found. Check token permissions.':proxmoxSetup}/>`}</div>` }
function LocalHost({w}){
  const machine=state.value.system||{};
  const memory=numeric(machine.ram_used)!=null&&numeric(machine.ram_total)!=null?`${machine.ram_used} / ${machine.ram_total} GiB`:'';
  return html`<div class="hl-tile">
    <${Header} title="DashHub machine" icon="computer"><//>
    ${machine.cpu==null?html`<${Empty} text="Waiting for DashHub system metrics."/>`:html`
      <div class="hl-host-state"><${Status} value="online"/><span>Uptime ${machine.uptime||'—'}</span></div>
      ${(w.show_cpu!==false||w.show_ram!==false)&&html`<div class="hl-host-metrics">
        ${w.show_cpu!==false&&html`<${Metric} label="CPU" icon="cpu" value=${machine.cpu} detail=${machine.cores==null?'':`${machine.cores} logical cores`}/>`}
        ${w.show_ram!==false&&html`<${Metric} label="RAM" icon="memory" value=${machine.ram} detail=${memory}/>`}
      </div>`}
      ${w.show_root_disk!==false&&html`<div class="hl-disk-line"><span>Root disk</span><${Bar} value=${machine.disk}/><strong>${percent(machine.disk)}</strong></div>`}
      ${w.show_cpu===false&&w.show_ram===false&&w.show_root_disk===false&&html`<${Empty} text="No resources selected. Check widget settings."/>`}
    `}
  </div>`;
}
function sensorPercent(id){
  const item=sensor(id),value=numeric(item.state);
  return value!=null&&value>=0&&value<=100&&(!item.unit||item.unit==='%')?value:null;
}
function sensorDetail(id){
  if(!id)return 'Select a sensor in widget settings';
  const item=sensor(id);
  return sensorPercent(id)==null?'Check the selected percentage sensor':item.name||id;
}
function SensorHost({w}){
  const metrics=[
    [w.show_cpu!==false,'CPU','cpu',w.cpu_sensor],
    [w.show_ram!==false,'RAM','memory',w.ram_sensor],
    [w.show_root_disk!==false,'Root disk','disk',w.disk_sensor],
  ].filter(([show])=>show);
  return html`<div class="hl-tile"><${Header} title=${w.resource_name||'Server resources'} icon="computer"><span>Home Assistant</span><//>${!haReady()?html`<${Empty} text=${haSetup}/>`:!metrics.length?html`<${Empty} text="No resources selected"/>`:!metrics.some(([, , , id])=>id)?html`<${Empty} text=${sensorSetup}/>`:html`<div class="hl-host-metrics" data-noswipe>${metrics.map(([,label,icon,id])=>html`<${Metric} key=${label} label=${label} icon=${icon} value=${sensorPercent(id)} detail=${sensorDetail(id)}/>`)}</div>`}</div>`;
}
function selection(w,key){
  return (w[key]||[]).map(value=>String(typeof value==='object'?value?.value??'':value)).filter(Boolean);
}
function visibleItems(w,key,items,id){
  if(w[`all_${key}`]!==false)return items;
  const ids=new Set(selection(w,key));
  return items.filter(item=>ids.has(String(id(item))));
}
function Storage({w}){
  if(w.source==='ha')return html`<${SensorStorage} w=${w}/>`;
  if(w.source==='system')return html`<${LocalStorage} w=${w}/>`;
  const all=data().storage||[];
  const ids=new Set(selection(w,'storage'));
  const items=w.all_storage!==false?all:all.filter(item=>ids.has(item.id)||ids.has(item.name));return html`<div class="hl-tile"><${Header} title="Server storage" icon="disk"><${Fresh} field="storage"/><//>${items.length?html`<div class="hl-storage-list" data-noswipe>${items.map(item=>html`<div class="hl-storage-row" key=${item.id||item.name}><div><strong>${item.name}</strong><small>${item.node?item.node+' · ':''}${item.kind||'Storage'} · ${present(item.status)?readable(item.status):'Unavailable'}</small></div><div><span>${usedLabel(item.disk,item.disk_total)}</span><${Bar} value=${percentage(item.disk,item.disk_total)}/></div><b>${percent(percentage(item.disk,item.disk_total))}</b></div>`)}</div>`:html`<${Empty} text=${data().proxmox_status!=='ready'?proxmoxSetup:w.all_storage===false?'No selected storage. Check widget settings.':'No storage found. Check Proxmox token permissions.'}/>`}</div>`}
function LocalStorage({w}){
  const disks=visibleItems(w,'system_storage',state.value.system?.disks||[],d=>d.name);
  return html`<div class="hl-tile">
    <${Header} title="DashHub machine storage" icon="disk"/>
    ${disks.length?html`<div class="hl-storage-list" data-noswipe>
      ${disks.map(d=>html`<div class="hl-storage-row" key=${d.name}>
        <div><strong>${d.name}</strong><small>${d.system?'System disk':'Mounted storage'}</small></div>
        <div><span>${d.used} / ${d.total} GiB</span><${Bar} value=${d.percent}/></div>
        <b>${percent(d.percent)}</b>
      </div>`)}
    </div>`:html`<${Empty} text=${w.all_system_storage===false?'No selected disks. Check widget settings.':'No mounted storage reported by DashHub.'}/>`}
  </div>`;
}
function SensorStorage({w}){
  const ids=selection(w,'entities');
  return html`<div class="hl-tile"><${Header} title="Server storage" icon="disk"><span>Home Assistant</span><//>${!haReady()?html`<${Empty} text=${haSetup}/>`:!ids.length?html`<${Empty} text=${sensorSetup}/>`:html`<div class="hl-storage-list" data-noswipe>${ids.map(id=>{const item=sensor(id);return html`<div class="hl-storage-row" key=${id}><div><strong>${item.name||id}</strong><small>${sensorPercent(id)!=null?'Storage usage':'Check the percentage sensor'}</small></div><${Bar} value=${sensorPercent(id)}/><b>${percent(sensorPercent(id))}</b></div>`})}</div>`}</div>`;
}
function GuestMetric({value,text}){return html`<div class="hl-guest-metric"><span>${text}</span><${Bar} value=${value}/></div>`}
function Guests({w}){
  if(w.source==='docker')return html`<${DockerGuests} w=${w}/>`;
  const all=data().guests||[];
  const list=visibleItems(w,'guests',all,g=>g.id);return html`<div class="hl-tile"><${Header} title="VMs & containers" icon="layers"><span>${list.filter(g=>g.status==='running').length}/${list.length} running</span><${Fresh} field="guests"/><//>${list.length?html`<div class="hl-guest-head"><span>Guest</span><span>CPU</span><span>RAM</span><span>Disk</span></div><div class="hl-guests" data-noswipe>${list.map(g=>html`<div class="hl-guest-row" key=${g.id}><div class="hl-guest-name"><strong>${g.name}</strong><small><i class=${`hl-dot hl-${tone(g.status)}`}/>${g.kind==='qemu'?'VM':'CT'} ${g.id} · ${g.node?g.node+' · ':''}${readable(g.status)}</small></div><${GuestMetric} value=${g.status==='running'?g.cpu:null} text=${g.status==='running'?percent(g.cpu):'—'}/><${GuestMetric} value=${percentage(g.ram,g.ram_total)} text=${usedLabel(g.ram,g.ram_total)}/><${GuestMetric} value=${percentage(g.disk,g.disk_total)} text=${usedLabel(g.disk,g.disk_total)}/></div>`)}</div>`:html`<${Empty} text=${data().proxmox_status!=='ready'?proxmoxSetup:w.all_guests===false?'No selected guests. Check widget settings.':'No virtual machines or containers found.'}/>`}</div>`}
function DockerGuests({w}){
  const docker=state.value.docker||{},list=visibleItems(w,'containers',docker.containers||[],c=>c.name);
  return html`<div class="hl-tile"><${Header} title="Docker containers" icon="layers"><span>${list.filter(c=>c.state==='running').length}/${list.length} running</span><//>${!docker.connected?html`<${Empty} text=${dockerSetup}/>`:!list.length?html`<${Empty} text=${w.all_containers===false?'No selected containers. Check widget settings.':'No Docker containers found.'}/>`:html`<div class="hl-guest-head"><span>Container</span><span>CPU</span><span>RAM</span><span>Health</span></div><div class="hl-guests" data-noswipe>${list.map(c=>html`<div class="hl-guest-row" key=${c.id}><div class="hl-guest-name"><strong>${c.name}</strong><small>${readable(c.state)}</small></div><${GuestMetric} value=${c.cpu} text=${percent(c.cpu)}/><${GuestMetric} value=${percentage(c.mem,c.mem_limit)} text=${usedLabel(c.mem,c.mem_limit)}/><${Status} value=${c.health||c.state}/></div>`)}</div>`} </div>`;
}
function selected(w){return selection(w,'entities')}
function find(ids,suffix){return records()[ids.find(id=>id.endsWith(suffix))]||{}}
function sensorText(sensor){return present(sensor.state)?`${sensor.state}${sensor.unit?` ${sensor.unit}`:''}`:'—'}
function groups(ids,part){const pattern=new RegExp(`_${part}_(\\d+)_`);return [...new Set(ids.map(id=>id.match(pattern)?.[1]).filter(Boolean))].sort((a,b)=>Number(a)-Number(b))}
function NAS({w}){
  if(!haReady())return html`<div class="hl-tile"><${Header} title=${w.resource_name||'NAS resources'} icon="disk"/><${Empty} text=${haSetup}/></div>`;
  if(w.mapping==='manual')return html`<${ManualNAS} w=${w}/>`;
  const ids=selected(w);
  if(!ids.length)return html`<div class="hl-tile"><${Header} title=${w.resource_name||'NAS resources'} icon="disk"/><${Empty} text=${sensorSetup}/></div>`;
  const cpu=find(ids,'_cpu_utilization_total'),ram=find(ids,'_memory_usage_real'),volumes=visibleItems(w,'volumes',groups(ids,'volume'),index=>index);if(!groups(ids,'volume').length&&!Object.keys(cpu).length&&!Object.keys(ram).length)return html`<${SensorList} w=${w} title="NAS resources" icon="disk"/>`;
  return html`<div class="hl-tile"><${Header} title=${w.resource_name||'NAS resources'} icon="disk"><span>Home Assistant</span><//>${(w.show_cpu!==false||w.show_ram!==false)&&html`<div class="hl-nas-mini">
  ${w.show_cpu!==false&&html`<span><${Icon} name="cpu" size=${17}/> CPU <b>${percent(cpu.state)}</b></span>`}
  ${w.show_ram!==false&&html`<span><${Icon} name="memory" size=${17}/> RAM <b>${percent(ram.state)}</b></span>`}
</div>`}${volumes.length?html`<div class="hl-nas-volumes" data-noswipe>${volumes.map(index=>{const base=`_volume_${index}_`,usage=find(ids,base+'volume_used'),used=find(ids,base+'used_space'),status=find(ids,base+'status'),temp=find(ids,base+'average_disk_temp');return html`<div class="hl-volume" key=${index}><div><strong>Volume ${index}</strong><${Status} value=${status.state}/></div><div><span>${present(used.state)?`${sensorText(used)} used`:'Usage unavailable'}${present(temp.state)?` · ${sensorText(temp)}`:''}</span><b>${percent(usage.state)}</b></div><${Bar} value=${usage.state}/></div>`})}</div>`:w.all_volumes!==false&&groups(ids,'volume').length?html`<${Empty} text="No matching volumes. Check widget settings."/>`:w.show_cpu===false&&w.show_ram===false?html`<${Empty} text="No resources selected. Check widget settings."/>`:null}</div>`}
function Drives({w}){
  if(!haReady())return html`<div class="hl-tile"><${Header} title=${w.resource_name||'Drive health'} icon="shield"/><${Empty} text=${haSetup}/></div>`;
  if(w.mapping==='manual')return html`<${ManualDrive} w=${w}/>`;
  const ids=selected(w),drives=groups(ids,'drive');
  if(ids.length&&!drives.length)return html`<${SensorList} w=${w} title="Drive health" icon="shield"/>`;
  return html`<div class="hl-tile"><${Header} title=${w.resource_name||'Drive health'} icon="shield"><span>${drives.length} drives</span><//><div class="hl-drives" data-noswipe>${drives.length?drives.map(index=>{const base=`_drive_${index}_`,status=find(ids,base+'status'),temp=find(ids,base+'temperature'),bad=find(ids,base+'exceeded_max_bad_sectors'),life=find(ids,base+'below_min_remaining_life');const alert=bad.state==='on'||life.state==='on',allClear=bad.state==='off'&&life.state==='off';return html`<div class="hl-drive" key=${index}><div><strong>Drive ${index}</strong><span>${sensorText(temp)}</span></div><div><${Status} value=${alert?'failing':status.state}/></div><small>${alert?'Drive warning':allClear?'No drive alerts':'Alerts unavailable'}</small></div>`}):html`<${Empty} text="Select Synology drive sensors in widget settings, or choose Custom sensor mapping."/>`}</div></div>`}
function SensorList({w,title,icon}){
  const ids=selected(w);
  return html`<div class="hl-tile"><${Header} title=${w.resource_name||title} icon=${icon}><span>Home Assistant</span><//><div class="hl-storage-list" data-noswipe>${ids.map(id=>{const item=sensor(id);return html`<div class="hl-storage-row hl-sensor-row" key=${id}><div><strong>${item.name||id}</strong><small>${present(item.state)?'Sensor':'Sensor unavailable'}</small></div><b>${sensorText(item)}</b></div>`})}</div></div>`;
}
function ManualNAS({w}){
  const cpu=sensor(w.cpu_sensor),ram=sensor(w.ram_sensor),usage=sensor(w.usage_sensor),used=sensor(w.used_sensor),status=sensor(w.status_sensor),temp=sensor(w.temperature_sensor);
  const hasVolume=w.usage_sensor||w.used_sensor||w.status_sensor||w.temperature_sensor;
  const hasCpu=w.show_cpu!==false&&w.cpu_sensor,hasRam=w.show_ram!==false&&w.ram_sensor;
  const chosen=[hasCpu&&w.cpu_sensor,hasRam&&w.ram_sensor,w.usage_sensor,w.used_sensor,w.status_sensor,w.temperature_sensor].filter(Boolean);
  const unavailable=chosen.filter(id=>!present(sensor(id).state));
  if(chosen.length===unavailable.length&&chosen.length)return html`<div class="hl-tile"><${Header} title=${w.resource_name||'NAS resources'} icon="disk"/><${Empty} text="Selected sensors unavailable. Check Home Assistant and the widget settings."/></div>`;
  return html`<div class="hl-tile"><${Header} title=${w.resource_name||'NAS resources'} icon="disk"><span>Home Assistant</span><//>${!hasCpu&&!hasRam&&!hasVolume?html`<${Empty} text=${sensorSetup}/>`:html`${(hasCpu||hasRam)&&html`<div class="hl-nas-mini">${hasCpu&&html`<span>CPU <b>${percent(sensorPercent(w.cpu_sensor))}</b></span>`}${hasRam&&html`<span>RAM <b>${percent(sensorPercent(w.ram_sensor))}</b></span>`}</div>`}${hasVolume&&html`<div class="hl-nas-volumes"><div class="hl-volume"><div><strong>${w.volume_name||usage.name||'Volume'}</strong>${w.status_sensor&&html`<${Status} value=${status.state}/>`}</div><div><span>${w.used_sensor?sensorText(used):''}${w.temperature_sensor?' · '+sensorText(temp):''}</span><b>${percent(sensorPercent(w.usage_sensor))}</b></div>${w.usage_sensor&&html`<${Bar} value=${sensorPercent(w.usage_sensor)}/>`}</div></div>`}`}</div>`;
}
function ManualDrive({w}){
  const status=sensor(w.status_sensor),temp=sensor(w.temperature_sensor),warning=sensor(w.warning_sensor);
  const alert=warning.state==='on',clear=warning.state==='off';
  const chosen=[w.status_sensor,w.temperature_sensor,w.warning_sensor].filter(Boolean);
  if(chosen.length&&!chosen.some(id=>present(sensor(id).state)))return html`<div class="hl-tile"><${Header} title=${w.resource_name||'Drive health'} icon="shield"/><${Empty} text="Selected sensors unavailable. Check Home Assistant and the widget settings."/></div>`;
  return html`<div class="hl-tile"><${Header} title=${w.resource_name||'Drive health'} icon="shield"><span>Home Assistant</span><//>${!w.status_sensor&&!w.temperature_sensor&&!w.warning_sensor?html`<${Empty} text=${sensorSetup}/>`:html`<div class="hl-drives"><div class="hl-drive"><div><strong>${w.resource_name||status.name||temp.name||'Drive'}</strong><span>${sensorText(temp)}</span></div><${Status} value=${alert?'failing':status.state||(clear?'normal':'unknown')}/>${w.warning_sensor&&html`<small>${alert?'Drive warning':clear?'No drive alerts':'Warning sensor unavailable'}</small>`}</div></div>`}</div>`;
}
registerWidget('homelab.host',Host);
registerWidget('homelab.storage',Storage);
registerWidget('homelab.guests',Guests);
registerWidget('homelab.nas',NAS);
registerWidget('homelab.drives',Drives);
