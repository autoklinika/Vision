import {afterEach,expect,it,vi} from 'vitest';
import {sendManualDevServo,commandManualDevDrive,readManualDevServo} from '../src/station/transport';

const origin='http://127.0.0.1:18493';
const instanceId='a'.repeat(32);
const report={schema:'vision.api.manual-dev-servo.v1',source:'STATION',instanceId,available:true,
  drive:{enabled:Array(7).fill(false),gateAcknowledged:false}};
function response(path:string,value:unknown,status=200) {
  const r=new Response(JSON.stringify(value),{status,headers:{'Content-Type':'application/json; charset=utf-8'}});
  Object.defineProperty(r,'url',{value:origin+path});
  return r;
}
function setup() {
  vi.stubGlobal('location',new URL(origin));vi.stubGlobal('isSecureContext',true);
  const fetch=vi.fn();vi.stubGlobal('fetch',fetch);return fetch;
}
afterEach(()=>{vi.useRealTimers();vi.unstubAllGlobals();});
it('uses the single manual drive endpoint and bounded request for each action',async()=>{
  const fetch=setup();
  for(const action of ['ENABLE','HOLD','DISABLE'] as const) {
    fetch.mockResolvedValueOnce(response('/api/v1/devices/nero/manual/drive',report));
    expect((await commandManualDevDrive(instanceId,action)).status).toBe('AVAILABLE');
    const [url,options]=fetch.mock.lastCall!;
    expect(String(url)).toBe(origin+'/api/v1/devices/nero/manual/drive');
    expect(options.method).toBe('POST');
    expect(options.priority).toBe('high');
    expect(JSON.parse(options.body)).toEqual({instanceId,action,sentAt:expect.any(Number)});
  }
});
it('keeps disconnected capability null and rejects malformed drive feedback',async()=>{
  const fetch=setup();
  fetch.mockResolvedValueOnce(response('/api/v1/devices/nero/manual',{...report,drive:null}));
  expect(await readManualDevServo()).toEqual({status:'AVAILABLE',report:{...report,drive:null}});
  fetch.mockResolvedValueOnce(response('/api/v1/devices/nero/manual',{...report,drive:{...report.drive,enabled:[true]}}));
  expect((await readManualDevServo()).status).toBe('UNAVAILABLE');
});
it('does not retry a refused drive command',async()=>{
  const fetch=setup();
  fetch.mockResolvedValueOnce(response('/api/v1/devices/nero/manual/drive',{},503));
  expect((await commandManualDevDrive(instanceId,'ENABLE')).status).toBe('UNAVAILABLE');
  expect(fetch).toHaveBeenCalledTimes(1);
});


it('allows the vendor response budget and never repeats a timed-out request',async()=>{
  vi.useFakeTimers();
  const fetch=setup();
  fetch.mockImplementationOnce((_url,options)=>new Promise((resolve,reject)=>{
    const timer=setTimeout(()=>resolve(response('/api/v1/devices/nero/manual/drive',report)),40000);
    options.signal.addEventListener('abort',()=>{clearTimeout(timer);reject(new Error('aborted'));},{once:true});
  }));
  const pending=commandManualDevDrive(instanceId,'ENABLE');
  await vi.advanceTimersByTimeAsync(40000);
  expect((await pending).status).toBe('AVAILABLE');
  fetch.mockImplementationOnce((_url,options)=>new Promise((_resolve,reject)=>{
    options.signal.addEventListener('abort',()=>reject(new Error('aborted')),{once:true});
  }));
  const timedOut=commandManualDevDrive(instanceId,'ENABLE');
  await vi.advanceTimersByTimeAsync(55000);
  expect((await timedOut).status).toBe('UNAVAILABLE');
  expect(fetch).toHaveBeenCalledTimes(2);
});

it('waits for the gate acknowledgement only and keeps motion bounded',async()=>{
  vi.useFakeTimers();
  const fetch=setup();
  for(const gate of [true,false]){
    fetch.mockImplementationOnce((_url,options)=>new Promise((resolve,reject)=>{
      const timer=setTimeout(()=>resolve(response('/api/v1/devices/nero/manual',report)),210);
      options.signal.addEventListener('abort',()=>{clearTimeout(timer);reject(new Error('abort'));},{once:true});
    }));
    const result=sendManualDevServo(instanceId,'KeyG',1,1,gate);
    expect(fetch.mock.lastCall![1].priority).toBe('high');
    expect(JSON.parse(fetch.mock.lastCall![1].body).gateOnly).toBe(gate || undefined);
    await vi.advanceTimersByTimeAsync(220);
    expect((await result).status).toBe(gate?'AVAILABLE':'UNAVAILABLE');
  }
  expect(fetch).toHaveBeenCalledTimes(2);
});

it('recognizes only typed HOLD conflicts for nonzero DEV input',async()=>{
  const fetch=setup();
  const code='MOTION_SUPERSEDED_BY_HOLD';
  for(const key of ['KeyG',null]){
    fetch.mockResolvedValueOnce(response('/api/v1/devices/nero/manual',{schema:'vision.api.error.v1',code},409));
    expect((await sendManualDevServo(instanceId,key,1,1)).status).toBe(key?code:'UNAVAILABLE');
  }
});
