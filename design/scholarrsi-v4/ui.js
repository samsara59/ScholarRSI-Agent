'use strict';
const $=s=>document.querySelector(s);
const esc=v=>String(v??'').replace(/[<>&"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function ic(n,size=17){if(!glyphs[n]) throw Error('Unknown icon '+n);return `<svg class="ico" aria-hidden="true" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round">${glyphs[n]}</svg>`}
const btn=(a,t,i='',cls='btn',attr='')=>`<button type="button" data-a="${esc(a)}" class="${cls}" ${attr}>${i?ic(i,16):''}${t}</button>`;
const link=(a,t,i)=>btn(a,t,i,'textbtn');
const primary=(a,t,i,attr)=>btn(a,t,i,'btn primary',attr);
const ib=(a,i,title)=>btn(a,'',i,'icon',`aria-label="${title}" title="${title}"`);
const tile=(i,tone='blue')=>`<span class="tile ${tone}">${ic(i,18)}</span>`;
const tag=(t,tone='')=>`<span class="badge ${tone}">${esc(t)}</span>`;
const head=(t,d='',a='')=>`<div class="heading"><div><h1>${t}</h1>${d?`<p>${d}</p>`:''}</div><div class="controls">${a}</div></div>`;
const section=(t,a='',n='')=>`<div class="sectionhead"><h2>${t} ${n!==''?`<span class="num">${n}</span>`:''}</h2>${a}</div>`;
const line=(a,t,d,i,tone='blue',end='',extra='')=>btn(a,`${tile(i,tone)}<span class="grow"><span class="rowtitle">${esc(t)}</span><span class="subtitle">${esc(d)}</span></span>${end}<span class="quiet">${ic('ChevronRight',15)}</span>`,'','entry '+extra);
const tabs=(options,selected,prefix='tab')=>`<div class="tabs">${options.map(([k,t])=>btn(prefix+':'+k,t,'',k===selected?'active':'',`aria-pressed="${k===selected}"`)).join('')}</div>`;
const field=(t,k,v='',long=false,required=true)=>`<label><span>${esc(t)}</span>${long?`<textarea name="${k}" ${required?'required':''} maxlength="160000">${esc(v)}</textarea>`:`<input name="${k}" value="${esc(v)}" ${required?'required':''} maxlength="115">`}</label>`;
const select=(t,k,opts,v)=>`<label><span>${t}</span><select name="${k}">${opts.map(([key,n])=>`<option value="${esc(key)}" ${key===v?'selected':''}>${esc(n)}</option>`).join('')}</select></label>`;
const checks=(items,key)=>items.map((q,i)=>`<label class="check"><input type="checkbox" data-check="${key}-${i}" ${st.checks[key+'-'+i]?'checked':''}><span>${esc(q)}</span></label>`).join('');
const empty=t=>`<div class="empty">${esc(t)}</div>`;
const mark=`<svg width="30" height="30" viewBox="0 0 32 32" aria-hidden="true"><path fill="#95a4ff" d="M3 7 16 1l13 6-13 7z"/><path fill="#4e5bda" d="M2 10l12.5 6.6V31L2 24.2z"/><path fill="#29388e" d="M30 10l-12.5 6.6V31L30 24.2z"/><path d="M15 18 2 11V7.8l13 6.6zM17 18l13-7V7.8l-13 6.6z" fill="#f7f8fc"/></svg>`;
function terrain(){
 let waves='',dots='';
 for(let j=0;j<=44;j++){
  const y=68+j*3.3;
  const p=x=>y+17*Math.sin(x/53+j/15)+11*Math.cos(x/32-j/13)-64*Math.exp(-Math.pow((x-325-j*1.8)/76,2))+j*.48;
  let d='';for(let x=0;x<=520;x+=4)d+=(x?' L':'M')+x+' '+p(x).toFixed(1);
  waves+=`<path d="${d}" stroke="url(#ink)" opacity="${.64-j*.006}" stroke-width="1.05" fill="none"/>`;
  if([4,14,21,27,37].includes(j)){
   const x=({4:329,14:436,21:260,27:370,37:187})[j],v=p(x);
   dots+=`<circle cx="${x}" cy="${v}" r="8" fill="#5a65cf" opacity=".16"/><circle cx="${x}" cy="${v}" r="4" stroke="#f5f7ff" stroke-width="1.7" fill="#4859da"/>`;
  }
 }
 return `<svg aria-hidden="true" viewBox="0 0 480 230" preserveAspectRatio="none" class="terrain"><defs><linearGradient id="ink"><stop stop-color="#a9baff"/><stop offset=".48" stop-color="#6377db"/><stop offset=".8" stop-color="#475fda"/><stop offset="1" stop-color="#7789f1"/></linearGradient><pattern id="points" width="14" height="14" patternUnits="userSpaceOnUse"><circle cx="7" cy="7" r=".8" fill="#929ddb" opacity=".52"/></pattern></defs><rect width="480" height="230" fill="url(#points)"/>${waves+ dots}</svg>`
}
