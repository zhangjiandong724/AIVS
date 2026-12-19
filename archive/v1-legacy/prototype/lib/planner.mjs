const styles = {
  '短视频': ['快速切入', '故事递进', '知识拆解'],
  '短剧': ['悬念反转', '人物冲突', '情绪铺垫'],
  '口播': ['痛点直入', '观点拆解', '案例讲述'],
  '广告创意片': ['产品特写', '情境叙事', '品牌宣言']
};
const visuals = ['近景切入，突出主体细节，节奏明快', '环境铺陈与人物近景交替，营造情绪', '简洁构图与清晰信息层次，突出记忆点'];
const beats = ['开场钩子', '建立情境', '核心展开', '情绪推进', '结尾行动'];
const shots = ['特写', '全景', '中近景', '近景', '特写'];
const trim = (s,n=80) => String(s || '').replace(/\s+/g,' ').trim().slice(0,n);

function referenceAnalysis(project) {
  const reference=String(project.reference||'').replace(/https?:\/\/\S+/g,'').trim();
  if(!reference) return null;
  const sentences=reference.split(/[。！？!?\n]+/).map(s=>trim(s,100)).filter(Boolean);
  if(!sentences.length)return null;
  return {
    basis:'基于用户提供的文字资料',
    hook:sentences[0],
    structure:sentences.slice(0,5).map((text,i)=>({label:beats[Math.min(i,beats.length-1)],text})),
    takeaway:project.source==='有文案，需要深化创意'
      ? '保留原文核心信息，重构开场与叙事顺序，并用具体画面承载表达。'
      : '提炼开场与信息推进方式，围绕本项目重新组织内容和画面。'
  };
}

function buildStoryboard(project,direction) {
  const subject=trim(project.title,35)||'本次项目';
  const brief=trim(project.brief,120)||subject;
  const duration=Number(project.duration)||60;
  const weights=[.12,.2,.3,.23,.15];
  let narratives=[
    [
      direction.hook,
      `从一个与「${subject}」有关的具体场景切入，让观众先看到细节。`,
      `围绕核心需求展开：${brief}`,
      `回到场景中的变化，用可见的细节强化「${subject}」的记忆点。`,
      project.goal==='故事表达'?'画面留下一处余味，让观众回想刚才的变化。':'了解更多，开启下一步。'
    ],
    [
      direction.hook,
      `交代「${subject}」发生的环境和人物处境。`,
      `用一个具体行动呈现创作重点：${brief}`,
      '让人物反应和场景变化推动情绪，完成前后呼应。',
      project.goal==='故事表达'?'停在人物的最后一个动作上。':'如果你也有类似需求，可以从这里开始。'
    ],
    [
      direction.hook,
      `先说明「${subject}」的背景和观察角度。`,
      `把需求拆成关键点来讲：${brief}`,
      '用一个具体例子串联前面的信息，突出最值得记住的细节。',
      '记住这几个重点，接下来可以继续了解。'
    ]
  ];
  const spoken={
    '短视频':[`说到「${subject}」，你最先想到什么？`, '先从眼前这个细节看起。', '换一个角度，刚才容易忽略的地方就变得清晰了。', '把这些细节连起来，就能看见它们之间的关系。', '你还想了解哪一部分？'],
    '短剧':[`「${subject}」的故事，从一个意外的发现开始。`, '她停下脚步，迟疑着伸出手。', '眼前的线索和记忆里并不一样。', '如果现在转身，一切还来得及。可她已经做出了决定。', '门的另一边，传来一声轻响。'],
    '口播':[`今天想和大家聊聊「${subject}」。`, '先从一个常见的疑问说起。', '观察时，可以把最重要的细节单独拿出来，再看看它和整体之间的关系。', '换到具体场景里，这些细节带来的感受会更直观。', '以上就是今天的分享，欢迎继续交流。'],
    '广告创意片':[`关于「${subject}」，第一印象往往藏在细节里。`, '从日常场景出发，感受每一次自然的相遇。', '让目光停留在最值得被看见的地方。', '在光影与细节之间，找到属于自己的感受。', project.goal==='产品销售'?'了解更多，发现适合你的选择。':'记住这一刻，记住这份体验。']
  }[project.type];
  if(spoken) {
    narratives=[
      [direction.hook,...spoken.slice(1)],
      [direction.hook,spoken[1],spoken[2],spoken[3],spoken[4]],
      [direction.hook,spoken[1],spoken[2],spoken[3],spoken[4]]
    ];
  }
  if(project.source==='有文案，需要深化创意' && project.reference) {
    const lines=String(project.reference).replace(/https?:\/\/\S+/g,'').split(/[。！？!?\n]+/).map(s=>trim(s,180)).filter(Boolean);
    if(lines.length) narratives=narratives.map((variant,i)=>variant.map((line,j)=>j===0?direction.hook:(lines[j-1]||line)));
  }
  const variant=Math.max(0,Math.min(2,direction.variant||0));
  let used=0;
  return beats.map((beat,i)=>{
    const seconds=i===beats.length-1?duration-used:Math.round(duration*weights[i]);used+=seconds;
    const visual=[
      `${subject}的关键细节进入画面，突出第一印象`,
      `展示与${subject}有关的环境与主体，交代情境`,
      `围绕制作要求呈现主体动作与关键细节：${brief}`,
      '用画面对比或人物反应强化叙事重点',
      '收束画面，保留清晰的结束信息'
    ][i];
    return {beat,seconds,shot:shots[i],visual,narration:narratives[variant][i],
      prompt:`电影感画面，${shots[i]}，${subject}，${direction.visual}，自然光影，${beat}。画面内容：${visual}。`};
  });
}
const scriptFrom = storyboard => storyboard.map(s=>`【${s.beat} · ${s.seconds}秒】\n${s.narration}`).join('\n\n');

export function makePlan(project) {
  const subject = trim(project.title,35) || '本次项目';
  const type = styles[project.type] ? project.type : '短视频';
  const directions = styles[type].map((style,i)=>({
    title: style, variant:i,
    concept: [
      `围绕「${subject}」用鲜明细节建立第一印象，快速呈现核心价值。`,
      `以一个具体情境展开「${subject}」，让内容通过情绪递进自然呈现。`,
      `将「${subject}」拆解为清晰的信息点，用鲜明观点形成记忆。 `
    ][i],
    hook: [`你可能还没发现「${subject}」的这一面。`, `当「${subject}」遇到一个真实场景，会发生什么？`, `用几个关键细节，看懂「${subject}」。`][i],
    visual: visuals[i]
  }));
  const storyboard=buildStoryboard(project,directions[0]);
  return {directions, selected:0, script:scriptFrom(storyboard), storyboard, analysis:referenceAnalysis(project), mode:'offline'};
}

export function selectDirection(project, index) {
  const plan=project.plan;
  if (!plan?.directions?.[index]) throw new Error('创意方向不存在');
  const direction=plan.directions[index];
  if(plan.mode==='model') {
    const base=plan.baseStoryboard||plan.storyboard;
    const storyboard=base.map((s,i)=>({...s,narration:i===0?direction.hook:s.narration,
      prompt:`画面：${s.visual}。景别：${s.shot}。视觉方向：${direction.visual}。`}));
    return {...plan,baseStoryboard:base,selected:index,storyboard,script:scriptFrom(storyboard),edited:false};
  }
  const storyboard=buildStoryboard(project,{...direction,variant:index});
  return {...plan,selected:index,storyboard,script:scriptFrom(storyboard),edited:false,mode:'offline'};
}

export async function generatePlan(project, useModel=false) {
  if(!useModel) return makePlan(project);
  const {AIVS_AI_BASE_URL:base,AIVS_AI_MODEL:model,AIVS_AI_API_KEY:key}=process.env;
  if(!base || !model || !key) throw new Error('模型接口尚未配置，请使用离线策划模式');
  const example=makePlan(project);
  const response=await fetch(base.replace(/\/$/,'')+'/chat/completions',{
    method:'POST',
    headers:{'Content-Type':'application/json',Authorization:`Bearer ${key}`},
    body:JSON.stringify({model,temperature:.7,response_format:{type:'json_object'},messages:[
      {role:'system',content:'你是一名中文影视创意总监。根据项目资料输出可执行的原创策划。参考给定 JSON 结构，生成3个差异化方向、完整脚本与分镜。分镜秒数总和等于项目时长。不要虚构产品事实。只输出 JSON。'},
      {role:'user',content:JSON.stringify({project:{title:project.title,type:project.type,source:project.source,duration:project.duration,goal:project.goal,brief:project.brief,reference:project.reference},structure:example})}
    ]}),
    signal:AbortSignal.timeout(90000)
  });
  if(!response.ok) throw new Error('模型调用失败，请检查服务状态或使用离线模式');
  const result=await response.json();
  let plan;
  try { plan=JSON.parse(result.choices[0].message.content); } catch { throw new Error('模型返回的策划格式无法识别'); }
  const validDirection=d=>d && ['title','concept','hook','visual'].every(k=>typeof d[k]==='string' && d[k].trim());
  const validShot=s=>s && ['beat','shot','visual','narration','prompt'].every(k=>typeof s[k]==='string' && s[k].trim()) && Number.isFinite(Number(s.seconds)) && Number(s.seconds)>0;
  if(!Array.isArray(plan.directions)||plan.directions.length!==3||!plan.directions.every(validDirection)||!Array.isArray(plan.storyboard)||!plan.storyboard.length||!plan.storyboard.every(validShot)||typeof plan.script!=='string') throw new Error('模型返回的策划结构不完整');
  return {directions:plan.directions,selected:0,script:plan.script,storyboard:plan.storyboard,baseStoryboard:plan.storyboard,analysis:referenceAnalysis(project),mode:'model'};
}
