import http from 'node:http';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { mkdir, readFile, writeFile, rename, stat } from 'node:fs/promises';
import { randomUUID } from 'node:crypto';
import { makePlan, selectDirection, generatePlan } from './lib/planner.mjs';
import { samplePlan } from './lib/samples.mjs';

const root=path.dirname(fileURLToPath(import.meta.url));
const dataDir=process.env.AIVS_DATA_DIR?path.resolve(process.env.AIVS_DATA_DIR):path.join(root,'data'), assetDir=path.join(dataDir,'assets'), publicDir=path.join(root,'public');
await mkdir(assetDir,{recursive:true});
const dbFile=path.join(dataDir,'studio.json');
function samples() {
  const now=Date.now();
  return [
    {title:'城市微光 · 品牌形象片',type:'广告创意片',source:'有构思，无文案',duration:60,goal:'品牌宣传',brief:'以城市夜景与人文细节展现品牌温度。',art:'dusk-city.svg'},
    {title:'空间之序 · 设计师口播',type:'口播',source:'有文案，需要深化创意',duration:30,goal:'商业获客',brief:'用简洁的语言介绍空间设计中的光线与材质。',art:'studio-arch.svg'},
    {title:'琥珀香氛 · 产品广告',type:'广告创意片',source:'自有素材',duration:30,goal:'产品销售',brief:'通过暖色光影和产品特写呈现香氛质感。',art:'amber-product.svg'}
  ].map((p,i)=>{const item={...p,id:randomUUID(),createdAt:new Date(now-i*86400000).toISOString(),updatedAt:new Date(now-i*86400000).toISOString(),status:'策划完成',sample:true,sampleVersion:2,assetIds:[],costs:[]};return {...item,plan:samplePlan(item)};});
}
let db;
try { db=JSON.parse(await readFile(dbFile,'utf8')); }
catch(e) { if(e.code!=='ENOENT') throw e; db={projects:samples(),assets:[],orders:[]}; await writeFile(dbFile,JSON.stringify(db,null,2)); }
let migrated=false;
for(const p of db.projects) {
  if(p.sample && !p.sampleVersion && p.createdAt===p.updatedAt) {
    p.plan=samplePlan(p);p.sampleVersion=2;migrated=true;
  }
}
if(migrated)await writeFile(dbFile,JSON.stringify(db,null,2));
let saveQueue=Promise.resolve();
function save() {
  const snapshot=JSON.stringify(db,null,2);
  const job=saveQueue.then(async()=>{await writeFile(dbFile+'.tmp',snapshot);await rename(dbFile+'.tmp',dbFile);});
  saveQueue=job.catch(()=>{}); return job;
}
const types=['短视频','短剧','口播','广告创意片'];
const sources=['网络热门视频解析','自有素材','有构思，无文案','有文案，需要深化创意','直接下达制作任务'];
const goals=['商业获客','流量传播','品牌宣传','故事表达','产品销售'];
const modelReady=()=>Boolean(process.env.AIVS_AI_BASE_URL && process.env.AIVS_AI_MODEL && process.env.AIVS_AI_API_KEY);
const json=(res,status,obj)=>{res.writeHead(status,{'Content-Type':'application/json; charset=utf-8'});res.end(JSON.stringify(obj));};
async function body(req) {
  let size=0; const chunks=[];
  for await (const chunk of req) {size+=chunk.length;if(size>25*1024*1024) throw new Error('上传内容过大');chunks.push(chunk);}
  try{return JSON.parse(Buffer.concat(chunks).toString('utf8')||'{}');}catch{throw new Error('请求格式无效');}
}
const clean=(v,n=3000)=>String(v??'').trim().slice(0,n);
function projectFields(b) {
  if(!types.includes(b.type)||!sources.includes(b.source)||!goals.includes(b.goal)) throw new Error('请选择有效的项目类型、入口和目标');
  const duration=Number(b.duration);
  if(![15,30,60,90,120].includes(duration)) throw new Error('请选择有效时长');
  if(!clean(b.brief)) throw new Error('请填写创意或制作要求');
  return {title:clean(b.title,60)||clean(b.brief,30),type:b.type,source:b.source,goal:b.goal,duration,brief:clean(b.brief,10000),reference:clean(b.reference,12000),assetIds:Array.isArray(b.assetIds)?b.assetIds.filter(id=>db.assets.some(a=>a.id===id)):[]};
}
const mime={'.html':'text/html; charset=utf-8','.css':'text/css; charset=utf-8','.js':'text/javascript; charset=utf-8','.svg':'image/svg+xml','.png':'image/png','.jpg':'image/jpeg','.jpeg':'image/jpeg','.webp':'image/webp','.mp4':'video/mp4','.mp3':'audio/mpeg','.wav':'audio/wav','.mov':'video/quicktime','.pdf':'application/pdf','.txt':'text/plain; charset=utf-8'};
async function sendFile(res,file,downloadName) {
  const bytes=await readFile(file);
  const headers={'Content-Type':mime[path.extname(file).toLowerCase()]||'application/octet-stream'};
  if(downloadName) headers['Content-Disposition']="attachment; filename*=UTF-8''"+encodeURIComponent(downloadName);
  res.writeHead(200,headers);res.end(bytes);
}
const server=http.createServer(async(req,res)=>{
  try {
    const url=new URL(req.url,'http://localhost'), p=url.pathname, method=req.method;
    if(p==='/api/state' && method==='GET') return json(res,200,{...db,modelReady:modelReady(),modelName:modelReady()?process.env.AIVS_AI_MODEL:null});
    if(p==='/api/projects' && method==='POST') {
      const b=await body(req), fields=projectFields(b);
      const project={...fields,id:randomUUID(),createdAt:new Date().toISOString(),updatedAt:new Date().toISOString(),status:'策划完成',sample:false,costs:[]};
      project.plan=await generatePlan(project,Boolean(b.useModel));
      db.projects.unshift(project);await save();return json(res,201,project);
    }
    const pm=p.match(/^\/api\/projects\/([\w-]+)(?:\/(direction|regenerate|costs))?$/);
    if(pm) {
      const project=db.projects.find(x=>x.id===pm[1]);
      if(!project) return json(res,404,{error:'项目不存在'});
      const action=pm[2], b=await body(req);
      if(method==='PATCH'&&!action) {
        if(typeof b.title==='string'&&clean(b.title)) project.title=clean(b.title,60);
        if(b.fields) {
          Object.assign(project,projectFields({...b.fields,assetIds:project.assetIds}));
          project.sampleVersion=0;
        }
        if(['策划完成','制作中','待审核','已交付'].includes(b.status)) project.status=b.status;
        if(b.plan && typeof b.plan.script==='string' && Array.isArray(b.plan.storyboard) && b.plan.storyboard.length===project.plan.storyboard.length) {
          project.plan.script=clean(b.plan.script,40000);
          project.plan.storyboard=b.plan.storyboard.map((s,i)=>({...project.plan.storyboard[i],...Object.fromEntries(['beat','shot','visual','narration','prompt'].map(k=>[k,clean(s[k],4000)]))}));
          project.plan.edited=true;
        }
      } else if(method==='POST'&&action==='direction') {
        const index=Number(b.index);
        if(!Number.isInteger(index)||index<0||index>2)throw new Error('创意方向不存在');
        project.plan=project.sampleVersion===2 && project.art ? samplePlan(project,index) : selectDirection(project,index);
      } else if(method==='POST'&&action==='regenerate') {
        project.plan=await generatePlan(project,Boolean(b.useModel));
        project.sampleVersion=0;
      } else if(method==='POST'&&action==='costs') {
        const amount=Number(b.amount);
        if(!Number.isFinite(amount)||amount<=0||!clean(b.label)) throw new Error('请填写费用名称和大于零的金额');
        project.costs.push({id:randomUUID(),label:clean(b.label,80),amount,date:new Date().toISOString()});
      } else return json(res,405,{error:'不支持的操作'});
      project.updatedAt=new Date().toISOString();await save();return json(res,200,project);
    }
    if(p==='/api/assets' && method==='POST') {
      const b=await body(req), name=path.basename(clean(b.name,180)), ext=path.extname(name).toLowerCase();
      if(!['.png','.jpg','.jpeg','.webp','.mp4','.mov','.mp3','.wav','.pdf','.txt'].includes(ext)) throw new Error('不支持的素材格式');
      const bytes=Buffer.from(String(b.base64||''),'base64');
      if(!bytes.length||bytes.length>15*1024*1024) throw new Error('单个素材需小于 15 MB');
      const asset={id:randomUUID(),name,ext,size:bytes.length,createdAt:new Date().toISOString(),projectId:clean(b.projectId,60)};
      await writeFile(path.join(assetDir,asset.id+ext),bytes);db.assets.unshift(asset);
      if(asset.projectId){const project=db.projects.find(p=>p.id===asset.projectId);if(project) project.assetIds.push(asset.id);}
      await save();return json(res,201,asset);
    }
    const am=p.match(/^\/api\/assets\/([\w-]+)$/);
    if(am && method==='GET') {
      const asset=db.assets.find(a=>a.id===am[1]);if(!asset)return json(res,404,{error:'素材不存在'});
      return await sendFile(res,path.join(assetDir,asset.id+asset.ext),asset.name);
    }
    if(p==='/api/orders' && method==='POST') {
      const b=await body(req);
      if(!clean(b.client)||!db.projects.some(p=>p.id===b.projectId)) throw new Error('请填写客户名称并选择项目');
      const quote=Number(b.quote||0);if(!Number.isFinite(quote)||quote<0) throw new Error('报价无效');
      const order={id:randomUUID(),client:clean(b.client,80),projectId:b.projectId,quote,status:'待确认',createdAt:new Date().toISOString()};
      db.orders.unshift(order);await save();return json(res,201,order);
    }
    const om=p.match(/^\/api\/orders\/([\w-]+)$/);
    if(om && method==='PATCH') {
      const order=db.orders.find(o=>o.id===om[1]), b=await body(req);
      if(!order)return json(res,404,{error:'订单不存在'});
      if(!['待确认','制作中','待交付','已完成'].includes(b.status)) throw new Error('订单状态无效');
      order.status=b.status;await save();return json(res,200,order);
    }
    if(method==='GET'&&!p.startsWith('/api/')) {
      const target=path.resolve(publicDir,'.'+(p==='/'?'/index.html':decodeURIComponent(p)));
      if(!target.startsWith(publicDir+path.sep)) return json(res,404,{error:'页面不存在'});
      try {if((await stat(target)).isFile()) return await sendFile(res,target);}catch{}
    }
    return json(res,404,{error:'页面不存在'});
  } catch(e) { console.error(e.message);return json(res,400,{error:e.message||'操作失败'}); }
});
const port=process.env.PORT===undefined?5173:Number(process.env.PORT);
server.listen(port,'127.0.0.1',()=>console.log(`AIVS Studio: http://127.0.0.1:${server.address().port}`));
