import { useEffect, useRef, useState } from "react"
import { createRoot } from "react-dom/client"
import { AnimatePresence, motion, useReducedMotion } from "motion/react"
import { jobUrl, pageUrl, request, statusNames, time } from "./api"
import { Button } from "./components/ui/button"
import { UploadForm } from "./components/generation"
import { ClipGallery } from "./components/clip-gallery"
import { Activity } from "./components/activity"
import { createNoise2D } from "simplex-noise"
import { LyricsEditor, ReferenceLyrics, usePlayback } from "./components/lyrics"
import { HistoryView } from "./components/history"
import "./index.css"

const phrases = ["momentul.", "inspirația.", "viralul.", "hookul."]

function AnimatedHeading() {
  const [index, setIndex] = useState(0)
  const reduced = useReducedMotion()
  useEffect(() => {
    if (reduced) return
    const id = setInterval(() => setIndex((previous) => (previous + 1) % phrases.length), 2600)
    return () => clearInterval(id)
  }, [reduced])

  return (
    <span className="hero-line" aria-label="Găsește momentul.">
      <span aria-hidden="true">Găsește</span>
      <span className="hooklab-animated-word" aria-hidden="true">
        <AnimatePresence initial={false}>
          <motion.span key={phrases[index]} className="hero-keyword"
            initial={{ opacity: 0, rotateX: 70 }} animate={{ opacity: 1, rotateX: 0 }}
            exit={{ opacity: 0, rotateX: -70 }} transition={{ duration: 0.42 }}>
            {phrases[index]}
          </motion.span>
        </AnimatePresence>
      </span>
    </span>
  )
}

function Intro({ onDone }) {
  useEffect(() => {
    const id = setTimeout(onDone, 1150)
    return () => clearTimeout(id)
  }, [onDone])
  return (
    <motion.div className="hooklab-intro" exit={{ pointerEvents: "none" }} transition={{ duration: 0.65 }}>
      <motion.div className="hooklab-intro-panel hooklab-intro-left" exit={{ x: "-105%" }} transition={{ duration: 0.65 }} />
      <motion.div className="hooklab-intro-panel hooklab-intro-right" exit={{ x: "105%" }} transition={{ duration: 0.65 }} />
      <motion.div className="grid justify-items-center gap-5" exit={{ opacity: 0 }} transition={{ duration: 0.25 }}>
        <img src="/brand/hooklab-final.png" width="92" height="92" alt="HookLab" className="rounded-full ring-1 ring-primary" />
        <Button type="button" variant="outline" onClick={onDone}>Intră în HookLab</Button>
      </motion.div>
    </motion.div>
  )
}

function HeroWaves({ progress }) {
  const ref = useRef(null)
  const value = useRef(progress)
  value.current = progress
  const reduced = useReducedMotion()
  useEffect(() => {
    const canvas = ref.current
    const context = canvas.getContext("2d")
    if (!context) return
    let frame
    const noise = createNoise2D()
    let latest = 0
    let visible = false
    function draw(now=0) {
      const {clientWidth:width,clientHeight:height}=canvas
      if (!width || !height) return
      const scale=Math.min(devicePixelRatio || 1,2)
      if (canvas.width!==Math.round(width*scale) || canvas.height!==Math.round(height*scale)) {
        canvas.width=Math.round(width*scale);canvas.height=Math.round(height*scale)
      }
      context.setTransform(scale,0,0,scale,0,0)
      context.clearRect(0,0,width,height)
      const gradient=context.createLinearGradient(0,0,width,0)
      gradient.addColorStop(0,"#a6946714");gradient.addColorStop(.55,"#c9b78a55");gradient.addColorStop(1,"transparent")
      context.strokeStyle=gradient
      for(let line=0;line<22;line++){
        context.beginPath()
        for(let x=0;x<=width+8;x+=8){
          const phase=x/width*6+line/8+(reduced?0:now/1800)+value.current/40
          const wave=noise(x*.002+line*.075,(reduced ? 0 : now/4200)+line*.09)
          const y=height*(.15+line*.033)+wave*22+Math.sin(phase)*6
          if(x===0)context.moveTo(x,y);else context.lineTo(x,y)
        }
        context.stroke()
      }
    }
    const observer=new ResizeObserver(()=>draw())
    observer.observe(canvas)
    function animate(now){
      if (!visible || document.hidden) { frame = undefined; return }
      if(now-latest>=33){latest=now;draw(now)}
      frame=requestAnimationFrame(animate)
    }
    function syncAnimation(){
      if (frame !== undefined){cancelAnimationFrame(frame);frame=undefined}
      if (!reduced && visible && !document.hidden) frame=requestAnimationFrame(animate)
    }
    const intersection=new IntersectionObserver(([entry])=>{visible=entry.isIntersecting;syncAnimation()})
    intersection.observe(canvas)
    document.addEventListener("visibilitychange",syncAnimation)
    return ()=>{
      observer.disconnect()
      intersection.disconnect()
      document.removeEventListener("visibilitychange",syncAnimation)
      cancelAnimationFrame(frame)
    }
  },[reduced])
  return <canvas ref={ref} id="heroWaves" className="hero-waves" aria-hidden="true" />
}

const phases=[["hooks","Momente",0,15],["lyrics","Versuri",15,40],["captions","Texte",40,50],["render","Clipuri",50,100]]

function Progress({ job }) {
  const status=job.status || {}
  const progress=Number(status.percent) || 0
  return <section className="card progress" aria-label="Progresul generării">
    <strong id="statusText" role="status" className={status.step==="error"?"warning":""}>{status.text || statusNames[status.step]}</strong>
    <div className="progress-stages">{phases.map(([key,label,from,to])=><div key={key}>
      <div className="progress-bar"><span style={{width:Math.max(0,Math.min(100,(progress-from)/(to-from)*100))+"%"}} /></div>
      <span className="label">{label}</span>
    </div>)}</div>
    {status.step==="render" && <p className="label">{status.clips_finished || 0} / {status.clips_total || 0} clipuri procesate
      {status.eta_seconds>0 && " · aproximativ "+time(status.eta_seconds)+" rămas"}</p>}
    {job.revision?.message && <p className={job.revision.status==="error"?"warning":"label"} role="status">{job.revision.message}</p>}
    {status.simulated?.length>0 && <p className="label">Simulat · {status.simulated.join(", ")}</p>}
  </section>
}

function HookCard({ hook,index,job,clips,playback,editable,revise }) {
  const [collapsed,setCollapsed]=useState(false)
  const [editing,setEditing]=useState(false)
  const name=hook.label || hook.type || "Moment"
  const stats=[["Repetiție",hook.repetition],["Energie",hook.energy],["Contrast",hook.contrast]]
  return <article className="card hook-card">
    <button className="hook-head" type="button" aria-expanded={!collapsed} onClick={()=>setCollapsed(value=>!value)}>
      <span><strong>{name}</strong><span className="label">{time(hook.start)} — {time(hook.end)}
        {hook.bars ? " · "+hook.bars+" măsuri" : ""}{hook.suggested ? " · "+hook.suggested : ""}</span></span>
      <span className="hook-score">{Number.isFinite(hook.score) && <>{hook.score.toFixed(1)}<small>/10</small></>}<small aria-hidden="true">{collapsed?"▸":"▾"}</small></span>
    </button>
    <div hidden={collapsed}>
      {hook.reason && <p>{hook.reason}</p>}
      <div className="hook-stats">{stats.filter(([,score])=>Number.isFinite(score)).map(([label,score])=><div key={label}>
        <span className="label">{label} {score.toFixed(1)}/10</span>
        <div className="progress-bar"><span style={{width:Math.max(0,Math.min(100,score*10))+"%"}} /></div>
      </div>)}</div>
      {Number.isFinite(hook.score) && <p className="label">Scor total = 50% repetiție + 30% energie + 20% contrast. Se scad 3 puncte în primele sau ultimele 10 secunde.</p>}
      <div className="actions hook-actions">
        <button className="btn primary" disabled={!job.song} type="button"
          onClick={()=>playback.play("hook-"+index,hook,true)}>{playback.active==="hook-"+index?"■ Oprește":"▶ Ascultă momentul"}</button>
        {editable && <button className="btn" type="button" onClick={()=>setEditing(v=>!v)}>
          {editing ? "Închide editorul" : "✎ Editează secvența și versurile"}
        </button>}
      </div>
      {clips.length>0 && <ClipGallery clips={clips} job={job} editable={editable} revise={revise} />}
      {hook.lyrics_status==="error" && <p className="warning">Transcrierea acestui moment a eșuat. Poți adăuga versurile manual mai jos.</p>}
      <LyricsEditor item={hook} hookIndex={index} job={job} playback={playback} editable={editable} revise={revise}
        open={editing} onOpenChange={setEditing} />
    </div>
  </article>
}

function Results({ job,mode,revise }) {
  const playback=usePlayback(job)
  const hooks=job.hooks || [], clips=job.clips || [], sections=job.lyrics_sections || []
  const reference=job.lyrics_reference || []
  const hasTranscript=sections.length>0 || reference.length>0
  const editable=mode==="live" && job.status?.step==="done"
  const ready=clips.filter(clip=>clip.status==="ok" && clip.file)
  const kept=ready.filter(clip=>clip.keep!==false)
  const zip=mode==="demo"?"/demo/zip":jobUrl(job.job_id)+"/zip"
  function exclusivePlayback(event) {
    const playing=event.target
    if (!(playing instanceof HTMLMediaElement) || playing.classList.contains("trim-video")) return
    const list=event.currentTarget.querySelectorAll("video")
    for (const video of list) if (video!==playing) video.pause()
    if (playing.tagName==="VIDEO") playback.stop()
  }
  return <div onPlay={exclusivePlayback}>
    {playback.element}
    <Progress job={job} />
    {playback.error && <p className="warning" role="alert">{playback.error}</p>}
    {hooks.length>0 && <section id="secHooks">
      <div className="sec-head">
        <div>
          <h2 className="display">Momentele</h2>
        </div>
        {hasTranscript && <a className="btn" href="#secTranscript">Versurile complete</a>}
      </div>
      <div className="hook-list">{hooks.map((hook,i)=>{
        const index=hook.index ?? i
        return <HookCard key={index} hook={hook} index={index} job={job}
          clips={clips.filter(clip=>clip.hook_index===index)} playback={playback}
          editable={editable} revise={revise} />
      })}</div>
    </section>}
    {hasTranscript && <section id="secTranscript">
      <h2 className="display">Versurile complete</h2>
      <div className="song-sections">
        <ReferenceLyrics lines={reference} duration={job.duration} playback={playback} />
        {sections.map(section=><article key={section.id} className="card song-section">
        <p className="label">{time(section.start)}–{time(section.end)}{section.estimated && " · Secțiune estimată"}</p>
        <h3>{section.label}</h3>
        <LyricsEditor item={section} job={job} playback={playback} editable={editable} revise={revise} />
      </article>)}</div>
    </section>}
    {clips.length>0 && <section className="card export">
      <div><h2 className="display">Descărcare</h2><p className="label">{kept.length} / {ready.length} clipuri selectate · 1080×1920</p>
        {(reference.some(line=>line.status==="needs_review") || sections.some(section=>section.review?.length)) &&
          <a className="warning" href="#secTranscript">Verifică pasajele marcate în versuri înainte de export</a>}
      </div>
      {kept.length>0 && mode!=="fake" && job.status?.step==="done" && <a className="btn primary" href={zip}>Descarcă tot · ZIP</a>}
    </section>}
    {job.captions?.length>0 && <section className="card post-texts">
      <h2 className="display">Texte pentru postări</h2>
      <ul>{job.captions.map((text,i)=><li key={i}>{text}</li>)}</ul>
      {job.hashtags?.length>0 && <p>{job.hashtags.join(" ")}</p>}
      {job.pov_texts?.length>0 && <><h3>Texte POV</h3><ul>{job.pov_texts.map((text,i)=><li key={i}>{text}</li>)}</ul></>}
      {job.captions_source==="api" && <p className="label">Text propus de AI</p>}
    </section>}
  </div>
}

function useGeneration(mode, initial, historyView) {
  const [jobId,setJobId]=useState(initial)
  const [job,setJob]=useState(null)
  const [uploading,setUploading]=useState(false)
  const [error,setError]=useState("")
  const [refresh,setRefresh]=useState(0)
  const fakeTimer=useRef(null)
  useEffect(()=>()=>clearTimeout(fakeTimer.current),[])
  useEffect(()=>{
    if (historyView || mode==="fake" || (mode!=="demo" && !jobId)) return
    const controller=new AbortController()
    let timer
    async function read() {
      try {
        const data=await request(mode==="demo"?"/demo":jobUrl(jobId)+"?compact=true",{signal:controller.signal})
        if(controller.signal.aborted)return
        setJob(data);setError("")
        if(mode==="live" && (!["done","error"].includes(data.status?.step)||data.revision?.status==="pending")) timer=setTimeout(read,1000)
      } catch(err) {
        if(controller.signal.aborted)return
        setError(err.status===404 ? (mode==="demo"?"Rezultatul demo nu e disponibil.":"Jobul nu există.") : "Conexiunea cu serverul a fost întreruptă. Reîncercăm automat…")
        if(err.status!==404 && mode==="live") timer=setTimeout(read,2000)
      }
    }
    read()
    return()=>{controller.abort();clearTimeout(timer)}
  },[mode,jobId,historyView,refresh])

  async function simulate(){
    const base=await request("/fake_job.json")
    clearTimeout(fakeTimer.current)
    const start=performance.now()
    function show(){
      const percent=Math.min(100,Math.round((performance.now()-start)/100))
      const step=percent>=100?"done":percent<15?"hooks":percent<40?"lyrics":percent<50?"captions":"render"
      const clips=percent<50?[]:base.clips.map((clip,i)=>({...clip,file:null,status:i<(percent-50)*base.clips.length/50?"ok":"pending"}))
      setJob({...base,hooks:percent<12?[]:base.hooks,clips,status:{step,percent,text:statusNames[step],simulated:["fake_job.json"],clips_total:base.clips.length,clips_finished:clips.filter(c=>c.status==="ok").length}})
      if(percent<100)fakeTimer.current=setTimeout(show,250)
    }
    show()
  }

  async function submit(data){
    setUploading(true)
    try{
      if(mode==="fake"){await simulate();return}
      const next=await request("/jobs",{method:"POST",data})
      setJob(null);setError("")
      const params=new URLSearchParams(location.search)
      params.set("job",next.job_id)
      history.replaceState(null,"",pageUrl("?"+params.toString()))
      setJobId(next.job_id)
    }finally{setUploading(false)}
  }
  async function revise(path,method,data){
    const result=await request(jobUrl(jobId)+path,{method,data})
    if(result.status==="pending")setJob(previous=>({...previous,revision:result}))
    setRefresh(n=>n+1)
    return result
  }
  const busy=uploading || (mode==="live" && jobId && !job && !error) || (job && mode!=="demo" &&
    (!["done","error"].includes(job.status?.step)||job.revision?.status==="pending"))
  return {job,error,submit,simulate,revise,busy}
}

function App(){
  const query=new URLSearchParams(location.search)
  const mode=query.get("demo")==="1"?"demo":query.get("fake")==="1"?"fake":"live"
  const historyView=mode==="live" && query.get("view")==="history"
  const generation=useGeneration(mode,query.get("job"),historyView)
  const {job,error,submit,revise,busy,simulate}=generation
  const reduced=useReducedMotion()
  const [intro,setIntro]=useState(()=>{
    if(matchMedia("(prefers-reduced-motion: reduce)").matches||query.has("job")||query.has("view")||mode!=="live")return false
    try{return !sessionStorage.getItem("hooklab-intro-seen")}catch{return true}
  })
  const dismissIntro=useRef(()=>{
    try{sessionStorage.setItem("hooklab-intro-seen","1")}catch{/* storage disabled */}
    setIntro(false)
  }).current
  useEffect(()=>{ if(mode==="fake")simulate().catch(()=>{}) },[mode])
  return <>
    <main className="wrap" inert={intro && !reduced ? true : undefined}>
      <header className="top"><a className="brand" href={pageUrl()} aria-label="HookLab">
        <img src="/brand/hooklab-final.png" width="52" height="52" alt="" /><span>Hook<strong>Lab</strong></span>
      </a><div className="header-tools"><span className="label event-label">Hackstage 2026 · Content &amp; Production</span>
        <Activity job={mode==="live"?job:null} error={mode==="live"?error:""}/>
      </div></header>
      <nav className="app-tabs" aria-label="Navigare HookLab">
        <a className="btn" id="homeTab" aria-current={!historyView?"page":undefined} href={pageUrl()}>Generează</a>
        <a className="btn" id="historyTab" aria-current={historyView?"page":undefined} href={pageUrl("?view=history")}>Istoric</a>
      </nav>
      {historyView?<HistoryView/>:<>
        {mode==="live" && job && ["done","error"].includes(job.status?.step) && <aside className="card actions job-notice" id="jobNotice" role="status">
          <span>Jobul a fost salvat în istoric.</span>
          <a className="btn primary" href={pageUrl()}>Generare nouă</a>
          <a className="btn" href={pageUrl("?view=history&job="+encodeURIComponent(job.job_id))}>Vezi istoricul</a>
        </aside>}
        <div className="hero"><HeroWaves progress={job?.status?.percent || 0}/>
          <h1 className="display"><AnimatedHeading/><span className="hero-sub">Fă campania.</span></h1>
          <p>Găsește momentele din piesă și generează clipuri gata de postat.</p>
          {mode==="demo" && <span className="label">Rezultat generat anterior</span>}
        </div>
        {mode!=="demo" && <UploadForm busy={Boolean(busy)} onSubmit={submit} mode={mode}/>}
        {error && <p className="warning" role="status">{error}</p>}
        {job && <Results key={job.job_id} job={job} mode={mode} revise={revise} />}
      </>}
    </main>
    <AnimatePresence>{intro && !reduced && <Intro onDone={dismissIntro}/>}</AnimatePresence>
  </>
}

createRoot(document.getElementById("root")).render(<App/>)
