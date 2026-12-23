import { useEffect, useRef, useState, type ReactNode } from 'react';
import { Button, Input, Field } from '@fluentui/react-components';
import { useTranslation } from '../i18n/LanguageProvider';
import type { StationPresentation } from './client';
import { readSimulationServo, sendSimulationServo, commandSimulationDrive, commandManualDevDrive, readManualDevServo, sendManualDevServo, type SimulationServoReport, type ManualDevServoReport, type SimulationDriveAction } from './transport';

const axes = [
  {name:'X', positive:['ArrowUp','↑'], negative:['ArrowDown','↓']},
  {name:'Y', positive:['ArrowRight','→'], negative:['ArrowLeft','←']},
  {name:'Z', positive:['PageUp','PgUp'], negative:['PageDown','PgDn']},
  {name:'RX', positive:['KeyE','E'], negative:['KeyQ','Q']},
  {name:'RY', positive:['KeyF','F'], negative:['KeyR','R']},
  {name:'RZ', positive:['KeyG','G'], negative:['KeyT','T']},
] as const;
const keys = new Set<string>(axes.flatMap(axis=>[axis.positive[0],axis.negative[0]]));

/** Shared key legend. No event handlers or hardware access. */
export function NeroManualKeyMap({heldKey=null}:{heldKey?:string|null}) {
  const {t}=useTranslation();
  return <table className="nero-manual-keys">
        <thead><tr><th scope="col">{t('Axis')}</th><th scope="col">−</th><th scope="col">+</th></tr></thead>
        <tbody>{axes.map(axis=><tr key={axis.name}><th scope="row">{axis.name}</th>
          {[axis.negative,axis.positive].map(([code,label])=><td key={code}>
            <kbd data-input-key={code} data-held={heldKey===code}>{label}</kbd>
          </td>)}
        </tr>)}</tbody>
      </table>;
}

/** Shared keyboard input. Core owns DEV admission and drive state. */
export function NeroSimulationContent({station, active, children, physicalDev=false, physicalSummary}: {
  station: StationPresentation; active: boolean; children: ReactNode; physicalDev?:boolean; physicalSummary?:ReactNode
}) {
  const {t}=useTranslation();
  const instance = station.report.instanceId;
  const manualDevOrigin = window.location.origin === 'http://127.0.0.1:18493';
  const allowed = active && physicalDev === manualDevOrigin && !station.accountBusy && station.identity.role === 'operator'
    && station.report.coreConnection === 'CONNECTED' && station.report.state === 'NO_ACTIVE_SESSION';
  const [capability,setCapability] = useState<SimulationServoReport | ManualDevServoReport | null>(null);
  const [pendingDrive,setPendingDrive] = useState<SimulationDriveAction|null>(null);
  const busy = pendingDrive !== null;
  const canInterrupt = physicalDev && pendingDrive === 'ENABLE';
  const requestId = useRef(0);
  const [linear,setLinear] = useState('5');
  const [angular,setAngular] = useState('2');
  const [notice,setNotice] = useState('');
  const [heldKey,setHeldKey] = useState<string|null>(null);
  const [focused,setFocused] = useState(false);
  const surface = useRef<HTMLDivElement>(null);
  // Every DEV input returns a verified report. A GET started before the
  // command must not replace it with an intermediate gate acknowledgement.
  const inputRevision = useRef(0);
  const input = useRef<{key:string|null; timer:number|null; pending:boolean; zero:boolean; stopped:boolean}>({key:null,timer:null,pending:false,zero:false,stopped:true});
  useEffect(() => {
    if (!allowed || busy) return;
    let live = true, pending = false;
    async function refresh() {
      if (!live || pending || (physicalDev && (input.current.pending || input.current.key!==null))) return;
      const revision=inputRevision.current;
      pending=true;
      try {
        const result=await (physicalDev ? readManualDevServo() : readSimulationServo());
        if (live && revision===inputRevision.current) setCapability(result.status==='AVAILABLE' && (result.report.available || physicalDev && result.report.drive!==null) && result.report.instanceId===instance ? result.report : null);
      } finally {pending=false;}
    }
    void refresh();
    const timer=window.setInterval(()=>{void refresh();},500);
    return () => {live=false;window.clearInterval(timer);};
  },[allowed,instance,busy,physicalDev]);
  const ready = allowed && capability?.instanceId === instance && capability.available;
  const drive = capability?.drive ?? null;
  const movementReady = ready && !busy && (physicalDev || drive===null || drive.gateAcknowledged===true && drive.enabled.every(v=>v===true));
  const needsGate = useRef(false);
  const holdOnPress = useRef(false);
  async function driveCommand(action:SimulationDriveAction) {
    if (!allowed || (busy && !(canInterrupt && action==='HOLD')) || drive===null || !capability) return;
    needsGate.current=false;
    const id = ++requestId.current;
    const holdRequested = action==='HOLD';
    if (holdRequested) {
      // Cancel input synchronously so blur/cleanup cannot race HOLD with a zero POST.
      const state=input.current;
      state.stopped=true;
      state.key=null;
      state.zero=false;
      if (state.timer!==null) window.clearInterval(state.timer);
      state.timer=null;
      setHeldKey(null);
    }
    setPendingDrive(action);setNotice('');
    const result=await (physicalDev ? commandManualDevDrive : commandSimulationDrive)(instance,action);
    if (id !== requestId.current) return;
    if (result.status==='AVAILABLE' && result.report.instanceId===instance) {
      needsGate.current=physicalDev && action==='ENABLE' && result.report.drive?.gateAcknowledged===false;
      setCapability(result.report);
      setNotice(action==='HOLD' ? 'HOLD requested; check feedback. Not a safety-rated stop.' : '');
    } else {
      if (holdRequested) void (physicalDev ? sendManualDevServo : sendSimulationServo)(instance,null,Number(linear),Number(angular));
      setCapability({...capability!,drive:{enabled:Array(7).fill(null),gateAcknowledged:null}});
      setNotice(physicalDev ? 'Drive command outcome unknown — do not repeat ENABLE; review the station.' : 'Drive command outcome unknown — check feedback.');
    }
    setPendingDrive(null);
  }
  async function focusInput() {
    if (!physicalDev && drive !== null) {
      // Acknowledge neutral through the existing simulation input contract.
      const result = await sendSimulationServo(instance, null, Number(linear), Number(angular));
      if (result.status !== 'AVAILABLE' || result.report.instanceId !== instance) return;
    }
    surface.current?.focus();
  }
  const speedValid = Number(linear)>=1 && Number(linear)<=5 && Number(angular)>=1 && Number(angular)<=2;
  useEffect(() => {
    if (!movementReady || !speedValid) return;
    const state = input.current;
    state.stopped=false;
    const send = (key:string|null) => {
      if (state.pending) {if (key===null) state.zero=true; return;}
      if (key!==null && (state.stopped || state.key!==key || document.hidden || !surface.current?.contains(document.activeElement))) return;
      state.pending=true;
      if (physicalDev) inputRevision.current++;
      const generation=requestId.current;
      const gateOnly=physicalDev && key!==null && needsGate.current;
      const resultPromise=physicalDev
        ? sendManualDevServo(instance,key,Number(linear),Number(angular),gateOnly)
        : sendSimulationServo(instance,key,Number(linear),Number(angular));
      void resultPromise.then(result => {
        if (generation!==requestId.current) return;
        if (result.status!=='AVAILABLE' || !result.report.available || result.report.instanceId!==instance
            || (gateOnly && result.report.drive?.gateAcknowledged!==true)) {
          if (result.status==='MOTION_SUPERSEDED_BY_HOLD') {
            // Preserve HOLD outcome, including any error reported by the drive request.
            const localHold = state.stopped;
            stop(false);
            state.zero=false;
            state.stopped=true;
            if (!localHold) setNotice('Motion input discarded during HOLD. Check drive feedback.');
            return;
          }
          stop(key !== null);
          state.stopped=true;
          setNotice('Input unavailable — release the key and refocus.');
          return;
        }
        if (gateOnly) {
          needsGate.current=false;
          setCapability(result.report);
        }
      }).finally(() => {
        state.pending=false;
        if (state.zero) {state.zero=false;send(null);}
      });
    };
    function stop(requestZero=true) {
      const wasMoving=state.key!==null;
      state.key=null;setHeldKey(null);
      if (state.timer!==null) {window.clearInterval(state.timer);state.timer=null;}
      if (requestZero && wasMoving) send(null);
    }
    function down(event:KeyboardEvent) {
      if (event.ctrlKey || event.altKey || event.metaKey || event.shiftKey || !keys.has(event.code) || event.target!==surface.current) return;
      event.preventDefault();
      if (event.repeat || state.key!==null || state.pending || state.zero || document.hidden) return;
      state.stopped=false;state.key=event.code;setHeldKey(event.code);setNotice('');
      send(event.code);
      state.timer=window.setInterval(()=>{if (state.key!==null) send(state.key);},50);
    }
    function up(event:KeyboardEvent) {
      if (state.key!==event.code) return;
      event.preventDefault();stop();
    }
    const loseFocus=()=>stop();
    const visibility=()=>{if(document.hidden)stop();};
    const element=surface.current;
    element?.addEventListener('keydown',down);
    window.addEventListener('keyup',up);
    element?.addEventListener('blur',loseFocus);
    window.addEventListener('blur',loseFocus);
    window.addEventListener('pagehide',loseFocus);
    document.addEventListener('visibilitychange',visibility);
    return ()=>{
      state.stopped=true;stop();element?.removeEventListener('keydown',down);
      window.removeEventListener('keyup',up);element?.removeEventListener('blur',loseFocus);
      window.removeEventListener('blur',loseFocus);window.removeEventListener('pagehide',loseFocus);
      document.removeEventListener('visibilitychange',visibility);
    };
  },[movementReady,speedValid,instance,linear,angular,physicalDev]);
  if (!ready && !(allowed && physicalDev && drive!==null)) return <>{children}</>;
  const title=physicalDev?'NERO MANUAL — physical DEV':'NERO MANUAL — simulation';
  const keyLabel=physicalDev
    ? drive===null ? 'Hold a motion key — disconnected DEV' : 'Hold a motion key — MANUAL'
    : 'Hold a motion key in simulation';
  return <section className="nero-manual-panel" aria-label={t(title)}>
    <h2>{t(title)}</h2>
    {(!physicalDev || drive===null) && <p>{t(physicalDev
      ? 'Servo input connected. Physical execution is disconnected; no robot motion.'
      : 'Mock robot only. Physical drives are not connected to this control path.')}</p>}
    {physicalDev&&physicalSummary}
    {physicalDev && drive===null && <p>{t('Drive controls unavailable — physical commissioning pending.')}</p>}
    {(drive!==null || physicalDev) && <div>
      {drive!==null && <>
      <p data-testid="simulation-drives">{t('Vendor drive feedback')}: {drive.enabled.map((v,i)=>'J'+(i+1)+': '+t(v===true?'ON':v===false?'OFF':'Unknown')).join(' · ')}</p>
      <p data-testid="simulation-gate">{t('Last vendor gate acknowledgement')}: {t(drive.gateAcknowledged===true?'Open':drive.gateAcknowledged===false?'Closed':'Unknown')}</p>
      </>}
      <div style={{display:'flex',gap:8,flexWrap:'wrap'}}>
        <Button appearance="primary" disabled={busy || drive===null || drive.gateAcknowledged!==false || !drive.enabled.every(v=>v===false)} onClick={()=>{void driveCommand('ENABLE');}}>ENABLE</Button>
        <Button disabled={(busy && !canInterrupt) || drive===null} onPointerDown={event=>{
          holdOnPress.current=event.button===0 && event.isPrimary && input.current.key!==null;
          if (holdOnPress.current) void driveCommand('HOLD');
        }}
        onClick={event=>{
          if (!holdOnPress.current || event.detail===0) void driveCommand('HOLD');
          holdOnPress.current=false;
        }}>HOLD</Button>
        <Button disabled={busy || drive===null} onClick={()=>{void driveCommand('DISABLE');}}>DISABLE</Button>
      </div>
    </div>}
    <div className="nero-manual-speeds">
      <Field label={t('Linear speed (mm/s)')}><Input type="number" min={1} max={5} step={0.1} value={linear} disabled={heldKey!==null||busy} onChange={(_,d)=>setLinear(d.value)}/></Field>
      <Field label={t('Angular speed (°/s)')}><Input type="number" min={1} max={2} step={0.1} value={angular} disabled={heldKey!==null||busy} onChange={(_,d)=>setAngular(d.value)}/></Field>
    </div>
    {!speedValid && <p role="alert">{t(physicalDev?'Enter speeds within the displayed ranges (1–5 mm/s, 1–2 °/s).':'Enter simulation speeds within the displayed ranges (1–5 mm/s, 1–2 °/s).')}</p>}
    <Button disabled={!speedValid || !movementReady} onClick={()=>{void focusInput();}}>{t('Focus keyboard input')}</Button>
    <div ref={surface} tabIndex={speedValid && movementReady ? 0 : -1} role="group"
      aria-label={t(keyLabel)} className="nero-manual-keyboard"
      data-focused={focused&&movementReady} onFocus={()=>setFocused(true)} onBlur={()=>setFocused(false)}>
      <strong>{t(keyLabel)}</strong>
      <p>{t('Reference frame: robot base (base_link)')}</p>
      <NeroManualKeyMap heldKey={heldKey}/>
      <p data-testid="simulation-keyboard-status">{!movementReady || !speedValid ? t('Keyboard input unavailable') :
        heldKey!==null ? t('Key held — input request only') : focused ? t('Keyboard focused — ready for input') : t('Focus keyboard input')}</p>
      <p>{t('Release the key to stop. MoveIt Servo owns the input timeout.')}</p>
    </div>
    {notice && <p role="status">{t(notice)}</p>}
  </section>;
}
