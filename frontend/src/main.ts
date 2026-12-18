import 'zone.js';
import {Component, HostListener} from '@angular/core';
import {bootstrapApplication} from '@angular/platform-browser';
import {FormsModule} from '@angular/forms';
import {DatePipe} from '@angular/common';
import {Api,auth,redirectUri,Item,DocumentItem,Source,Message,Run,Thread} from './api';
import {Brand,Icon} from './icon';

type Page='Chat'|'Documents'|'Research'|'Search'|'History';
type Dialog='organization'|'workspace'|'switch'|'sources'|'access'|'account'|'upload'|'delete'|'passage'|'versions'|'invite'|'';
const delay=(ms:number)=>new Promise(resolve=>setTimeout(resolve,ms));

@Component({selector:'aether-app',imports:[FormsModule,DatePipe,Brand,Icon],templateUrl:'./main.html'})
class App {
  api=new Api();
  signed=false; ready=false; busy=false; error=''; note='';
  username=''; uid=''; email='';
  page:Page='Chat'; dialog:Dialog=''; mobile=false; newName=''; text=''; filter='';
  tenant?:Item; workspace?:Item; tenants:Item[]=[]; spaces:Item[]=[];
  docs:DocumentItem[]=[]; selected:string[]=[]; currentDoc?:DocumentItem;
  threads:Thread[]=[]; current?:Thread; messages:Message[]=[]; run?:Run; partial=''; pending='';
  results:Source[]=[]; searched=false; source?:Source; searchMode='hybrid';
  answerStyle='quote';
  visibility='restricted'; userIds=''; inviteRole='reader';
  versions:{id:string;format:string;number:number;size_bytes:number;created_at:string}[]=[];
  file?:File; uploadKey=''; poll=0; later?:ReturnType<typeof setTimeout>;
  nav=[
    {label:'Chat',icon:'MessagesSquare'},{label:'Documents',icon:'Library'},
    {label:'Search',icon:'Search'},{label:'Research',icon:'ScanSearch'},{label:'History',icon:'Clock3'}
  ] as const;
  get base(){return '/tenants/'+this.tenant?.id+'/workspaces/'+this.workspace?.id}
  get editable(){return this.workspace?.role!=='reader'}
  get chosen(){return this.docs.filter(d=>this.selected.includes(d.id))}
  get filtered(){return this.docs.filter(d=>d.title.toLowerCase().includes(this.filter.toLowerCase()))}
  get research(){return this.page==='Research'}
  get activeRun(){return this.run?.status==='queued'||this.run?.status==='running'}
  get canEditDoc(){return this.workspace?.role==='admin'||(this.editable&&this.currentDoc?.owner_id===this.uid)}
  async ngOnInit(){
    try{
      this.signed=await auth.init({responseMode:'fragment',pkceMethod:'S256',checkLoginIframe:false,scope:'openid email profile',
        redirectUri,onLoad:sessionStorage.getItem('signed')?'check-sso':undefined});

      if(!this.signed){sessionStorage.removeItem('signed');return}
      sessionStorage.setItem('signed','yes');
      const claims=auth.tokenParsed!;
      this.username=claims['name']||claims['preferred_username']||'Member';
      this.email=claims['email']||'';
      this.uid=(await this.api.json<{user_id:string}>('/me')).user_id;
      this.tenants=await this.api.list<Item>('/tenants');
      if(this.tenants.length)await this.useTenant(this.tenants.find(t=>t.id===localStorage.getItem('org'))||this.tenants[0]);
    }catch(e){this.fail(e)}finally{this.ready=true}
  }
  fail(e:unknown){
    if(e instanceof DOMException&&e.name==='AbortError')return;
    if(!auth.authenticated)this.signed=false;
    this.error=e instanceof Error?e.message:'Something went wrong. Please retry.';
  }
  async action(fn:()=>Promise<void>){
    if(this.busy)return;
    this.busy=true;this.error='';
    try{await fn()}catch(e){this.fail(e)}finally{this.busy=false}
  }
  signUp(){void auth.register({redirectUri})}
  login(){void auth.login({redirectUri})}
  logout(){sessionStorage.removeItem('signed');void auth.logout({redirectUri})}
  @HostListener('document:keydown.escape') close(){this.dialog='';this.mobile=false;this.error=''}
  open(dialog:Dialog,d?:DocumentItem){
    this.dialog=dialog;this.mobile=false;this.newName='';this.error='';this.currentDoc=d;
    this.visibility=d?.visibility||'restricted';this.userIds='';this.file=undefined;
    this.uploadKey=crypto.randomUUID();this.versions=[];
    if(dialog==='versions'&&d)this.action(async()=>{this.versions=await this.api.list(this.base+'/documents/'+d.id+'/versions')});
  }
  reset(){
    this.poll++;this.current=undefined;this.messages=[];this.run=undefined;
    this.text='';this.partial='';this.pending='';this.filter='';this.error='';this.note='';
    this.selected=[];this.results=[];this.searched=false;this.source=undefined;this.mobile=false;
  }
  go(page:Page){
    if(this.busy)return;
    this.reset();this.page=page;
    if(page==='Documents')this.action(()=>this.loadDocs());
    if(page==='History')this.action(()=>this.loadThreads());
  }
  async useTenant(t:Item){
    this.reset();this.api.reset();clearTimeout(this.later);
    this.tenant=t;this.workspace=undefined;this.docs=[];this.threads=[];this.spaces=[];this.page='Chat';
    localStorage.setItem('org',t.id);
    this.spaces=await this.api.list<Item>('/tenants/'+t.id+'/workspaces');
    if(this.spaces.length)await this.useWorkspace(this.spaces.find(s=>s.id===localStorage.getItem('space'))||this.spaces[0]);
  }
  async useWorkspace(s:Item){
    this.reset();this.api.reset();clearTimeout(this.later);
    this.workspace=s;this.docs=[];this.threads=[];this.page='Chat';this.dialog='';
    localStorage.setItem('space',s.id);
    await Promise.all([this.loadDocs(),this.loadThreads()]);
  }
  switchOrg(id:string){this.action(async()=>{await this.useTenant(this.tenants.find(t=>t.id===id)!);this.dialog='switch'})}
  switchSpace(s:Item){this.action(()=>this.useWorkspace(s))}
  create(){this.action(async()=>{
    const name=this.newName.trim();if(!name)return;
    if(this.dialog==='organization'){
      const t=await this.api.json<Item>('/tenants',{name});t.role='admin';this.tenants.push(t);
      await this.useTenant(t);this.open('workspace');
    }else{
      const s=await this.api.json<Item>('/tenants/'+this.tenant!.id+'/workspaces',{name});
      s.role='admin';this.spaces.push(s);await this.useWorkspace(s);
    }
  })}
  async loadDocs(){
    clearTimeout(this.later);
    const all:DocumentItem[]=[];
    let cursor:string|null=null;
    do{
      const page:{items:DocumentItem[];next_cursor:string|null}=await this.api.json(this.base+'/documents'+(cursor?'?cursor='+cursor:''));
      all.push(...page.items);cursor=page.next_cursor;
    }while(cursor);
    this.docs=all;
    this.selected=this.selected.filter(id=>all.some(d=>d.id===id));
    if(all.some(d=>!['Ready','Failed'].includes(this.status(d))))
      this.later=setTimeout(()=>this.loadDocs().catch(e=>this.fail(e)),4000);
  }
  status(d:DocumentItem){
    if(d.status==='failed')return 'Failed';
    if(d.status==='ready')return d.chunk_count===d.embedded_count&&d.chunk_count===d.multilingual_count?'Ready':'Indexing';
    return d.status==='running'?'Processing':'Queued';
  }
  pick(event:Event){
    const file=(event.target as HTMLInputElement).files?.[0];
    if(!file)return;
    this.error='';
    if(!file.size||file.size>10485760){this.file=undefined;this.error='Select a nonempty file up to 10 MiB.';return}
    this.file=file;this.newName=file.name.replace(/\.[^.]+$/,'').slice(0,200);this.uploadKey=crypto.randomUUID();
  }
  upload(){this.action(async()=>{
    if(!this.file)return;
    const data=new FormData();data.append('file',this.file);
    if(!this.currentDoc)data.append('title',this.newName.trim());
    await this.api.json(this.base+'/documents'+(this.currentDoc?'/'+this.currentDoc.id+'/versions':''),data,'POST',this.uploadKey);
    this.reset();this.dialog='';this.page='Documents';await this.loadDocs();
  })}
  changeDoc(version?:string){this.action(async()=>{
    const url=this.base+'/documents/'+this.currentDoc!.id;
    if(version)await this.api.json(url+'/reprocess',{version_id:version},'POST',this.uploadKey);
    else if(this.dialog==='delete')await this.api.json(url,undefined,'DELETE');
    else await this.api.json(url+'/access',{visibility:this.visibility,reader_ids:this.userIds.split(/[,\s]+/).filter(Boolean)},'PUT');
    this.dialog='';await this.loadDocs();
  })}
  invite(){this.action(async()=>{
    const uid=this.userIds.trim();
    if(!/^[a-f\d-]{36}$/i.test(uid))throw Error('Enter a valid user ID.');
    if(this.tenant?.role==='admin'){
      try{await this.api.json('/tenants/'+this.tenant.id+'/members',{user_id:uid,role:'member'})}
      catch(e){if(!(e instanceof Error&&e.message==='Already exists'))throw e}
    }
    await this.api.json(this.base+'/members/'+uid,{status:'active',role:this.inviteRole},'PUT');
    this.dialog='';this.note='Workspace membership updated.';
  })}
  toggle(id:string){
    if(this.selected.includes(id))this.selected=this.selected.filter(x=>x!==id);
    else if(this.selected.length<(this.research?4:1))this.selected=[...this.selected,id];
    else if(!this.research)this.selected=[id];
  }
  async loadThreads(){this.threads=await this.api.list<Thread>(this.base+'/threads')}
  get threadUrl(){return this.base+'/threads/'+this.current!.id}
  async history(){
    this.messages=await this.api.list<Message>(this.threadUrl+'/messages');
    this.scroll();
  }
  scroll(){setTimeout(()=>{const el=document.querySelector('.messages');if(el)el.scrollTop=el.scrollHeight},0)}
  view(t:Thread){this.action(async()=>{
    this.reset();this.current=t;this.page='Chat';
    this.run=(await this.api.list<Run>(this.threadUrl+'/research'))[0];
    if(this.run)this.page='Research';
    await this.history();if(this.activeRun)this.watch(this.run!);
  })}
  async watch(run:Run){
    const id=++this.poll;
    try{
      while(id===this.poll){
        await delay(3500);
        if(id!==this.poll)return;
        const next=await this.api.json<Run>(this.base+'/research/'+run.run_id);
        if(id!==this.poll)return;
        this.run=next;
        if(!this.activeRun){await this.history();return}
      }
    }catch(e){if(id===this.poll)this.fail(e)}
  }
  inspect(source:Source){this.action(async()=>{
    this.source=await this.api.json<Source>(this.base+'/chunks/'+source.chunk_id);this.open('passage');
  })}
  location(s:Source){return Object.entries(s.locator).filter(([k])=>k!=='offset').map(([k,v])=>k+' '+v).join(' · ')}
  askDoc(d:DocumentItem){this.go('Chat');this.selected=[d.id]}
  async copy(){await navigator.clipboard.writeText(this.uid);this.note='User ID copied'}
  enter(e:Event){if(!(e as KeyboardEvent).shiftKey){e.preventDefault();this.submit()}}
  submit(){this.action(async()=>{
    const q=this.text.trim();if(!q||this.activeRun)return;
    const filters=this.selected.length?{document_id:this.selected[0]}:{};
    if(this.page==='Search'){
      const data=await this.api.json<{items:Source[];keyword_fallback:boolean}>(this.base+'/search',{query:q,mode:this.searchMode,filters});
      this.results=data.items;this.searched=true;this.note=data.keyword_fallback?'Using keyword search while embeddings are offline.':'';
      return;
    }
    if(!this.current){
      const title=q.slice(0,100);
      const thread=await this.api.json<{thread_id:string}>(this.base+'/threads',{title});
      this.current={id:thread.thread_id,title,created_at:new Date().toISOString()};
      this.threads=[this.current,...this.threads];
    }
    if(this.research){
      const run=await this.api.json<Run>(this.threadUrl+'/research',{task:q,document_ids:this.selected},'POST',crypto.randomUUID());
      this.text='';this.run={...run,status:'queued',stage:'planner'};await this.history();this.watch(this.run);
    }else{
      this.text='';this.pending=q;this.scroll();
      try{
        const style=this.answerStyle==='quote'?{mode:'quote'}:{mode:'explain',language:this.answerStyle};
        await this.api.answer(this.threadUrl+'/messages',{question:q,filters,...style},chunk=>{this.partial+=chunk;this.scroll()});
        await this.history();
      }catch(e){this.text=q;throw e}finally{this.pending='';this.partial=''}
    }
  })}
}
bootstrapApplication(App).catch(console.error);
