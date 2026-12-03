import {afterEach,expect,it,vi} from 'vitest';
import {commandManualDevDrive,readManualDevServo} from '../src/station/transport';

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
afterEach(()=>vi.unstubAllGlobals());
it('uses the single manual drive endpoint and bounded request for each action',async()=>{
  const fetch=setup();
  for(const action of ['ENABLE','HOLD','DISABLE'] as const) {
    fetch.mockResolvedValueOnce(response('/api/v1/devices/nero/manual/drive',report));
    expect((await commandManualDevDrive(instanceId,action)).status).toBe('AVAILABLE');
    const [url,options]=fetch.mock.lastCall!;
    expect(String(url)).toBe(origin+'/api/v1/devices/nero/manual/drive');
    expect(options.method).toBe('POST');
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

