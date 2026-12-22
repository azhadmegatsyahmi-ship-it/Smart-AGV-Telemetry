// Contract 1 + fleet state + Contract 2, all in ONE node.
// Keep false until the group agrees to the snapshot interval and Supabase is configured.
const ENABLE_DATABASE = false;
// Enable after running charging.sql and confirming the simulator's fixed bay assignments.
const ENABLE_CHARGING = false;
const SNAPSHOT_INTERVAL_MS = 60000;
const p=msg.payload, now=Date.now(), iso=t=>new Date(t).toISOString();
const s=context.get('compactFleet')||{agv:{},dispatch:{},bays:{},events:[],history:{},obstacles:{},last:0};
const emit=(id,type,detail,time=now)=>{s.events.unshift({id,type,detail,ts:iso(time)});s.events=s.events.slice(0,60);};
const fail=r=>{node.status({fill:'yellow',shape:'ring',text:r});return null;};
const num=x=>typeof x==='number'&&Number.isFinite(x);
const bit=x=>x===0||x===1;
const fresh=x=>x&&now-x.ms<=10000&&x.ms<=now+5000;
const task=['Idle','Driving','Transport','Lifting','Charging'];
let outgoing=null;

// The simulator pairs bay NN with AGV-NN. PLC messages carry no vehicle ID.
// Wait for a full observed cycle so incomplete charges cannot count in the KPI.
function recordCharge(previous, bay) {
  const number = bay.id.slice(5);
  if (!/^(0[1-9]|1[01])$/.test(number)) return;
  const agvId = 'AGV-' + number;
  const sessions = s.charges || (s.charges = {});
  let session = sessions[bay.id];

  // A first sample or a missed PLC heartbeat cannot establish an edge.
  if (!previous || bay.ms - previous.ms > 75000 || !fresh(bay) || msg.retain) {
    if (session) emit(bay.id, 'Charge incomplete', 'PLC observation gap', bay.ms);
    delete sessions[bay.id];
    return;
  }

  const reading = s.agv[agvId];
  const ageMs = reading ? bay.ms - reading.ms : Infinity;
  const soc = ageMs >= 0 && ageMs <= 10000 ? reading.soc : null;
  if (!previous.request && bay.request && !previous.relay) {
    session = { requestTime: bay.ts, requestSoc: soc, startTime: null };
    sessions[bay.id] = session;
  }
  if (!session) return;

  if (!previous.relay && bay.relay && bay.request) {
    session.startTime = bay.ts;
    session.startSoc = soc;
    const detail = soc === null ? 'Battery unavailable' : soc + '% at relay ON';
    emit(agvId, soc !== null && soc < 15 ? 'Charge below 15%' : 'Charge start SoC', detail, bay.ms);
  }

  if (!bay.request && !bay.relay && !session.startTime) {
    delete sessions[bay.id];
    return;
  }
  if (!previous.relay || bay.relay || !session.startTime) return;
  delete sessions[bay.id];

  if (session.requestSoc === null || soc === null) {
    emit(bay.id, 'Charge incomplete', 'Missing fresh request or end battery reading', bay.ms);
    return;
  }
  if (!ENABLE_DATABASE) return;

  outgoing = {
    kind: 'charging',
    params: [agvId, bay.id, session.requestTime, session.startTime, bay.ts,
             session.requestSoc, session.startSoc, soc],
    query: `INSERT INTO public.fact_charging_events
      (agv_id, dock_id, dock_request_time, charge_start_time, charge_end_time,
       soc_at_dock_request, soc_at_charge_start, soc_at_charge_end)
      VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
      ON CONFLICT (dock_id, dock_request_time) DO NOTHING
      RETURNING charge_id, agv_id, dock_id, soc_at_charge_start`
  };
}

if(!p||p.v!==1||typeof p.station_id!=='string'||typeof p.ts!=='string')return fail('Invalid contract');
const ms=Date.parse(p.ts);
if(!Number.isFinite(ms)||ms>now+5000)return fail('Invalid source timestamp');
if(msg.topic!=='uniklmfi/mb-a/'+p.station_id+'/data')return fail('Topic / station mismatch');
if(/^arduino-agv-\d{2,}$/.test(p.station_id)){
 const id='AGV-'+p.station_id.slice(12);
 if(p.agv_id!==id||!num(p.battery_soc)||p.battery_soc<0||p.battery_soc>100||!num(p.obstacle_dist_mm)||p.obstacle_dist_mm<0)return fail('Invalid AGV telemetry');
 const old=s.agv[id];
 if(old&&ms<=old.ms)return null;
 const data={id,ms,ts:p.ts,soc:p.battery_soc,dist:p.obstacle_dist_mm,received:now};
 s.agv[id]=data;
 const hist=s.history[id]||[];
 if(!hist.length||ms-hist[hist.length-1].ms>=2000)hist.push({ms,soc:data.soc});
 s.history[id]=hist.slice(-16);
 if(fresh(data)){
   if(!old||!fresh(old)||(old.soc>=20&&data.soc<20)){
     if(data.soc<20)emit(id,'Low battery','SoC '+data.soc+'%');
   }else if(old.soc<20&&data.soc>=20) emit(id,'Battery recovered','SoC '+data.soc+'%');
   let o=s.obstacles[id];
   if(o&&ms-o.last>10000){delete s.obstacles[id];o=null;emit(id,'Observation gap','Obstacle duration not confirmed');}
   if(data.dist<500){
      if(!o){o={start:ms,last:ms,confirmed:false,record:null};s.obstacles[id]=o;emit(id,'Obstacle near',data.dist+' mm',ms);}
      o.last=ms;
      if(!o.confirmed&&ms-o.start>5000){
        o.confirmed=true;
        const d=s.dispatch[id];
        if(fresh(d))o.record=[iso(now),id,data.soc,data.dist,d.x,d.y,d.task];
        emit(id,'Obstacle event','Distance below 500 mm for >5 s',ms);
      }
   }else if(o){
      if(o.confirmed){
         const duration=Math.floor((ms-o.start)/1000);
         emit(id,'Obstacle cleared',duration+' s observed',ms);
         if(ENABLE_DATABASE&&o.record){
            outgoing={kind:'obstacle',params:o.record.concat([iso(o.start),duration]),query:'WITH t AS (INSERT INTO fact_telemetry (recorded_at, agv_id, battery_soc, obstacle_dist_mm, pos_x, pos_y, task_status) VALUES ($1,$2,$3,$4,$5,$6,$7) RETURNING log_id, agv_id) INSERT INTO fact_obstacle_events (telemetry_log_id,agv_id,event_time,duration_seconds) SELECT log_id,agv_id,$8,$9 FROM t RETURNING event_id;'};
         }else if(ENABLE_DATABASE&&!o.record)emit(id,'Event not stored','No fresh dispatcher data at confirmation');
      }
      delete s.obstacles[id];
   }
 }else delete s.obstacles[id];
}else if(p.station_id==='dispatcher-1'){
 if(typeof p.agv_id!=='string'||!/^AGV-\d{2,}$/.test(p.agv_id)||!num(p.pos_x)||!num(p.pos_y)||!task.includes(p.task_status))return fail('Invalid dispatcher');
 const old=s.dispatch[p.agv_id];
 if(old&&ms<=old.ms)return null;
 s.dispatch[p.agv_id]={id:p.agv_id,ms,ts:p.ts,x:p.pos_x,y:p.pos_y,task:p.task_status,received:now};
}else if(/^plc-bay-\d{2,}$/.test(p.station_id)){
 if(!bit(p.dock_request)||!bit(p.bay_door_open)||!bit(p.charging_relay))return fail('Invalid PLC state');
 const id='DOCK-'+p.station_id.slice(8),old=s.bays[id];
 if(old&&ms<=old.ms)return null;
 const bay={id,ms,ts:p.ts,request:p.dock_request,door:p.bay_door_open,relay:p.charging_relay,received:now,started:null};
 if(bay.relay===1&&old&&old.relay===1)bay.started=old.started;
 if(old&&now-ms<=75000){
   if(old.request!==bay.request)emit(id,bay.request?'Dock request':'Dock request cleared','PLC request signal',ms);
   if(old.relay!==bay.relay){
     if(bay.relay)bay.started=ms;
     emit(id,bay.relay?'Charging started':'Charging ended','PLC relay transition',ms);
   }
 }
 if (ENABLE_CHARGING) recordCharge(old, bay);
 else if (s.charges) delete s.charges[id];
 s.bays[id]=bay;
}else return fail('Unknown station');
s.last=now;
context.set('compactFleet',s);
node.status({fill:'green',shape:'dot',text:Object.keys(s.agv).length+' AGVs · '+Object.keys(s.bays).length+' bays'});
const fleet=Object.keys(s.agv).sort((a,b)=>a.localeCompare(b,undefined,{numeric:true})).map(id=>{
 const a=s.agv[id],d=s.dispatch[id]||{};
 return {...a,x:d.x??null,y:d.y??null,task:d.task||null,dispatchMs:d.ms||null,history:s.history[id]||[]};
});
const dbMessages=[];
if(outgoing)dbMessages.push(outgoing);
if(ENABLE_DATABASE){
 const due=context.get('compactDue')||{};
 // Only when a fresh telemetry message arrives; no background inject or timer.
 if(p.agv_id&&s.agv[p.agv_id]&&s.dispatch[p.agv_id]){
   const id=p.agv_id,a=s.agv[id],d=s.dispatch[id];
   if(fresh(a)&&fresh(d)&&(!due[id]||now>=due[id])){
      dbMessages.push({kind:'telemetry',query:'INSERT INTO fact_telemetry (recorded_at, agv_id, battery_soc, obstacle_dist_mm, pos_x, pos_y, task_status) VALUES ($1,$2,$3,$4,$5,$6,$7) RETURNING log_id, agv_id;',params:[iso(now),id,a.soc,a.dist,d.x,d.y,d.task]});
      due[id]=now+SNAPSHOT_INTERVAL_MS;context.set('compactDue',due);
   }
 }
}
const msgUI={payload:{fleet,bays:Object.values(s.bays).sort((a,b)=>a.id.localeCompare(b.id,undefined,{numeric:true})),events:s.events,last:s.last,expected:11,db:{state:ENABLE_DATABASE?'Enabled (check PostgreSQL)':'Disabled'},auto:ENABLE_DATABASE}};
return [msgUI,dbMessages.length?dbMessages:null];
