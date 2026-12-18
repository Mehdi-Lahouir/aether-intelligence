import Keycloak from 'keycloak-js';

export type Item = {id:string;name:string;role:string};
export type DocumentItem = {
  id:string;title:string;owner_id:string;visibility:string;active_id:string|null;
  requested_id:string;status?:string;chunk_count?:number;embedded_count?:number;multilingual_count?:number;
};
export type Thread = {id:string;title:string;created_at:string};
export type Source = {
  chunk_id:string;document_id:string;version_id:string;title:string;
  locator:Record<string,string|number>;text?:string;
};
export type Message = {
  id:string;body:string;role:string;redacted:boolean;citations:Source[];provider:string;
};
export type Run = {run_id:string;thread_id:string;stage:string;status:string;error_code?:string};

export const auth = new Keycloak({
  url:'http://localhost:8080',realm:'aether',clientId:'aether-web',
});
export const redirectUri='http://localhost:4200/';

export class Api {
  controller=new AbortController();
  reset(){
    this.controller.abort();
    this.controller=new AbortController();
  }
  async request(path:string,body?:object,method=body?'POST':'GET',key?:string){
    const signal=this.controller.signal;
    if(!auth.authenticated)throw new Error('Please sign in again.');
    try{await auth.updateToken(45)}catch{auth.clearToken();throw new Error('Session expired. Please sign in again.')}
    const headers:Record<string,string>={Authorization:'Bearer '+auth.token};
    if(key)headers['Idempotency-Key']=key;
    if(body && !(body instanceof FormData))headers['Content-Type']='application/json';
    const res=await fetch('/api/v1'+path,{method,signal,headers,
      body:body instanceof FormData ? body : JSON.stringify(body)});
    if(!res.ok){
      const err=await res.json().catch(()=>({}));
      if(res.status===429)throw new Error('Too many requests. Try again in '+res.headers.get('Retry-After')+'s.');
      throw new Error(typeof err.detail==='string'?err.detail:'Request failed ('+res.status+').');
    }
    return res;
  }
  async json<T>(path:string,body?:object,method?:string,key?:string):Promise<T>{
    const res=await this.request(path,body,method,key);
    return res.status===204?undefined as T:res.json();
  }
  async list<T>(path:string){return (await this.json<{items:T[]}>(path)).items}
  async answer(path:string,body:object,delta:(text:string)=>void){
    const res=await this.request(path,body);
    const stream=res.body!.pipeThrough(new TextDecoderStream()).getReader();
    let pending='';
    while(true){
      const next=await stream.read();
      if(next.done)throw new Error('The answer was interrupted. Reopen this chat to check its status.');
      pending+=next.value;
      const events=pending.split('\n\n');
      pending=events.pop()!;
      for(const event of events){
        const [type,data]=event.split('\n');
        if(type==='event: delta')delta(JSON.parse(data.slice(6)).text);
        if(type==='event: done')return;
        if(type==='event: error')throw new Error('Could not complete the answer.');
      }
    }
  }
}
