const icons={
  grid:'<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
  folder:'<path d="M3 7a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
  image:'<rect x="3" y="3" width="18" height="18" rx="3"/><circle cx="8.5" cy="8.5" r="1.5"/><path d="m4 17 5-5 3 3 3-4 6 6"/>',
  orders:'<path d="M6 3h12v18l-3-2-3 2-3-2-3 2z"/><path d="M9 8h6M9 12h6"/>',
  sliders:'<path d="M4 7h8m4 0h4M4 17h4m4 0h8"/><circle cx="14" cy="7" r="2"/><circle cx="10" cy="17" r="2"/>',
  cpu:'<rect x="6" y="6" width="12" height="12" rx="3"/><rect x="9" y="9" width="6" height="6" rx="1"/><path d="M9 3v3m6-3v3M9 18v3m6-3v3M3 9h3m-3 6h3m12-6h3m-3 6h3"/>',
  plus:'<path d="M12 5v14M5 12h14"/>',
  arrow:'<path d="M5 12h14m-6-6 6 6-6 6"/>',
  chevron:'<path d="m9 18 6-6-6-6"/>',
  check:'<path d="m5 12 4 4L19 6"/>',
  link:'<path d="M10 13a4 4 0 0 0 6 .5l3-3a4 4 0 0 0-5.7-5.7l-2 2"/><path d="M14 11a4 4 0 0 0-6-.5l-3 3a4 4 0 0 0 5.7 5.7l2-2"/>',
  layers:'<path d="m12 3 9 5-9 5-9-5zM3 12l9 5 9-5M3 16l9 5 9-5"/>',
  bulb:'<path d="M9 18h6m-5 3h4M8 14a7 7 0 1 1 8 0l-1 2H9z"/>',
  file:'<path d="M6 3h8l5 5v13H6z"/><path d="M14 3v6h5M9 13h7m-7 4h5"/>',
  send:'<path d="m3 11 18-8-8 18-2-8zM11 13 21 3"/>',
  close:'<path d="m6 6 12 12M18 6 6 18"/>',
  upload:'<path d="M12 16V4m-5 5 5-5 5 5"/><path d="M4 16v4h16v-4"/>',
  download:'<path d="M12 4v12m-5-5 5 5 5-5"/><path d="M4 17v3h16v-3"/>',
  back:'<path d="M19 12H5m6-6-6 6 6 6"/>',
  spark:'<path d="m12 2 2.4 7.6L22 12l-7.6 2.4L12 22l-2.4-7.6L2 12l7.6-2.4z"/>',
  search:'<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>',
  refresh:'<path d="M20 8a8 8 0 0 0-14-2L3 9m0-5v5h5m-4 7a8 8 0 0 0 14 2l3-3m0 5v-5h-5"/>',
  wallet:'<rect x="3" y="5" width="18" height="15" rx="3"/><path d="M3 9h18m-5 5h5"/>',
  video:'<rect x="3" y="6" width="13" height="12" rx="2"/><path d="m16 10 5-3v10l-5-3z"/>'
};
const ico=(name,cls='')=>`<svg class="${cls}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${icons[name]||icons.spark}</svg>`;
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const types=['短视频','短剧','口播','广告创意片'];
const typeDescs=['热点 · 知识 · 内容传播','人物 · 情节 · 故事冲突','文案 · 配音 · 字幕','品牌 · 产品 · 商业广告'];
const sources=['网络热门视频解析','自有素材','有构思，无文案','有文案，需要深化创意','直接下达制作任务'];
const sourceIcons=['link','layers','bulb','file','send'];
const goals=['商业获客','流量传播','品牌宣传','故事表达','产品销售'];
const pages=[['workspace','创意工作台','grid'],['projects','项目管理','folder'],['assets','素材中心','image'],['orders','商业订单','orders'],['models','模型与成本','sliders']];
let state={projects:[],assets:[],orders:[],modelReady:false};
let chosenType=0,chosenSource=2,view='workspace',projectId=null,detailTab='方向',drafts=new Map(),filter='',search='',modalAction=null;
const root=document.querySelector('#app'), overlay=document.querySelector('#overlay');
let toastTimer;
function toast(message){
  const el=document.querySelector('#toast');el.textContent=message;el.className='toast-visible';
  clearTimeout(toastTimer);toastTimer=setTimeout(()=>{el.className='';el.textContent='';},3200);
}
async function api(url,method='GET',data){
  const res=await fetch(url,{method,headers:data?{'Content-Type':'application/json'}:undefined,body:data?JSON.stringify(data):undefined});
  const result=await res.json();if(!res.ok)throw new Error(result.error||'操作失败');return result;
}
async function refresh(){state=await api('/api/state');}
function route(){
  const parts=location.hash.replace(/^#\/?/,'').split('/');
  view=pages.some(p=>p[0]===parts[0])?parts[0]:'workspace';
  projectId=view==='projects'&&parts[1]?parts[1]:null;
  detailTab='方向';render();
}
function go(path){const hash='#/'+path;if(location.hash===hash){route();}else location.hash=hash;}
function navButton([id,label,icon]){
  const active=view===id;
  return `<button class="nav-item ${active?'active':''}" data-go="${id}" ${active?'aria-current="page"':''}>${ico(icon)}<span>${label}</span></button>`;
}
function shell(inner){
  const label=pages.find(p=>p[0]===view)?.[1]||'创意工作台';
  return `<div class="shell"><aside class="sidebar">
    <div class="brand"><div class="brand-mark"><img src="/art/mark.svg" alt=""></div><div><div class="brand-name">AIVS</div><div class="brand-sub">VIDEO STUDIO</div></div></div>
    <div class="nav-label">工作空间</div><nav class="nav-list" aria-label="工作空间">${navButton(pages[0])}</nav>
    <div class="nav-sep"></div><div class="nav-label">运营管理</div><nav class="nav-list" aria-label="运营管理">${pages.slice(1).map(navButton).join('')}</nav>
    <div class="sidebar-bottom"><div class="environment"><div class="env-top"><div class="env-icon">${ico('cpu')}</div><div><div class="env-title">本地工作室</div><div class="env-sub">Studio Workspace</div></div></div><div class="env-bottom"><span><i class="dot"></i>运行中</span><span>V1.0</span></div></div></div>
    </aside><main class="main"><header class="topbar"><div class="crumb"><span>工作空间</span>${ico('chevron')}<strong>${label}</strong>${projectId?ico('chevron')+'<strong>项目详情</strong>':''}</div>
    <div class="top-right"><span class="local-pill"><i class="dot"></i>本地模式</span><span class="avatar" title="工作室">A</span></div></header>
    <div class="content">${inner}</div></main></div>`;
}
function typeArt(i){
  const colors=[['#bfaaff','#8066eb','#4930a4'],['#f5a2bd','#b45c86','#713751'],['#96e1ce','#4aaf9e','#28665f'],['#f9c182','#d68a49','#8e4b35']][i];
  const id='ta'+i;
  const shapes=[
    `<g transform="translate(17 9) rotate(-9 50 45)"><rect x="12" y="22" width="66" height="46" rx="8" fill="url(#${id}b)" stroke="${colors[0]}" stroke-width="1.2"/><path d="m78 34 21-11v38L78 51z" fill="url(#${id}c)" stroke="${colors[0]}"/><circle cx="43" cy="45" r="14" fill="#292344" stroke="${colors[0]}" stroke-width="2"/><circle cx="43" cy="45" r="8" fill="url(#${id}b)" stroke="#ddd1ff"/><path d="M23 20v-6h24l7 7" fill="url(#${id}c)" stroke="${colors[0]}"/></g>`,
    `<g transform="translate(13 8) rotate(8 50 45)"><rect x="17" y="20" width="68" height="49" rx="5" fill="url(#${id}c)" stroke="${colors[0]}"/><rect x="26" y="15" width="68" height="49" rx="5" fill="url(#${id}b)" stroke="${colors[0]}"/><path d="M34 26h52M34 54h52" stroke="${colors[0]}" stroke-width="2" stroke-dasharray="5 4"/><path d="m54 32 15 10-15 9z" fill="#ffe0ed"/></g>`,
    `<g transform="translate(16 5) rotate(16 50 45)"><rect x="38" y="10" width="27" height="42" rx="13" fill="url(#${id}b)" stroke="${colors[0]}"/><path d="M42 21h19m-21 6h23m-23 6h23m-21 6h19" stroke="#28675e" stroke-width="2"/><path d="M31 36v5a21 21 0 0 0 42 0v-5M52 62v12m-14 1h28" fill="none" stroke="${colors[0]}" stroke-width="4" stroke-linecap="round"/></g>`,
    `<g transform="translate(20 7)"><path d="m19 32 34-15 32 13-34 16z" fill="${colors[0]}" stroke="#ffe1ad"/><path d="m19 32 32 14v29L19 59z" fill="url(#${id}c)" stroke="${colors[0]}"/><path d="m51 46 34-16v29L51 75z" fill="url(#${id}b)" stroke="${colors[0]}"/><path d="m34 26 32 14v29l-8 4V44L26 29z" fill="#f7c486" opacity=".7"/></g>`
  ][i];
  return `<svg class="type-art" viewBox="0 0 130 92" aria-hidden="true"><defs><linearGradient id="${id}b" x2=".8" y2="1"><stop stop-color="${colors[0]}"/><stop offset=".5" stop-color="${colors[1]}"/><stop offset="1" stop-color="${colors[2]}"/></linearGradient><linearGradient id="${id}c" x2="1" y2="1"><stop stop-color="${colors[1]}"/><stop offset="1" stop-color="${colors[2]}"/></linearGradient><radialGradient id="${id}g"><stop stop-color="${colors[1]}" stop-opacity=".3"/><stop offset="1" stop-color="${colors[1]}" stop-opacity="0"/></radialGradient></defs><ellipse cx="69" cy="45" rx="58" ry="43" fill="url(#${id}g)"/><ellipse cx="68" cy="81" rx="37" ry="5" fill="#090911" opacity=".4"/>${shapes}</svg>`;
}
function sectionHead(title,aside=''){return `<div class="section-head"><div class="section-title"><i class="bar"></i><h2>${title}</h2></div>${aside}</div>`;}
function projectCard(p){
  const art=p.art||['dusk-city.svg','studio-arch.svg','amber-product.svg'][types.indexOf(p.type)%3]||'dusk-city.svg';
  return `<button class="project-card" data-project="${esc(p.id)}"><div class="project-art"><img src="/art/${esc(art)}" alt=""><span class="art-tag">${esc(p.type)}</span></div><div class="project-body"><div class="project-title">${esc(p.title)}</div><div class="project-meta"><span class="status">${esc(p.status)}</span><span>${p.sample?'示例项目':new Date(p.updatedAt).toLocaleDateString('zh-CN')}</span></div></div></button>`;
}
function workspace(){
  return `<section class="hero"><img class="hero-art" src="/art/film-ribbon.svg" alt=""><span class="hero-caption">AIVS / VISUAL ENGINE</span>
    <div class="hero-copy"><div class="eyebrow">CREATIVE WORKSPACE</div><h1>从灵感，到成片。</h1><p>统一管理创意、脚本与分镜，让每一次制作从这里开始。</p>
    <div class="hero-actions"><button class="primary" data-action="new-project">${ico('plus')}新建视频项目</button><button class="secondary" data-go="projects">查看项目${ico('arrow')}</button></div></div></section>
    <section class="section">${sectionHead('选择制作类型','<span class="section-hint">选择本次视频的创作形式</span>')}
    <div class="type-grid">${types.map((t,i)=>`<button class="type-card ${i===chosenType?'selected':''}" data-type="${i}" aria-pressed="${i===chosenType}">${typeArt(i)}<span class="type-index">0${i+1} / TYPE</span><span class="type-name">${t}</span><span class="type-desc">${typeDescs[i]}</span>${i===chosenType?`<span class="selected-tick">${ico('check')}</span>`:''}</button>`).join('')}</div></section>
    <section class="section">${sectionHead('素材与创意入口','<span class="section-hint">从现有资料或想法开始</span>')}
    <div class="source-grid">${sources.map((s,i)=>`<button class="source-card ${i===chosenSource?'selected':''}" data-source="${i}" aria-pressed="${i===chosenSource}"><span class="source-icon">${ico(sourceIcons[i])}</span><span>${s}</span></button>`).join('')}</div></section>
    <section class="section">${sectionHead('最近项目',`<button class="text-link" data-go="projects">全部项目 ${ico('arrow')}</button>`)}
    ${state.projects.length?`<div class="project-grid">${[...state.projects].sort((a,b)=>b.updatedAt.localeCompare(a.updatedAt)).slice(0,3).map(projectCard).join('')}</div>`:empty('folder','还没有项目','新建项目，开始第一份创意策划。','new-project','新建项目')}</section>`;
}
function empty(icon,title,desc,action='',label=''){
  return `<div class="empty">${ico(icon)}<strong>${title}</strong><p>${desc}</p>${action?`<button class="secondary" data-action="${action}">${ico('plus')}${label}</button>`:''}</div>`;
}
function pageHead(title,desc,action=''){return `<div class="page-head"><div><h1>${title}</h1><p>${desc}</p></div>${action}</div>`;}
function projects(){
  const list=state.projects.filter(p=>(!filter||p.type===filter)&&(!search||p.title.toLowerCase().includes(search.toLowerCase())));
  return pageHead('项目管理','查看和管理所有视频制作项目。',`<button class="primary" data-action="new-project">${ico('plus')}新建项目</button>`)+
    `<div class="toolbar"><input id="project-search" placeholder="搜索项目名称" value="${esc(search)}"><select id="type-filter"><option value="">全部类型</option>${types.map(t=>`<option ${t===filter?'selected':''}>${t}</option>`).join('')}</select><span class="muted">共 ${list.length} 个项目</span></div>
    ${list.length?`<div class="project-grid">${list.map(projectCard).join('')}</div>`:empty('folder','暂无匹配项目','调整筛选条件或创建新项目。')}`;
}
function assetPage(){
  return pageHead('素材中心','管理本地上传的视频、图片、音频和文档。',`<button class="primary" data-action="upload">${ico('upload')}上传素材</button>`)+
    (state.assets.length?`<div class="data-list">${state.assets.map(a=>`<div class="data-row"><div><strong>${esc(a.name)}</strong><div class="muted">${(a.size/1024).toFixed(1)} KB · ${esc(a.ext)} · ${new Date(a.createdAt).toLocaleDateString('zh-CN')}</div></div><a class="secondary" href="/api/assets/${esc(a.id)}" download>${ico('download')}下载</a></div>`).join('')}</div>`:empty('image','素材库为空','上传素材后，可在新项目中关联使用。','upload','上传素材'));
}
function ordersPage(){
  return pageHead('商业订单','记录客户委托、报价和交付进度。',`<button class="primary" data-action="new-order">${ico('plus')}新建订单</button>`)+
    (state.orders.length?`<div class="data-list">${state.orders.map(o=>`<div class="data-row"><div><strong>${esc(o.client)}</strong><div class="muted">${esc(state.projects.find(p=>p.id===o.projectId)?.title||'项目')} · ¥${Number(o.quote).toFixed(2)}</div></div><select data-order-status="${esc(o.id)}">${['待确认','制作中','待交付','已完成'].map(s=>`<option ${s===o.status?'selected':''}>${s}</option>`).join('')}</select></div>`).join('')}</div>`:empty('orders','暂无商业订单','为已有项目建立客户订单，跟踪制作与交付。','new-order','新建订单'));
}
function modelsPage(){
  const costs=state.projects.flatMap(p=>p.costs.map(c=>({...c,project:p.title,id:p.id})));
  return pageHead('模型与成本','查看策划引擎状态和项目实际费用。')+
    `<div class="stat-grid"><div class="stat"><span class="muted">策划模式</span><b style="font-size:19px">${state.modelReady?'模型已配置':'离线模板'}</b></div><div class="stat"><span class="muted">费用记录</span><b>${costs.length}</b></div><div class="stat"><span class="muted">累计实际费用</span><b>¥${costs.reduce((a,c)=>a+c.amount,0).toFixed(2)}</b></div></div>
    <div class="panel"><h2 style="margin:0 0 8px;font-size:18px">策划引擎</h2><p class="muted">${state.modelReady?'已配置模型：'+esc(state.modelName):'当前使用本地模板。可在启动服务前设置模型接口环境变量，详见项目 README。'}</p></div>
    <section class="section">${sectionHead('费用明细')}${costs.length?`<div class="data-list">${costs.map(c=>`<div class="data-row"><div><strong>${esc(c.label)}</strong><div class="muted">${esc(c.project)}</div></div><button class="text-link" data-project="${esc(c.id)}">¥${c.amount.toFixed(2)} ${ico('arrow')}</button></div>`).join('')}</div>`:empty('wallet','暂无费用记录','在项目详情的成本页添加实际费用。')}</section>`;
}
function currentProject(){return state.projects.find(p=>p.id===projectId);}
function detail(){
  const p=currentProject();if(!p)return empty('folder','项目不存在','请返回项目管理。');
  const plan=drafts.get(p.id)||p.plan;
  let body='';
  if(detailTab==='方向') body=`<div class="notice">${plan.mode==='model'?'模型生成的策划':'离线模板策划'} · 选择方向会更新脚本和分镜，可继续编辑。</div><div class="direction-grid">${plan.directions.map((d,i)=>`<div class="direction ${plan.selected===i?'chosen':''}"><span class="eyebrow">DIRECTION 0${i+1}</span><h3>${esc(d.title)}</h3><p>${esc(d.concept)}</p><p><strong>开场</strong> · ${esc(d.hook)}</p><p><strong>画面</strong> · ${esc(d.visual)}</p><button class="secondary" data-direction="${i}" ${plan.selected===i?'disabled':''}>${plan.selected===i?'当前方向':'采用此方向'}</button></div>`).join('')}</div>
    ${plan.analysis?`<section class="section">${sectionHead('参考资料分析')}<div class="panel"><p class="muted">${esc(plan.analysis.basis)}</p><p><strong>开场</strong> · ${esc(plan.analysis.hook)}</p><div class="data-list">${plan.analysis.structure.map(s=>`<div class="data-row"><strong>${esc(s.label)}</strong><span class="muted">${esc(s.text)}</span></div>`).join('')}</div><p class="muted">${esc(plan.analysis.takeaway)}</p></div></section>`:''}`;
  if(detailTab==='脚本') body=`<div class="panel"><label class="field"><span>完整脚本</span><textarea id="script-edit" rows="15">${esc(plan.script)}</textarea></label><button class="primary" data-action="save-plan">${ico('check')}保存脚本</button></div>`;
  if(detailTab==='分镜') body=`<div class="section-head"><span class="muted">编辑镜头说明与生成提示词</span><button class="primary" data-action="save-plan">${ico('check')}保存分镜</button></div>${plan.storyboard.map((s,i)=>`<div class="shot-card" data-shot="${i}"><div class="shot-head"><span>镜头 0${i+1}</span><span class="muted">${s.seconds} 秒</span></div><div class="form-grid"><label class="field"><span>叙事阶段</span><input data-prop="beat" value="${esc(s.beat)}"></label><label class="field"><span>景别</span><input data-prop="shot" value="${esc(s.shot)}"></label></div>${[['visual','画面描述'],['narration','旁白 / 台词'],['prompt','生成提示词']].map(([k,l])=>`<label class="field"><span>${l}</span><textarea data-prop="${k}" rows="2">${esc(s[k])}</textarea></label>`).join('')}</div>`).join('')}`;
  if(detailTab==='资料') body=`<div class="panel"><div class="section-head"><strong>项目资料</strong><button class="secondary" data-action="edit-project">编辑资料</button></div><div class="field"><span>制作要求</span><div style="white-space:pre-wrap;line-height:1.7">${esc(p.brief)}</div></div><div class="field"><span>素材入口</span><div>${esc(p.source)}</div></div><div class="field"><span>参考资料</span><div style="white-space:pre-wrap">${esc(p.reference||'未填写')}</div></div><div class="field"><span>关联素材</span><div class="data-list">${p.assetIds.length?p.assetIds.map(id=>state.assets.find(a=>a.id===id)).filter(Boolean).map(a=>`<a href="/api/assets/${a.id}" download>${esc(a.name)}</a>`).join(''):'暂无素材'}</div></div><label class="field"><span>项目状态</span><select id="project-status">${['策划完成','制作中','待审核','已交付'].map(s=>`<option ${p.status===s?'selected':''}>${s}</option>`).join('')}</select></label><button class="secondary" data-action="attach-asset">${ico('upload')}添加素材</button></div>`;
  if(detailTab==='成本') body=`<div class="panel"><div class="section-head"><strong>实际费用 · ¥${p.costs.reduce((a,c)=>a+c.amount,0).toFixed(2)}</strong><button class="secondary" data-action="add-cost">${ico('plus')}记录费用</button></div>${p.costs.length?p.costs.map(c=>`<div class="data-row"><span>${esc(c.label)}</span><strong>¥${c.amount.toFixed(2)}</strong></div>`).join(''):'<p class="muted">暂无费用记录。</p>'}</div>`;
  return `<div class="detail-top"><button class="text-link" data-go="projects">${ico('back')}返回项目</button></div>
    ${pageHead(esc(p.title),`${esc(p.type)} · ${p.duration} 秒 · ${esc(p.goal)}`,`<div class="detail-actions"><button class="secondary" data-action="export">${ico('download')}导出策划</button><button class="secondary" data-action="regenerate">${ico('refresh')}重新策划</button></div>`)}
    <div class="tabs">${['方向','脚本','分镜','资料','成本'].map(t=>`<button class="tab ${t===detailTab?'active':''}" data-tab="${t}">${t==='方向'?'创意方向':t==='资料'?'项目资料':t==='成本'?'成本记录':t}</button>`).join('')}</div>${body}`;
}
function render(){
  const content=view==='workspace'?workspace():view==='projects'?(projectId?detail():projects()):view==='assets'?assetPage():view==='orders'?ordersPage():modelsPage();
  root.innerHTML=shell(content);
}

function options(values,selected){return values.map(v=>`<option value="${esc(v)}" ${v===selected?'selected':''}>${esc(v)}</option>`).join('');}
function field(label,content,help=''){return `<label class="field"><span>${label}</span>${content}${help?`<small>${help}</small>`:''}</label>`;}
function modal(title,body,submitLabel,handler){
  modalAction=handler;
  overlay.innerHTML=`<div class="modal-backdrop"><section class="modal" role="dialog" aria-modal="true" aria-label="${esc(title)}"><form id="modal-form">
    <div class="modal-head"><h2>${title}</h2><button type="button" class="icon-btn" data-action="close-modal" aria-label="关闭">${ico('close')}</button></div>
    <div class="modal-body">${body}</div><div class="modal-foot"><button type="button" class="secondary" data-action="close-modal">取消</button><button class="primary" type="submit">${submitLabel}</button></div>
    </form></section></div>`;
  requestAnimationFrame(()=>overlay.querySelector('input:not([type=file]),textarea,select,button[type=submit]')?.focus());
}
function closeModal(){overlay.innerHTML='';modalAction=null;}
function referenceHelp(source){
  return ['可填写视频链接、字幕或内容摘要。链接仅作来源记录，分析需要提供字幕或摘要。','填写素材说明、授权情况或拍摄要求。','可补充目标受众、场景和风格。','请粘贴需要深化的原文或脚本。','可补充交付要求与限制。'][sources.indexOf(source)]||'';
}
function newProject(){
  const body=`<div class="form-grid">
    ${field('制作类型',`<select name="type">${options(types,types[chosenType])}</select>`)}
    ${field('视频时长',`<select name="duration">${[15,30,60,90,120].map(n=>`<option value="${n}" ${n===60?'selected':''}>${n} 秒</option>`).join('')}</select>`)}
    </div><div class="form-grid">
    ${field('素材与创意入口',`<select name="source" id="source-select">${options(sources,sources[chosenSource])}</select>`)}
    ${field('制作目标',`<select name="goal">${options(goals,goals[0])}</select>`)}
    </div>
    ${field('项目名称', '<input name="title" maxlength="60" placeholder="留空时根据制作要求命名">')}
    ${field('创意或制作要求','<textarea name="brief" required maxlength="10000" placeholder="描述你的构思、目标受众、产品特点或希望呈现的效果"></textarea>')}
    ${field('参考资料','<textarea name="reference" id="reference-input" rows="3" placeholder="链接、字幕、原文或补充资料"></textarea>',`<span id="reference-help">${referenceHelp(sources[chosenSource])}</span>`)}
    ${field('上传素材','<input name="files" type="file" multiple accept=".png,.jpg,.jpeg,.webp,.mp4,.mov,.mp3,.wav,.pdf,.txt">','支持图片、视频、音频、PDF 和文本。单个文件不超过 15 MB。')}
    ${state.assets.length?field('关联已有素材',`<select name="existing" multiple size="3">${state.assets.map(a=>`<option value="${a.id}">${esc(a.name)}</option>`).join('')}</select>`,'按住 Ctrl 可多选。'):''}
    ${state.modelReady?'<label class="check-line"><input type="checkbox" name="useModel">使用已配置的模型生成策划</label><div class="notice">选择模型后，项目名称、要求和参考文字会发送至配置的模型服务商。</div>':'<div class="notice">当前使用离线模板生成策划。可在模型与成本页面查看配置说明。</div>'}`;
  modal('新建视频项目',body,'创建并生成策划',async form=>{
    const f=new FormData(form), ids=f.getAll('existing');
    for(const file of f.getAll('files')) if(file.size) ids.push((await uploadFile(file)).id);
    const p=await api('/api/projects','POST',{title:f.get('title'),type:f.get('type'),source:f.get('source'),duration:Number(f.get('duration')),goal:f.get('goal'),brief:f.get('brief'),reference:f.get('reference'),assetIds:ids,useModel:f.has('useModel')});
    await refresh();closeModal();toast('项目已创建，策划已生成');go('projects/'+p.id);
  });
}
function editProject(){
  const p=currentProject();if(!p)return;
  const body=field('项目名称',`<input name="title" required maxlength="60" value="${esc(p.title)}">`)+
    `<div class="form-grid">${field('制作类型',`<select name="type">${options(types,p.type)}</select>`)}
    ${field('视频时长',`<select name="duration">${[15,30,60,90,120].map(n=>`<option value="${n}" ${n===p.duration?'selected':''}>${n} 秒</option>`).join('')}</select>`)}</div>
    <div class="form-grid">${field('素材与创意入口',`<select name="source">${options(sources,p.source)}</select>`)}
    ${field('制作目标',`<select name="goal">${options(goals,p.goal)}</select>`)}</div>
    ${field('制作要求',`<textarea name="brief" required>${esc(p.brief)}</textarea>`)}
    ${field('参考资料',`<textarea name="reference">${esc(p.reference)}</textarea>`)}
    <div class="notice">保存资料后，现有脚本和分镜会保留。需要更新策划时可使用「重新策划」。</div>`;
  modal('编辑项目资料',body,'保存资料',async form=>{
    const fields=Object.fromEntries(new FormData(form));
    await api('/api/projects/'+p.id,'PATCH',{fields});await refresh();closeModal();render();toast('项目资料已保存');
  });
}
function readFile(file){
  return new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(String(reader.result).split(',')[1]);reader.onerror=()=>reject(new Error('读取文件失败'));reader.readAsDataURL(file);});
}
async function uploadFile(file,projectId=''){
  if(file.size>15*1024*1024)throw new Error('单个素材不能超过 15 MB');
  return api('/api/assets','POST',{name:file.name,base64:await readFile(file),projectId});
}
function uploadModal(attach=false){
  modal(attach?'添加项目素材':'上传素材',field('选择文件','<input type="file" name="files" required multiple accept=".png,.jpg,.jpeg,.webp,.mp4,.mov,.mp3,.wav,.pdf,.txt">','单个文件不超过 15 MB。'),'上传',async form=>{
    for(const file of new FormData(form).getAll('files'))if(file.size)await uploadFile(file,attach?projectId:'');
    await refresh();closeModal();render();toast('素材已保存');
  });
}
function orderModal(){
  if(!state.projects.length){toast('请先创建项目');return;}
  modal('新建商业订单',field('客户名称','<input name="client" required maxlength="80" placeholder="输入客户或企业名称">')+
    field('关联项目',`<select name="projectId">${state.projects.map(p=>`<option value="${p.id}">${esc(p.title)}</option>`).join('')}</select>`)+
    field('报价（元）','<input name="quote" type="number" min="0" step=".01" required placeholder="输入报价">'),'保存订单',async form=>{
      const f=new FormData(form);await api('/api/orders','POST',Object.fromEntries(f));await refresh();closeModal();render();toast('订单已保存');
    });
}
function costModal(){
  modal('记录实际费用',field('费用名称','<input name="label" required maxlength="80" placeholder="例如 视频生成、配音、人工">')+
    field('金额（元）','<input name="amount" type="number" min=".01" step=".01" required>'),'保存费用',async form=>{
      await api('/api/projects/'+projectId+'/costs','POST',Object.fromEntries(new FormData(form)));await refresh();closeModal();render();toast('费用已记录');
    });
}
function confirmReplace(action,description){
  modal('更新策划',`<p style="line-height:1.7;color:#c7c5d7;margin:0">${description}</p>`,'继续更新',async()=>{await action();closeModal();});
}
function regenerateModal(){
  modal('重新生成策划',`<div class="notice">重新生成会替换当前创意方向、脚本和分镜。建议先导出需要保留的版本。</div>
    ${field('策划模式',`<select name="mode"><option value="offline">离线模板</option>${state.modelReady?'<option value="model">已配置的模型</option>':''}</select>`)}`,'重新生成',async form=>{
      await api('/api/projects/'+projectId+'/regenerate','POST',{useModel:new FormData(form).get('mode')==='model'});
      drafts.delete(projectId);await refresh();closeModal();detailTab='方向';render();toast('策划已更新');
    });
}
function markDraft(){
  const p=currentProject();if(!p)return null;
  if(!drafts.has(p.id))drafts.set(p.id,structuredClone(p.plan));
  return drafts.get(p.id);
}
async function savePlan(){
  const p=currentProject();if(!p)return;
  const plan=drafts.get(p.id)||p.plan;
  await api('/api/projects/'+p.id,'PATCH',{plan});drafts.delete(p.id);await refresh();render();toast('策划修改已保存');
}
async function chooseDirection(index){
  const execute=async()=>{
    await api('/api/projects/'+projectId+'/direction','POST',{index});
    drafts.delete(projectId);await refresh();render();toast('已采用创意方向');
  };
  const p=currentProject();
  if(drafts.has(projectId)||p?.plan.edited)confirmReplace(execute,'采用新方向会更新当前脚本和分镜。已编辑的内容将被替换。');
  else await execute();
}
function exportPlan(){
  const p=currentProject();if(!p)return;
  const plan=drafts.get(p.id)||p.plan;
  const md=[`# ${p.title}`,`类型：${p.type} ｜ 时长：${p.duration} 秒 ｜ 目标：${p.goal}`,`## 制作要求\n\n${p.brief}`,
    `## 创意方向\n\n${plan.directions.map((d,i)=>`${i===plan.selected?'✓ ':''}${d.title}\n\n${d.concept}\n\n开场：${d.hook}\n\n画面：${d.visual}`).join('\n\n')}`,
    `## 脚本\n\n${plan.script}`,`## 分镜\n\n${plan.storyboard.map((s,i)=>`### 镜头 ${i+1} · ${s.seconds} 秒\n\n${s.beat} / ${s.shot}\n\n画面：${s.visual}\n\n台词：${s.narration}\n\n提示词：${s.prompt}`).join('\n\n')}`].join('\n\n');
  const url=URL.createObjectURL(new Blob([md],{type:'text/markdown;charset=utf-8'}));
  const a=document.createElement('a');a.href=url;a.download=p.title.replace(/[\\/:*?"<>|]/g,'_')+'.md';a.click();URL.revokeObjectURL(url);toast('策划已导出');
}
document.addEventListener('click',async e=>{
  const el=e.target.closest('button,[data-project]');if(!el)return;
  try{
    if(el.dataset.go){filter='';search='';go(el.dataset.go);return;}
    if(el.dataset.project){go('projects/'+el.dataset.project);return;}
    if(el.dataset.type!==undefined){chosenType=Number(el.dataset.type);render();return;}
    if(el.dataset.source!==undefined){chosenSource=Number(el.dataset.source);render();return;}
    if(el.dataset.tab){detailTab=el.dataset.tab;render();return;}
    if(el.dataset.direction!==undefined){await chooseDirection(Number(el.dataset.direction));return;}
    switch(el.dataset.action){
      case 'new-project':newProject();break;
      case 'close-modal':closeModal();break;
      case 'upload':uploadModal();break;
      case 'attach-asset':uploadModal(true);break;
      case 'edit-project':editProject();break;
      case 'new-order':orderModal();break;
      case 'add-cost':costModal();break;
      case 'save-plan':await savePlan();break;
      case 'regenerate':regenerateModal();break;
      case 'export':exportPlan();break;
    }
  }catch(err){toast(err.message);}
});
document.addEventListener('submit',async e=>{
  if(e.target.id!=='modal-form')return;
  e.preventDefault();const action=modalAction;if(!action)return;
  const button=e.target.querySelector('[type=submit]');const old=button.textContent;button.disabled=true;button.textContent='处理中…';
  try{await action(e.target);}catch(err){toast(err.message);}finally{if(button.isConnected){button.disabled=false;button.textContent=old;}}
});
document.addEventListener('input',e=>{
  const el=e.target;
  if(el.id==='project-search'){
    search=el.value;const pos=el.selectionStart;render();const input=document.querySelector('#project-search');input.focus();input.setSelectionRange(pos,pos);return;
  }
  if(el.id==='script-edit'){const plan=markDraft();if(plan)plan.script=el.value;return;}
  if(el.dataset.prop){const plan=markDraft(), i=Number(el.closest('[data-shot]').dataset.shot);if(plan)plan.storyboard[i][el.dataset.prop]=el.value;}
});
document.addEventListener('change',async e=>{
  const el=e.target;
  try{
    if(el.id==='source-select'){document.querySelector('#reference-help').textContent=referenceHelp(el.value);}
    if(el.id==='type-filter'){filter=el.value;render();}
    if(el.id==='project-status'){await api('/api/projects/'+projectId,'PATCH',{status:el.value});await refresh();render();toast('项目状态已更新');}
    if(el.dataset.orderStatus){await api('/api/orders/'+el.dataset.orderStatus,'PATCH',{status:el.value});await refresh();render();toast('订单状态已更新');}
  }catch(err){toast(err.message);await refresh();render();}
});
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&overlay.firstChild)closeModal();});
window.addEventListener('hashchange',route);
try{await refresh();route();}catch(err){root.innerHTML=`<div class="content"><div class="empty"><strong>工作室连接失败</strong><p>${esc(err.message)}</p><button class="secondary" onclick="location.reload()">重新连接</button></div></div>`;}
