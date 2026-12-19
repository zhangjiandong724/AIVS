import test from 'node:test';
import assert from 'node:assert/strict';
import { makePlan, selectDirection, generatePlan } from '../lib/planner.mjs';
import { samplePlan } from '../lib/samples.mjs';

const project={title:'春日空间',type:'广告创意片',source:'有构思，无文案',duration:60,goal:'品牌宣传',brief:'以自然光展现空间设计。',reference:''};
test('策划包含三个方向和完整时长的分镜',()=>{
  const plan=makePlan(project);
  assert.equal(plan.directions.length,3);
  assert.equal(plan.storyboard.reduce((a,s)=>a+s.seconds,0),60);
  assert.ok(plan.storyboard.every(s=>s.visual&&s.prompt&&s.narration));
  const next=selectDirection({...project,plan},1);
  assert.equal(next.selected,1);
  assert.notEqual(next.script,plan.script);
});
test('参考文字分析与文案深化',()=>{
  const plan=makePlan({...project,source:'有文案，需要深化创意',reference:'晨光照进房间。木纹渐渐清晰。'});
  assert.equal(plan.analysis.hook,'晨光照进房间');
  assert.equal(plan.analysis.structure.length,2);
  assert.ok(plan.script.includes('木纹渐渐清晰'));
});
test('示例策划包含具体镜头',()=>{
  const plan=samplePlan({...project,art:'amber-product.svg'},1);
  assert.equal(plan.selected,1);
  assert.match(plan.storyboard[0].visual,/玻璃/);
  assert.match(plan.script,/仪式感/);
});
test('未配置模型时明确提示',async()=>{
  if(process.env.AIVS_AI_BASE_URL&&process.env.AIVS_AI_MODEL&&process.env.AIVS_AI_API_KEY)return;
  await assert.rejects(generatePlan(project,true),/尚未配置/);
});
