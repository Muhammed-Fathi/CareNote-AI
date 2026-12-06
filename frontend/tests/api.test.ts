import { afterEach, describe, expect, it, vi } from 'vitest';
import { api, ApiError } from '../src/services/api';

afterEach(() => vi.unstubAllGlobals());
describe('live API client request contract (fetch fixtures)', () => {
  it('sends credentials to the implemented login endpoint', async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({access_token:'fixture', user:{role:'doctor'}}), {status:200})); vi.stubGlobal('fetch',fetchMock);
    await api.login('demo_doctor','fixture');
    const [path, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(path).toBe('/api/v1/auth/login'); expect(JSON.parse(init.body as string)).toEqual({username:'demo_doctor',password:'fixture'}); expect(new Headers(init.headers).get('Content-Type')).toBe('application/json');
  });
  it('sends bearer authentication and preserves server authorization errors', async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({code:'E_SCOPE_VIOLATION',detail:'Outside assigned scope'}), {status:403})); vi.stubGlobal('fetch',fetchMock);
    await expect(api.timeline('token','patient/1')).rejects.toThrow('Outside assigned scope (HTTP 403)');
    const [path, init] = fetchMock.mock.calls[0] as [string, RequestInit]; expect(path).toBe('/api/v1/doctor/patients/patient%2F1/timeline'); expect(new Headers(init.headers).get('Authorization')).toBe('Bearer token');
  });
  it('reports network failure rather than substituting fixture data', async () => {
    vi.stubGlobal('fetch',vi.fn().mockRejectedValue(new TypeError('network'))); await expect(api.checkins('token')).rejects.toBeInstanceOf(ApiError); await expect(api.checkins('token')).rejects.toThrow('Could not reach the backend');
  });
  it('posts multipart uploads without overriding the browser boundary', async () => {
    const f = vi.fn().mockResolvedValue(new Response(JSON.stringify({document_id:'doc',status:'pending_extraction'}),{status:202})); vi.stubGlobal('fetch',f);
    await api.upload('token',new File(['synthetic'],'report.pdf',{type:'application/pdf'})); const [,init] = f.mock.calls[0] as [string,RequestInit]; expect(init.body).toBeInstanceOf(FormData); expect(new Headers(init.headers).has('Content-Type')).toBe(false);
  });
});

import { workflow } from '../src/services/workflow';
it('uses exact workflow creation and decision requests with a stable idempotency key', async () => {
 const f=vi.fn().mockImplementation(() => Promise.resolve(new Response(JSON.stringify({run_id:'run',status:'awaiting_decision'}),{status:201}))); vi.stubGlobal('fetch',f);
 await workflow.create('token','patient',['doc'],['obs'],'retry-key');
 const [url,init]=f.mock.calls[0] as [string,RequestInit]; expect(url).toBe('/api/v1/demo/workflow/runs'); expect(new Headers(init.headers).get('Idempotency-Key')).toBe('retry-key'); expect(JSON.parse(init.body as string)).toEqual({patient_id:'patient',document_ids:['doc'],observation_ids:['obs'],omission_document_ids:[],provider:'auto'});
 await workflow.decision('token','run',{decision:'reject'}); const [path,decision]=f.mock.calls[1] as [string,RequestInit]; expect(path).toBe('/api/v1/demo/workflow/runs/run/decision'); expect(JSON.parse(decision.body as string)).toEqual({decision:'reject'});
});
it('announces expired authenticated sessions on 401', async()=>{
 vi.stubGlobal('fetch',vi.fn().mockResolvedValue(new Response(JSON.stringify({detail:'Not authenticated'}),{status:401}))); const listener=vi.fn();window.addEventListener('demo-session-expired',listener); await expect(workflow.status('expired')).rejects.toBeInstanceOf(ApiError); expect(listener).toHaveBeenCalledOnce(); window.removeEventListener('demo-session-expired',listener);
});
