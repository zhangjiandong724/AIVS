import test from 'node:test';
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { mkdtemp, readFile, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import path from 'node:path';

test('本地项目、素材、费用和订单可持久化',async()=>{
  const dir=await mkdtemp(path.join(tmpdir(),'aivs-test-'));
  const child=spawn(process.execPath,['server.mjs'],{env:{...process.env,PORT:'0',AIVS_DATA_DIR:dir},stdio:['ignore','pipe','pipe']});
  let output='';
  try {
    const base=await new Promise((resolve,reject)=>{
      const timer=setTimeout(()=>reject(new Error('服务启动超时')),10000);
      child.stdout.on('data',b=>{output+=b;const m=output.match(/http:\/\/127\.0\.0\.1:\d+/);if(m){clearTimeout(timer);resolve(m[0]);}});
      child.once('exit',code=>{clearTimeout(timer);reject(new Error('服务提前退出 '+code));});
    });
    async function call(route,method='GET',data) {
      const res=await fetch(base+route,{method,headers:data?{'Content-Type':'application/json'}:undefined,body:data?JSON.stringify(data):undefined});
      const result=await res.json();assert.ok(res.ok,JSON.stringify(result));return result;
    }
    const initial=await call('/api/state');assert.equal(initial.projects.length,3);
    const asset=await call('/api/assets','POST',{name:'brief.txt',base64:Buffer.from('项目资料').toString('base64')});
    const p=await call('/api/projects','POST',{title:'测试项目',type:'短视频',source:'自有素材',duration:30,goal:'流量传播',brief:'介绍空间设计',assetIds:[asset.id]});
    assert.equal(p.plan.directions.length,3);
    const chosen=await call('/api/projects/'+p.id+'/direction','POST',{index:1});assert.equal(chosen.plan.selected,1);
    chosen.plan.script='修改后的脚本';
    const saved=await call('/api/projects/'+p.id,'PATCH',{plan:chosen.plan});assert.equal(saved.plan.script,'修改后的脚本');
    await call('/api/projects/'+p.id+'/costs','POST',{label:'配音',amount:25});
    const order=await call('/api/orders','POST',{client:'示例客户',projectId:p.id,quote:100});
    const updated=await call('/api/orders/'+order.id,'PATCH',{status:'制作中'});assert.equal(updated.status,'制作中');
    const disk=JSON.parse(await readFile(path.join(dir,'studio.json'),'utf8'));
    assert.equal(disk.projects.find(x=>x.id===p.id).costs[0].amount,25);
    assert.equal(disk.orders[0].status,'制作中');
    assert.equal(await (await fetch(base+'/api/assets/'+asset.id)).text(),'项目资料');
    assert.match(await (await fetch(base+'/')).text(),/AIVS Studio/);
  } finally {
    child.kill();
    if(child.exitCode===null)await new Promise(resolve=>child.once('exit',resolve));
    await rm(dir,{recursive:true,force:true});
  }
});
