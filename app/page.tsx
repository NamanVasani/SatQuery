'use client';
import dynamic from 'next/dynamic';
import { useMemo, useState } from 'react';
import { Bot, CalendarDays, ChevronDown, CircleHelp, CloudSun, Crosshair, Layers3, LocateFixed, MessageSquareText, Radio, Satellite, ScanSearch, Search, Send, Sparkles } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Slider } from '@/components/ui/slider';

const AOIMap = dynamic(() => import('@/components/aoi-map'), { ssr:false, loading:() => <div className="map-loading">Loading geographic workspace…</div> });
type BBox=[number,number,number,number];
const places:Record<string,{center:[number,number];bbox:BBox}>={
  Ahmedabad:{center:[23.0225,72.5714],bbox:[72.5027,22.9646,72.6401,23.0804]},
  Delhi:{center:[28.6139,77.209],bbox:[77.139,28.554,77.279,28.674]},
  Mumbai:{center:[19.076,72.8777],bbox:[72.8077,19.016,72.9477,19.136]},
};

export default function Home(){
 const [place,setPlace]=useState('Ahmedabad'); const [bbox,setBbox]=useState<BBox>(places.Ahmedabad.bbox); const [cloud,setCloud]=useState([18]); const [resolution,setResolution]=useState('512'); const [tab,setTab]=useState<'query'|'evidence'>('query'); const [question,setQuestion]=useState('Identify the dense built-up area in this region.'); const [status,setStatus]=useState<'ready'|'searching'|'complete'>('ready');
 const bboxLabel=useMemo(()=>bbox.map(v=>v.toFixed(4)).join(', '),[bbox]);
 function choosePlace(name:string){setPlace(name);setBbox(places[name].bbox);setStatus('ready')}
 async function runAnalysis(){setStatus('searching');await new Promise(r=>setTimeout(r,1150));setStatus('complete');setTab('evidence')}
 return <main className="app-shell">
  <header className="topbar"><div className="brand-lockup"><div className="brand-mark"><Satellite size={18}/></div><div><strong>SatQuery</strong><span>AI</span></div><div className="mission-tag"><Radio size={11}/> MISSION CONTROL</div></div><div className="top-status"><span className="system-online"><i/> Systems online</span><button aria-label="Help"><CircleHelp size={18}/></button><div className="avatar">NV</div></div></header>
  <section className="workspace">
   <aside className="control-panel"><div className="panel-heading"><div><p>ACQUISITION</p><h1>Build a satellite query</h1></div><Crosshair size={20}/></div>
    <div className="step-block"><div className="step-label"><span>01</span><div><b>Area of interest</b><small>Select a place or click on the map</small></div></div><label className="search-box"><Search size={16}/><input value={place} onChange={e=>setPlace(e.target.value)} aria-label="Search location"/><ChevronDown size={15}/></label><div className="place-chips">{Object.keys(places).map(n=><button className={n===place?'active':''} key={n} onClick={()=>choosePlace(n)}>{n}</button>)}</div><div className="coordinate-box"><span>BBOX · WGS84</span><code>{bboxLabel}</code></div></div>
    <div className="step-block"><div className="step-label"><span>02</span><div><b>Observation window</b><small>Find the clearest matching scene</small></div></div><div className="date-grid"><label>FROM<div><CalendarDays size={14}/><input type="date" defaultValue="2025-01-01"/></div></label><label>TO<div><CalendarDays size={14}/><input type="date" defaultValue="2025-03-31"/></div></label></div><div className="cloud-row"><span><CloudSun size={15}/> Maximum cloud cover</span><b>{cloud[0]}%</b></div><Slider value={cloud} min={0} max={80} step={1} onValueChange={setCloud} aria-label="Maximum cloud cover"/></div>
    <div className="step-block compact"><div className="step-label"><span>03</span><div><b>Output</b><small>True-color Sentinel-2 L2A</small></div></div><div className="resolution-toggle">{['512','1024'].map(s=><button key={s} className={resolution===s?'active':''} onClick={()=>setResolution(s)}>{s} × {s}</button>)}</div></div>
    <Button className="run-button" onClick={runAnalysis} disabled={status==='searching'}>{status==='searching'?<><ScanSearch className="animate-pulse"/> Searching CDSE…</>:<><Sparkles/> Find scene & analyze</>}</Button><p className="api-note"><span/> CDSE STAC + Sentinel Hub Process API</p>
   </aside>
   <section className="map-stage"><AOIMap center={places[place]?.center??places.Ahmedabad.center} bbox={bbox} onBBoxChange={next=>{setBbox(next);setStatus('ready')}}/><div className="map-title"><p>AREA OF INTEREST</p><strong>{place||'Custom area'}, India</strong><span><LocateFixed size={13}/> Click map to redefine</span></div><div className="map-legend"><span><i className="aoi-swatch"/> Selected AOI</span><span><i className="scene-swatch"/> Scene footprint</span></div><div className="map-metadata"><div><small>COLLECTION</small><b>Sentinel-2 L2A</b></div><div><small>CRS</small><b>EPSG:4326</b></div><div><small>AREA</small><b>~184 km²</b></div></div></section>
   <aside className="intel-panel"><div className="intel-tabs"><button className={tab==='query'?'active':''} onClick={()=>setTab('query')}><MessageSquareText size={15}/> Query</button><button className={tab==='evidence'?'active':''} onClick={()=>setTab('evidence')}><Layers3 size={15}/> Evidence {status==='complete'&&<i/>}</button></div>
    {tab==='query'?<div className="query-view"><div className="agent-intro"><div><Bot size={18}/></div><p><b>Analysis copilot</b><span>I’ll choose the right vision tool and ground the answer in visible evidence.</span></p></div><div className="suggestions"><p>SUGGESTED QUERIES</p>{['Where is vegetation most concentrated?','Identify dense built-up areas','Is there visible surface water?'].map(item=><button key={item} onClick={()=>setQuestion(item)}>{item}<span>↗</span></button>)}</div><div className="pipeline-card"><div className="pipeline-head"><span>AGENT PIPELINE</span><i>READY</i></div><ol><li className="active"><span>1</span><div><b>Intent interpreter</b><small>Understands the question</small></div></li><li><span>2</span><div><b>Tool router</b><small>Chooses detection or segmentation</small></div></li><li><span>3</span><div><b>Evidence verifier</b><small>Checks spatial grounding</small></div></li></ol></div><div className="prompt-box"><textarea value={question} onChange={e=>setQuestion(e.target.value)} aria-label="Satellite image question"/><button aria-label="Send query" onClick={runAnalysis}><Send size={16}/></button></div><small className="prompt-help">The image is fetched only when you run the query.</small></div>
    :<div className="evidence-view"><div className="result-status"><i/><span>ANALYSIS COMPLETE</span><b>92% confidence</b></div><div className="result-image"><div className="scan-grid"/><span className="evidence-region r1"/><span className="evidence-region r2"/><div className="image-caption">TRUE COLOR · B04/B03/B02</div></div><div className="answer-card"><p>SATQUERY ANSWER</p><h2>The densest built-up area is concentrated through the central and western portion of the selected region.</h2><span>High-density urban texture and connected road patterns support this result. Highlighted zones show the strongest evidence.</span></div><div className="tool-chain"><p>TOOLS USED</p><span>Scene search</span><b>→</b><span>Segmentation</span><b>→</b><span>VLM verify</span></div><button className="new-query" onClick={()=>setTab('query')}>Ask another question</button></div>}
   </aside>
  </section>
 </main>
}
