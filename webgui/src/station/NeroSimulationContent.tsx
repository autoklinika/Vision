import { useEffect, useRef, useState, type ReactNode } from 'react';
import { Button, Input, Field } from '@fluentui/react-components';
import { useTranslation } from '../i18n/LanguageProvider';
import type { StationPresentation } from './client';
import { readSimulationServo, sendSimulationServo } from './transport';

const keys = new Set(['ArrowUp','ArrowDown','ArrowRight','ArrowLeft','PageUp','PageDown','KeyE','KeyQ','KeyF','KeyR','KeyG','KeyT']);

/** A local simulation input panel, not a robot driver or physical commissioning UI. */
export function NeroSimulationContent({station, active, children}: {station: StationPresentation; active: boolean; children: ReactNode}) {
  const {t}=useTranslation();
  const instance = station.report.instanceId;
  const allowed = active && !station.accountBusy && station.identity.role === 'operator'
    && station.report.coreConnection === 'CONNECTED' && station.report.state === 'NO_ACTIVE_SESSION';
  const [capability,setCapability] = useState<string | null>(null);
  const [linear,setLinear] = useState('5');
  const [angular,setAngular] = useState('2');
  const [notice,setNotice] = useState('');
  const surface = useRef<HTMLDivElement>(null);
  const input = useRef<{key:string|null; timer:number|null; pending:boolean; zero:boolean; stopped:boolean}>({key:null,timer:null,pending:false,zero:false,stopped:true});
  useEffect(() => {
    if (!allowed) return;
    let live = true;
    void readSimulationServo().then(result => {
      if (live) setCapability(result.status === 'AVAILABLE' && result.report.available && result.report.instanceId === instance ? instance : null);
    });
    return () => {live=false;};
  },[allowed,instance]);
  const ready = allowed && capability === instance;
  const speedValid = Number(linear)>=1 && Number(linear)<=5 && Number(angular)>=1 && Number(angular)<=2;
  useEffect(() => {
    if (!ready || !speedValid) return;
    const state = input.current;
    state.stopped=false;
    const send = (key:string|null) => {
      if (state.pending) {if (key===null) state.zero=true; return;}
      if (key!==null && (state.stopped || state.key!==key || document.hidden || !surface.current?.contains(document.activeElement))) return;
      state.pending=true;
      void sendSimulationServo(instance,key,Number(linear),Number(angular)).then(result => {
        if (result.status!=='AVAILABLE' || !result.report.available || result.report.instanceId!==instance) {
          stop(false);
          state.stopped=true;
          setNotice('Input unavailable — release the key and refocus.');
        }
      }).finally(() => {
        state.pending=false;
        if (state.zero) {state.zero=false;send(null);}
      });
    };
    function stop(requestZero=true) {
      const wasMoving=state.key!==null;
      state.key=null;
      if (state.timer!==null) {window.clearInterval(state.timer);state.timer=null;}
      if (requestZero && wasMoving) send(null);
    }
    function down(event:KeyboardEvent) {
      if (event.ctrlKey || event.altKey || event.metaKey || event.shiftKey || !keys.has(event.code) || event.target!==surface.current) return;
      event.preventDefault();
      if (event.repeat || state.key!==null || state.pending || state.zero || document.hidden) return;
      state.stopped=false;state.key=event.code;setNotice('');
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
  },[ready,speedValid,instance,linear,angular]);
  if (!ready) return <>{children}</>;
  return <section aria-label={t('NERO MANUAL — simulation')}>
    <h2>{t('NERO MANUAL — simulation')}</h2>
    <p>{t('Mock robot only. Physical drives are not connected to this control path.')}</p>
    <Field label={t('Linear speed (mm/s)')}><Input type="number" min={1} max={5} value={linear} onChange={(_,d)=>setLinear(d.value)}/></Field>
    <Field label={t('Angular speed (°/s)')}><Input type="number" min={1} max={2} value={angular} onChange={(_,d)=>setAngular(d.value)}/></Field>
    <Button disabled={!speedValid} onClick={()=>surface.current?.focus()}>{t('Focus keyboard input')}</Button>
    <div ref={surface} tabIndex={speedValid ? 0 : -1} role="group" aria-label={t('Hold a motion key in simulation')} style={{padding:16,border:'1px solid currentColor',marginTop:12}}>
      <strong>{t('Hold a motion key in simulation')}</strong>
      <p>X: ↑ / ↓ · Y: → / ← · Z: PageUp / PageDown</p>
      <p>RX: E / Q · RY: F / R · RZ: G / T</p>
      <p>{t('Release the key to stop. MoveIt Servo owns the input timeout.')}</p>
    </div>
    <p role="status">{t(notice || 'Simulation input only — no physical motion.')}</p>
  </section>;
}
