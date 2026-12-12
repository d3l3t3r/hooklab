import { useEffect, useRef, useState } from "react"
import { AnimatePresence, motion, useReducedMotion } from "motion/react"
import { Bell } from "lucide-react"
import { pageUrl } from "../api"

const key = "hooklab-job-activity"

function readNotices() {
  try {
    const saved = JSON.parse(localStorage.getItem(key) || "[]")
    return Array.isArray(saved) ? saved : []
  } catch { return [] }
}

export function Activity({ job, error }) {
  const [notices, setNotices] = useState(readNotices)
  const [open, setOpen] = useState(false)
  const [onlyUnread, setOnlyUnread] = useState(false)
  const box = useRef(null)
  const bell = useRef(null)
  const reduced = useReducedMotion()
  const step = job?.status?.step
  const revision = job?.revision?.status
  const text = error || job?.revision?.message || job?.status?.text
  const succeeded = step === "done" && revision !== "error"
  const title = error ? "Conexiune întreruptă" : revision === "error" ? "Regenerare eșuată" : succeeded ? "Generare finalizată" : "Generare întreruptă"
  const eventKey = error ? error : job?.finished_at || job?.job_id
  const id = job?.job_id

  useEffect(() => {
    if (!text || (!error && !["done","error"].includes(step))) return
    const identity = [eventKey, title, text].join("|")
    setNotices(previous => previous.some(item => item.identity === identity) ? previous :
      [{identity, id, title, text, succeeded, read:false}, ...previous].slice(0,24))
  }, [eventKey, title, text, succeeded, id, step, error])

  useEffect(() => {
    try { localStorage.setItem(key, JSON.stringify(notices)) } catch { /* storage disabled */ }
  }, [notices])

  useEffect(() => {
    if (!open) return
    function outside(event) { if (!box.current?.contains(event.target)) setOpen(false) }
    function escape(event) {
      if(event.key === "Escape"){ setOpen(false); bell.current?.focus() }
    }
    document.addEventListener("pointerdown", outside)
    document.addEventListener("keydown", escape)
    return () => {
      document.removeEventListener("pointerdown", outside)
      document.removeEventListener("keydown", escape)
    }
  }, [open])

  const unread = notices.filter(item => !item.read).length
  const visible = onlyUnread ? notices.filter(item => !item.read) : notices
  return <div className="activity" ref={box}>
    <button ref={bell} className="btn icon-btn activity-bell" type="button" aria-label={unread ? `Notificări, ${unread} necitite` : "Notificări"}
      aria-controls="job-activity" aria-expanded={open} onClick={() => setOpen(value => !value)}>
      <Bell size={17} />{unread > 0 && <span className="activity-count" aria-hidden="true">{unread > 9 ? "9+" : unread}</span>}
    </button>
    <AnimatePresence>{open && <motion.aside className="activity-panel card" id="job-activity" aria-label="Activitate"
      initial={reduced ? false : { opacity:0, y:-6 }} animate={{opacity:1,y:0}} exit={{opacity:0,y:-6}} transition={{duration:reduced ? 0 : .18}}>
      <div className="sec-head"><strong>Activitate</strong>
        <button className="btn" type="button" disabled={!unread} onClick={() => setNotices(items=>items.map(item=>({...item,read:true})))}>Marchează citite</button>
      </div>
      <div className="actions">
        <button className="btn" type="button" aria-pressed={!onlyUnread} onClick={() => setOnlyUnread(false)}>Toate</button>
        <button className="btn" type="button" aria-pressed={onlyUnread} onClick={() => setOnlyUnread(true)}>Necitite</button>
      </div>
      {visible.length > 0 ? <ul className="activity-items">{visible.map(item => <li key={item.identity}>
        <strong className={item.succeeded ? "" : "warning"}>{item.title}</strong>
        <p>{item.text}</p>
        {item.id && <a className="label" href={pageUrl("?view=history&job="+encodeURIComponent(item.id))}
          onClick={() => {
            try { localStorage.setItem(key,JSON.stringify(notices.map(candidate=>candidate.identity===item.identity?{...candidate,read:true}:candidate))) } catch { /* storage disabled */ }
          }}>Vezi jobul în Istoric</a>}
      </li>)}</ul> : <p className="label">Nicio notificare {onlyUnread ? "necitită" : ""}.</p>}
    </motion.aside>}</AnimatePresence>
  </div>
}
