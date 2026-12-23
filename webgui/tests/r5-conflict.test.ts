import {afterEach,expect,it,vi} from 'vitest';
import {sendSimulationServo} from '../src/station/transport';
afterEach(()=>vi.unstubAllGlobals());
const code='MOTION_SUPERSEDED_BY_HOLD';
const typed={schema:'vision.api.error.v1',code};
const cases:[number,object,string|null,string][]=[
  [409,typed,'KeyR',code],
  [409,typed,null,'UNAVAILABLE'],
  [409,{...typed,code:'OTHER'},'KeyR','UNAVAILABLE'],
  [409,{...typed,schema:'other'},'KeyR','UNAVAILABLE'],
  [409,{...typed,extra:1},'KeyR','UNAVAILABLE'],
  [503,typed,'KeyR','UNAVAILABLE'],
  [503,{...typed,code:'REPORT_UNAVAILABLE'},'KeyR','UNAVAILABLE']
];
it.each(cases)('checks HTTP %i with body %o and key %s',async(status,body,key,expected)=>{
  const origin='http://127.0.0.1:18490';
  vi.stubGlobal('location',new URL(origin));vi.stubGlobal('isSecureContext',true);
  const r=new Response(JSON.stringify(body),{status,headers:{'Content-Type':'application/json; charset=utf-8'}});
  Object.defineProperty(r,'url',{value:origin+'/api/v1/simulation/servo'});
  const fetch=vi.fn().mockResolvedValueOnce(r);vi.stubGlobal('fetch',fetch);
  expect(await sendSimulationServo('a'.repeat(32),key,5,2)).toEqual({status:expected,report:null});
  expect(fetch).toHaveBeenCalledTimes(1);
});
