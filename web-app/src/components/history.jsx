import { useEffect, useRef, useState } from "react"
import { historyUrl, pageUrl, request, sourceNames, statusNames, templateNames, time } from "../api"

const date = value => value ? new Date(value).toLocaleString("ro-RO") : ""

export function HistoryView() {
  const [selected,setSelected] = useState(() => new URLSearchParams(location.search).get("job"))
  const [items,setItems] = useState([])
  const [more,setMore] = useState(false)
  const [listError,setListError] = useState("")
  const [listBusy,setListBusy] = useState(false)
  const detail = useRef(null)
  const selectedRef = useRef(selected)
  selectedRef.current = selected

  async function loadList(offset) {
    setListBusy(true);setListError("")
    try {
      const result = await request("/history?offset="+offset)
      setItems(previous => offset ? [...previous,...result.items] : result.items)
      setMore(result.more)
    } catch (error) {setListError(error.message)}
    finally {setListBusy(false)}
  }
  useEffect(() => {
    loadList(0)
    function back(){setSelected(new URLSearchParams(location.search).get("job"))}
    window.addEventListener("popstate",back)
    return ()=>window.removeEventListener("popstate",back)
  },[])

  function select(event,id) {
    if (event.button !== 0 || event.metaKey || event.shiftKey || event.altKey || event.ctrlKey) return
    event.preventDefault()
    if (id!==selectedRef.current) history.pushState(null,"",pageUrl("?view=history&job="+encodeURIComponent(id)))
    setSelected(id)
    if (matchMedia("(max-width:860px)").matches) requestAnimationFrame(()=>{
      detail.current?.focus({preventScroll:true})
      detail.current?.scrollIntoView({block:"start"})
    })
  }
  return <section id="secHistory">
    <h1 className="display">Istoric</h1>
    <div className="history-layout">
      <nav className="card history-sidebar" aria-label="Joburi din istoric">
        {listError && <p className="warning" role="status">{listError}</p>}
        {!items.length && !listError && <p className="label">{listBusy ? "Se încarcă istoricul…" : "Nu există încă joburi sau încărcări respinse."}</p>}
        <ul className="history-list" id="historyList">{items.map(item=><li key={item.id}>
          <a className="btn" aria-current={item.id===selected?"true":undefined}
            href={pageUrl("?view=history&job="+encodeURIComponent(item.id))} onClick={event=>select(event,item.id)}>
            <strong>{item.file || "Încercare de încărcare"}</strong>
            <span className="label">{date(item.at)} · {item.kind==="rejected"?"Încărcare respinsă":`${statusNames[item.status] || "Job"} · ${item.ok || 0} clipuri${item.errors? ` · ${item.errors} erori`:""}`}</span>
          </a>
        </li>)}</ul>
        {(more || listError) && <button className="btn" disabled={listBusy} onClick={()=>loadList(items.length)}>{listError?"Reîncearcă":"Arată mai multe"}</button>}
      </nav>
      <div tabIndex={-1} ref={detail} className="history-main">
        {selected ? <HistoryDetail key={selected} id={selected} /> : <p className="card label">Alege un job pentru a vedea detaliile.</p>}
      </div>
    </div>
  </section>
}

const drafts = new Map()

function HistoryDetail({ id }) {
  const [record,setRecord] = useState(null)
  const [error,setError] = useState("")
  const [message,setMessage] = useState(() => drafts.get(id) || "")
  const [feedback,setFeedback] = useState("")
  const [submitting,setSubmitting] = useState(false)
  const [pending,setPending] = useState(null)
  const [version,setVersion] = useState(0)
  const messages = useRef(null)
  useEffect(() => {
    const controller = new AbortController()
    let timer
    async function read() {
      try {
        const data = await request(historyUrl(id),{signal:controller.signal})
        if (controller.signal.aborted) return
        setRecord(data);setError("")
        if (data.job.kind==="job" && (!["done","error"].includes(data.job.status) || data.job.revision?.status==="pending")) timer=setTimeout(read,2000)
      } catch (err) {
        if (!controller.signal.aborted) setError(err.message)
      }
    }
    read()
    return ()=>{controller.abort();clearTimeout(timer)}
  },[id,version])

  const chat=(record?.events || []).filter(event=>event.kind.startsWith("chat_"))
  const lastMessage=chat.at(-1)?.message
  useEffect(()=>{ if(messages.current) messages.current.scrollTop=messages.current.scrollHeight },[lastMessage])

  async function send(event) {
    event.preventDefault()
    const value=message.trim()
    if (!value) return
    setSubmitting(true);setFeedback("Claude analizează jobul…")
    try {
      await request(historyUrl(id)+"/chat",{method:"POST",data:{message:value}})
      drafts.delete(id)
      setMessage("");setFeedback("");setVersion(n=>n+1)
    } catch (err) {setFeedback(err.message)}
    finally {setSubmitting(false)}
  }
  async function decide(suggestion,approve) {
    setPending(suggestion.id)
    try {
      await request(historyUrl(id)+"/suggestions/"+encodeURIComponent(suggestion.id),{method:"PATCH",data:{approve}})
      setFeedback(approve?"Remediere aprobată. Urmărește progresul jobului.":"Sugestie respinsă.")
    } catch (err) {setFeedback(err.message)}
    finally {setPending(null);setVersion(n=>n+1)}
  }
  if (!record) return <article className="card" id="historyDetail" aria-busy={!error}>
    <p role="status">{error || "Se încarcă detaliile…"}</p>
    {error && <button className="btn" onClick={()=>{setError("");setVersion(n=>n+1)}}>Reîncearcă</button>}
  </article>
  const {job,events,clips,suggestions}=record
  const settings = job.kind==="job" ? [
    ["Artist",job.artist],["Titlu",job.title],["Limbă",job.language],["Vibe cerut",job.requested_vibe],
    ["Vibe folosit",job.vibe],["Font",job.font],["Sursă",sourceNames[job.source] || job.source],["Caption-uri",job.captions_source],
    ["Durata piesei",Number.isFinite(job.duration)?time(job.duration):null],
    ["Timp de procesare",Number.isFinite(job.elapsed)?time(job.elapsed):null],["Date de probă",job.simulated?.join(", ")],
  ] : [["Limbă",job.language],["Vibe",job.vibe],["Font",job.font],["Sursă",sourceNames[job.source] || job.source]]
  return <div className="history-grid">
    <article className="card" id="historyDetail">
      <h2>{job.file || "Încercare de încărcare"}</h2>
      {error && <p className="warning" role="status">{error} <button className="btn" onClick={()=>setVersion(n=>n+1)}>Reîncearcă</button></p>}
      {job.kind==="job" && <a className="btn primary" href={pageUrl("?job="+encodeURIComponent(job.id))}>Vezi clipurile</a>}
      {job.text && <p>{job.text}</p>}
      <dl className="history-settings">{settings.filter(([,value])=>value).map(([label,value])=><div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
      {job.revision?.message && <p>{job.revision.message}</p>}
      {clips.length>0 && <><h3>Exporturi</h3><ul className="history-events">{clips.map(clip=><li key={clip.id}>
        {[clip.id,templateNames[clip.template],sourceNames[clip.source],statusNames[clip.status],clip.error].filter(Boolean).join(" · ")}
      </li>)}</ul></>}
      <h3>Etape și acțiuni</h3>
      <ol className="history-events">{events.filter(event=>!event.kind.startsWith("chat_")).map((event,i)=><li key={event.id ?? i}>
        <div className="label">{date(event.at)} {event.details?.clip && " · "+event.details.clip}</div>
        {event.message}
      </li>)}</ol>
    </article>
    {job.kind==="job" && <aside className="card" id="historyTools">
      <h3>Chat Claude</h3>
      <ul className="history-messages" ref={messages} aria-label="Conversație">{chat.map((event,i)=><li key={event.id ?? i}>
        <strong>{event.kind==="chat_question"?"Tu":"Claude"}</strong><p>{event.message}</p>
      </li>)}</ul>
      <form className="lyric-form" onSubmit={send}><label>Întreabă despre acest job
        <textarea value={message} maxLength="2000" rows="3" required disabled={submitting}
          onChange={event=>{setMessage(event.target.value);drafts.set(id,event.target.value)}} /></label>
        <button className="btn primary" disabled={submitting}>Trimite</button>
      </form>
      <p className="label" role="status">{feedback}</p>
      <h3>Sugestii de remediere</h3>
      <ul className="history-events">{suggestions.length ? suggestions.map(suggestion=><li key={suggestion.id}>
        <strong>{suggestion.label}</strong><p>{suggestion.clip} · {suggestion.reason}</p>
        {suggestion.status==="pending" ? <div className="actions">
          <button className="btn primary" disabled={pending!==null} onClick={()=>decide(suggestion,true)}>Aprobă</button>
          <button className="btn" disabled={pending!==null} onClick={()=>decide(suggestion,false)}>Respinge</button>
        </div> : <span className="label">{statusNames[suggestion.status] || suggestion.status}</span>}
      </li>) : <li>Nu sunt remedieri propuse pentru acest job.</li>}</ul>
    </aside>}
  </div>
}
