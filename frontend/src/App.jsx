import {useEffect,useRef,useState} from 'react'
const NAV=[['overview','Overview'],['gap','Gap Atlas'],['discovery','Discovery'],['tasks','Tasks'],['gauntlet','Mutant Gauntlet'],['validation','Validation'],['ledger','Evidence Ledger'],['reports','Reports']]
const SAMPLE=new URLSearchParams(location.search).has('sample')
const canon=v=>v&&typeof v=='object'?Array.isArray(v)?'['+v.map(canon).join(',')+']':'{'+Object.keys(v).sort().map(k=>JSON.stringify(k)+':'+canon(v[k])).join(',')+'}':JSON.stringify(v)
async function sha(s){const b=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(s));return [...new Uint8Array(b)].map(x=>x.toString(16).padStart(2,'0')).join('')}
async function verify(L){let prev='';const bad=[];for(const e of L){const {hash,...r}=e;if(e.prev_hash!==prev||await sha(prev+canon(r))!==hash)bad.push(e.id);prev=hash}return bad}
const Empty=({what})=><div className="empty"><b>No {what} yet</b><span>Run the pipeline and export results to <code>public/data/pipeline.json</code>.</span></div>
const Stat=({k,v,ok})=><div className="stat"><small>{k}</small><strong className={ok===false?'bad':ok?'ok':''}>{v??'—'}</strong></div>
const T=({h,children})=><div className="wrap"><table><thead><tr>{h.map(x=><th key={x}>{x}</th>)}</tr></thead><tbody>{children}</tbody></table></div>
const Mark=({v})=><span className={v?'ok':'bad'}>{v?'✓':'✗'}</span>
function Particles(){const r=useRef();useEffect(()=>{const c=r.current,x=c.getContext('2d');let w,h,id,m={x:-999,y:-999};const P=[];const rs=()=>{w=c.width=c.offsetWidth;h=c.height=c.offsetHeight};rs()
for(let i=0;i<90;i++)P.push({x:Math.random()*w,y:Math.random()*h,vx:(Math.random()-.5)*.3,vy:(Math.random()-.5)*.3})
const f=()=>{x.clearRect(0,0,w,h);P.forEach((p,i)=>{p.x=(p.x+p.vx+w)%w;p.y=(p.y+p.vy+h)%h;const dx=p.x-m.x,dy=p.y-m.y,d=Math.hypot(dx,dy);if(d>0&&d<120){p.x+=dx/d*1.5;p.y+=dy/d*1.5}
x.fillStyle='#c8ff4d';x.fillRect(p.x,p.y,2,2);for(let j=i+1;j<P.length;j++){const q=P[j],e=Math.hypot(p.x-q.x,p.y-q.y);if(e<90){x.strokeStyle=`rgba(200,255,77,${.15*(1-e/90)})`;x.beginPath();x.moveTo(p.x,p.y);x.lineTo(q.x,q.y);x.stroke()}}});id=requestAnimationFrame(f)};f()
const mm=e=>{const b=c.getBoundingClientRect();m={x:e.clientX-b.left,y:e.clientY-b.top}};addEventListener('mousemove',mm);addEventListener('resize',rs)
return()=>{cancelAnimationFrame(id);removeEventListener('mousemove',mm);removeEventListener('resize',rs)}},[]);return <canvas ref={r} className="fx"/>}
function Overview({d,bad}){const s=d?.summary||{},t=d?.tasks||[],ok=t.filter(k=>k.validation&&k.validation.nop===0&&k.validation.oracle===1).length
return<><section className="hero"><Particles/><div><p className="eyebrow">Innodata AI Hackathon · Track 1</p><h1>Every task<br/>ships its proof.</h1><p className="lead">Evidence → requirement → test → mutant → tamper-evident run record.</p></div></section>
{d?<div className="stats"><Stat k="Repository" v={s.repo}/><Stat k="Base commit" v={s.base_commit?.slice(0,12)}/><Stat k="Tasks" v={t.length}/><Stat k="Harbor validated" v={t.length?`${ok}/${t.length}`:null} ok={t.length?ok===t.length:undefined}/><Stat k="Ledger" v={bad==null?'—':bad.length?`${bad.length} broken`:'verified'} ok={bad==null?undefined:!bad.length}/></div>:<Empty what="pipeline results"/>}</>}
function Gap({d}){const g=d.gap||[],[i,setI]=useState(0);if(!g.length)return<Empty what="Gap Atlas"/>;const s=g[i]||g[0]
return<><h2>Gap Atlas</h2><div className="tiles">{g.map((m,k)=><button key={m.module} className={'tile'+(k===i?' on':'')} style={{'--d':m.density}} onClick={()=>setI(k)}><b>{m.module}</b><small>{(m.evidence||[]).length} evidence · {Math.round(m.density*100)}% gap density</small></button>)}</div>
<T h={['Type','Location','Why it matters']}>{(s.evidence||[]).map((e,k)=><tr key={k}><td>{e.type}</td><td className="mono">{e.file}:{e.line}</td><td>{e.reason}</td></tr>)}</T></>}
function Discovery({d}){const c=d.candidates||[],S=d.similarity;if(!c.length)return<Empty what="candidates"/>
return<><h2>Feature Discovery</h2><T h={['ID','Candidate','Category','Status','Reason / provenance']}>{c.map(x=><tr key={x.id}><td>{x.id}</td><td>{x.title}</td><td>{x.category}</td><td><span className={'pill '+x.status}>{x.status}</span></td><td>{x.reason}</td></tr>)}</T>
{S&&<><h3>Similarity of selected tasks</h3><div className="hm" style={{gridTemplateColumns:`auto repeat(${S.labels.length},1fr)`}}><i/>{S.labels.map(l=><small key={l}>{l}</small>)}{S.matrix.flatMap((r,i)=>[<small key={'l'+i}>{S.labels[i]}</small>,...r.map((v,j)=><span key={i+'-'+j} style={{'--d':v}}>{v.toFixed(2)}</span>)])}</div></>}</>}
function Tasks({d}){const t=d.tasks||[];if(!t.length)return<Empty what="tasks"/>
return<><h2>Generated Tasks</h2>{t.map(k=><section className="card" key={k.id}><header><h3>{k.id} · {k.title}</h3><span className="pill">{k.category}</span></header><p className="mono">{(k.modules||[]).join(' · ')}</p><T h={['Req','Requirement']}>{(k.requirements||[]).map(r=><tr key={r.id}><td className="mono">{r.id}</td><td>{r.text}</td></tr>)}</T>{k.passport&&<a href={k.passport}>Task Passport</a>}</section>)}</>}
function Gauntlet({d}){const t=(d.tasks||[]).filter(x=>x.gauntlet);if(!t.length)return<Empty what="gauntlet results"/>
return<><h2>Mutant Gauntlet</h2>{t.map(k=>{const g=k.gauntlet,r=g.rows.filter(x=>x.killed).length/g.rows.length
return<section className="card" key={k.id}><header><h3>{k.id} · {k.title}</h3><span className={'pill '+(r>=.8?'ok':'bad')}>{Math.round(r*100)}% killed</span></header><div className="bar"><i style={{width:r*100+'%'}}/></div>
<T h={['Requirement','Tests','Mutant','Killed']}>{g.rows.map(x=><tr key={x.req}><td className="mono">{x.req}</td><td className="mono">{(x.tests||[]).join(', ')||'—'}</td><td>{x.mutant}</td><td><Mark v={x.killed}/></td></tr>)}</T><small>Flakiness (3 Oracle runs): {g.flaky}</small></section>})}</>}
function Validation({d}){const t=(d.tasks||[]).filter(x=>x.validation);if(!t.length)return<Empty what="Harbor results"/>
return<><h2>Harbor Validation</h2><T h={['Task','NOP reward','Oracle reward','Expected','Ledger entry']}>{t.map(k=>{const v=k.validation;return<tr key={k.id}><td>{k.id} · {k.title}</td><td>{v.nop}</td><td>{v.oracle}</td><td><Mark v={v.nop===0&&v.oracle===1}/></td><td className="mono">#{v.ledger_id}</td></tr>})}</T></>}
function Ledger({d,bad,run}){const L=d.ledger||[];if(!L.length)return<Empty what="ledger entries"/>
return<><h2>Evidence Ledger</h2><p><button className="btn" onClick={run}>Verify chain</button> <span className={bad==null?'':bad.length?'bad':'ok'}>{bad==null?'Not verified':bad.length?`Mismatch at entries: ${bad.join(', ')}`:`All ${L.length} entries verified`}</span></p>
<T h={['#','Time','Command','Exit','Hash']}>{L.map(e=><tr key={e.id}><td>{e.id}</td><td className="mono">{e.ts}</td><td className="mono">{e.command}</td><td>{e.exit_code}</td><td className="mono">{e.hash.slice(0,16)}…</td></tr>)}</T></>}
function Reports(){const base=SAMPLE?'/sample/':'/data/';return<><h2>Reports</h2><div className="cards">{[['report.json','JSON report'],['report.md','Markdown report'],['tasks.zip','Task packages (zip)']].map(([f,n])=><a key={f} className="card" href={base+f}>{n}<br/><small className="mono">{base+f}</small></a>)}</div></>}
export default function App(){const [p,setP]=useState(location.hash.slice(1)||'overview'),[d,setD]=useState(null),[bad,setBad]=useState(null)
useEffect(()=>{const h=()=>setP(location.hash.slice(1)||'overview');addEventListener('hashchange',h);return()=>removeEventListener('hashchange',h)},[])
useEffect(()=>{fetch((SAMPLE?'/sample/':'/data/')+'pipeline.json').then(r=>r.json()).then(setD).catch(()=>setD(null))},[])
const run=()=>d?.ledger&&verify(d.ledger).then(setBad);useEffect(()=>{run()},[d])
const page={overview:<Overview d={d} bad={bad}/>,gap:d&&<Gap d={d}/>,discovery:d&&<Discovery d={d}/>,tasks:d&&<Tasks d={d}/>,gauntlet:d&&<Gauntlet d={d}/>,validation:d&&<Validation d={d}/>,ledger:d&&<Ledger d={d} bad={bad} run={run}/>,reports:<Reports/>}[p]||<Overview d={d} bad={bad}/>
return<div className="app"><nav><div className="logo">PROOF<span>FORGE</span></div>{NAV.map(([k,n])=><a key={k} href={'#'+k} className={p===k?'on':''}>{n}</a>)}</nav><main>{page||<Empty what="data"/>}</main>{SAMPLE&&<div className="sample">SAMPLE DATA — UI preview only</div>}</div>}
