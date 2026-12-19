import { mkdir, writeFile } from 'node:fs/promises';

const out = new URL('../public/art/', import.meta.url);
await mkdir(out, { recursive: true });
const tau = 2 * Math.PI;
const add = (a,b) => a.map((v,i)=>v+b[i]);
const sub = (a,b) => a.map((v,i)=>v-b[i]);
const mul = (a,k) => a.map(v=>v*k);
const dot = (a,b) => a.reduce((s,v,i)=>s+v*b[i],0);
const cross = (a,b) => [a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
const unit = a => mul(a,1/(Math.hypot(...a)||1));
function rotate([x,y,z]) {
  let a=.66; [y,z]=[y*Math.cos(a)-z*Math.sin(a),y*Math.sin(a)+z*Math.cos(a)];
  a=-.39; [x,z]=[x*Math.cos(a)+z*Math.sin(a),-x*Math.sin(a)+z*Math.cos(a)];
  a=-.32; [x,y]=[x*Math.cos(a)-y*Math.sin(a),x*Math.sin(a)+y*Math.cos(a)];
  return [x,y,z];
}
function point(t,u) {
  const r=1.82 + .12*Math.sin(3*t);
  return rotate([(r+u*Math.cos(t/2))*Math.cos(t),(r+u*Math.cos(t/2))*Math.sin(t)*.92,u*Math.sin(t/2)]);
}
function project(p) {
  const f=7.5/(7.5-p[2]); return [360+p[0]*116*f,184-p[1]*94*f];
}
const fmt = p => project(p).map(v=>v.toFixed(1)).join(',');
const light=unit([-.55,.75,1.2]), rim=unit([.7,.3,.6]);
function shade(t,u,kind) {
  const p=point(t,u), dt=sub(point(t+.001,u),p), du=sub(point(t,u+.001),p);
  let n=unit(cross(dt,du)); if(n[2]<0) n=mul(n,-1);
  const diffuse=Math.max(0,dot(n,light)), spec=Math.pow(Math.max(0,dot(n,unit([-.26,.38,1]))),15);
  const r=Math.pow(Math.max(0,dot(n,rim)),5);
  let c=[35+diffuse*95+spec*105+r*28,20+diffuse*50+spec*94+r*23,84+diffuse*145+spec*37+r*55];
  if(kind==='hole') c=c.map((v,i)=>v*.19+[6,4,17][i]);
  if(kind==='edge') c=c.map((v,i)=>Math.min(255,v*1.18+[25,20,20][i]));
  return `rgb(${c.map(v=>Math.min(255,Math.round(v))).join(',')})`;
}
const faces=[];
function face(t0,t1,u0,u1,kind='body') {
  const ps=[point(t0,u0),point(t1,u0),point(t1,u1),point(t0,u1)];
  const z=ps.reduce((s,p)=>s+p[2],0)/4 + (kind==='hole'?.008:kind==='edge'?.004:0);
  const fill=shade((t0+t1)/2,(u0+u1)/2,kind);
  faces.push({z,svg:`<polygon points="${ps.map(fmt).join(' ')}" fill="${fill}" stroke="${fill}" stroke-width=".55" stroke-linejoin="round"/>`});
}
const n=230, width=.53;
for(let i=0;i<n;i++) for(let j=0;j<12;j++) {
  let u0=-width+2*width*j/12, u1=-width+2*width*(j+1)/12;
  face(tau*i/n,tau*(i+1)/n,u0,u1,j===0||j===11?'edge':'body');
}
for(let i=0;i<58;i++) for(const u of [-.425,.425]) {
  const t=tau*i/58; face(t+.013,t+.065,u-.046,u+.046,'hole');
}
faces.sort((a,b)=>a.z-b.z);
let rings='';
for(let i=0;i<7;i++) rings+=`<ellipse cx="365" cy="188" rx="${215+i*13}" ry="${74+i*10}" transform="rotate(-17 365 188)" fill="none" stroke="#a68cff" stroke-opacity="${.09-i*.008}" stroke-width=".7"/>`;
const hero=`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 720 370"><defs><radialGradient id="gl"><stop stop-color="#7954fc" stop-opacity=".42"/><stop offset=".5" stop-color="#5135ae" stop-opacity=".18"/><stop offset="1" stop-color="#211740" stop-opacity="0"/></radialGradient><filter id="blur"><feGaussianBlur stdDeviation="16"/></filter></defs><ellipse cx="365" cy="180" rx="310" ry="175" fill="url(#gl)"/><ellipse cx="366" cy="300" rx="176" ry="19" fill="#090817" opacity=".65" filter="url(#blur)"/>${rings}<g opacity=".55">${Array.from({length:43},(_,i)=>`<circle cx="${(i*137+57)%690+15}" cy="${(i*73+21)%332+15}" r="${i%6===0?1.6:.8}" fill="#b6a4ff"/>`).join('')}</g>${faces.map(f=>f.svg).join('')}</svg>`;
await writeFile(new URL('film-ribbon.svg',out),hero);

const defs=`<defs><linearGradient id="sky" x2="0.8" y2="1"><stop stop-color="#1c1536"/><stop offset=".54" stop-color="#6a3e85"/><stop offset="1" stop-color="#ee9b8e"/></linearGradient><linearGradient id="floor" x2="0" y2="1"><stop stop-color="#5f4273"/><stop offset="1" stop-color="#19152d"/></linearGradient><radialGradient id="sun"><stop stop-color="#ffe1b3"/><stop offset=".72" stop-color="#f6a28d"/><stop offset="1" stop-color="#e17a80"/></radialGradient></defs>`;
const wrap=(body)=>`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 480 250" preserveAspectRatio="xMidYMid slice">${defs}${body}</svg>`;
await writeFile(new URL('dusk-city.svg',out),wrap(`<rect width="480" height="250" fill="url(#sky)"/><circle cx="319" cy="104" r="48" fill="url(#sun)"/><path d="M0 175L48 139 92 162 145 116 202 157 250 142 309 168 370 133 480 160V250H0Z" fill="#644264"/><path d="M0 203L30 183 52 191 52 132 75 132 75 185 103 177 103 153 125 153 125 180 149 171 149 142 166 142 166 178 193 162 193 151 214 151 214 187 251 178 251 148 274 148 274 174 309 163 309 151 336 151 336 173 361 164 361 136 385 136 385 169 414 151 414 133 444 133 444 159 480 148V250H0Z" fill="#30243e"/><path d="M0 226Q100 189 187 209T350 197T480 190V250H0Z" fill="#191628"/>`));
await writeFile(new URL('studio-arch.svg',out),wrap(`<rect width="480" height="250" fill="#263e4a"/><path d="M0 0H480L311 71H175Z" fill="#526670"/><path d="M0 0L175 71V164L0 250Z" fill="#344954"/><path d="M480 0L311 71V164L480 250Z" fill="#1c343f"/><path d="M0 250L175 164H311L480 250Z" fill="url(#floor)"/><rect x="175" y="71" width="136" height="93" fill="#9cc0bc"/><rect x="196" y="80" width="95" height="84" fill="#b6d4c5"/>${[0,1,2,3].map(i=>`<path d="M${i*39} 0L${175+i*6} ${71-i*3}V${164+i*2}L${i*39} 250" fill="none" stroke="#89a2a5" stroke-width="2" opacity=".45"/>`).join('')}<path d="M0 250L196 164M480 250L291 164" stroke="#b3d8cd" stroke-width="2" opacity=".5"/>`));
await writeFile(new URL('amber-product.svg',out),wrap(`<defs><radialGradient id="b"><stop stop-color="#b67540"/><stop offset="1" stop-color="#382133"/></radialGradient><linearGradient id="p"><stop stop-color="#693b22"/><stop offset=".2" stop-color="#cc8244"/><stop offset=".48" stop-color="#f3b866"/><stop offset=".78" stop-color="#9b552d"/><stop offset="1" stop-color="#5b3024"/></linearGradient></defs><rect width="480" height="250" fill="url(#b)"/><path d="M0 205Q200 191 480 205V250H0Z" fill="#58372c"/><ellipse cx="255" cy="213" rx="86" ry="12" fill="#36212a" opacity=".6"/><rect x="217" y="60" width="65" height="30" rx="5" fill="#251c23"/><path d="M220 86Q204 93 203 112L197 192Q197 205 212 207H289Q303 205 301 190L295 112Q294 94 278 86Z" fill="url(#p)"/><rect x="209" y="130" width="80" height="44" rx="2" fill="#e6ca99"/><path d="M225 143H273M234 150H265M229 161H269" stroke="#805633" stroke-width="2"/>`));
console.log('Artwork written to public/art');
