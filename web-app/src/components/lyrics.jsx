import { useEffect, useRef, useState } from "react"
import { around, fileUrl, time } from "../api"

function makeLines(words, review) {
  const entries = [...words, ...review.map(range => ({ ...range, unclear: true }))].sort((a,b) => a.start-b.start)
  const lines = []
  for (const entry of entries) {
    let line = lines.at(-1)
    if (!line || line.parts.length >= 10 || entry.start - line.end > 1.15 || entry.end - line.start > 7 ||
        (line.parts.length >= 4 && /[.!?]$/.test(line.parts.at(-1).word || ""))) {
      line = { start: entry.start, end: entry.end, parts: [] }
      lines.push(line)
    }
    line.parts.push(entry)
    line.end = Math.max(line.end, entry.end)
  }
  return lines
}

function replaceWords(words, range, text) {
  const inside = words.filter(word => word.start >= range.start && word.end <= range.end)
  const tokens = text.trim().split(/\s+/).filter(Boolean)
  const width = (range.end - range.start) / tokens.length
  if (tokens.length !== inside.length && width < .015) throw new Error("Fragmentul este prea scurt pentru textul introdus.")
  const edits = tokens.map((word, i) => tokens.length === inside.length
    ? { ...inside[i], word }
    : { word, start:range.start+i*width, end:i===tokens.length-1 ? range.end : range.start+(i+1)*width })
  return words.filter(word => word.start < range.start || word.end > range.end)
    .concat(edits).sort((a,b) => a.start-b.start)
}

function parseWords(text) {
  return text.split(/\r?\n/).filter(line => line.trim()).map(line => {
    const parts = line.trim().match(/^(\d+(?:[.,]\d+)?)\s+(\d+(?:[.,]\d+)?)\s+(.+)$/)
    if (!parts) throw new Error("Folosește câte un rând de forma 12.30 12.60 cuvânt.")
    return { start:Number(parts[1].replace(",",".")), end:Number(parts[2].replace(",",".")), word:parts[3] }
  })
}
const timedText = (words) => words.map(w => `${w.start} ${w.end} ${w.word}`).join("\n")

export function usePlayback(job) {
  const player = useRef(null)
  const stopAt = useRef(0)
  const pending = useRef(null)
  const [active, setActive] = useState(null)
  const [position, setPosition] = useState(0)
  const [error,setError] = useState("")
  function stop() {
    const audio = player.current
    if (pending.current && audio) audio.removeEventListener("loadedmetadata", pending.current)
    pending.current = null
    audio?.pause()
    setActive(null)
  }
  useEffect(() => {
    stop()
    setError("")
    return () => player.current?.pause()
  }, [job?.job_id])
  function play(owner, range, toggle = false, onSeek) {
    const audio = player.current
    if (!audio || !job?.song) return
    if (toggle && active === owner) { stop(); return }
    stop()
    setError("")
    stopAt.current = range.end
    setActive(owner)
    setPosition(range.start)
    function start() {
      pending.current = null
      audio.currentTime = range.start
      onSeek?.()
      audio.play().catch(() => { setError("Piesa nu a putut fi redată."); stop() })
    }
    if (audio.readyState >= 1) start()
    else {
      pending.current = start
      audio.addEventListener("loadedmetadata", start, { once:true })
      audio.load()
    }
  }
  const element = <audio ref={player} src={fileUrl(job?.song)} preload="none" onEnded={stop}
    onError={() => { if (active) { setError("Piesa nu a putut fi redată."); stop() } }}
    onTimeUpdate={event => {
      const current = event.currentTarget.currentTime
      setPosition(current)
      if (current >= stopAt.current) stop()
    }} />
  return { element, active, position, error, play, stop }
}

function LyricRows({ words, review, duration, onEdit, listen }) {
  const lines = makeLines(words, review)
  if (!lines.length) return <p className="label">Nu s-au detectat versuri în acest interval.</p>
  return <ul className="lyrics-timeline" aria-label="Versuri sincronizate">
    {lines.map((line, i) => {
      const known = line.parts.filter(part => !part.unclear)
      return <li key={`${line.start}-${i}`}>
        <button className="btn line-play" type="button" aria-label={`Ascultă rândul de la ${time(line.start)}`} onClick={() => listen(around(line,duration))}>{time(line.start)}</button>
        <div className="lyric-text">{line.parts.map((part,index) => <span key={index}>{index > 0 && " "}
          {part.unclear ? <mark><button type="button" aria-label={`Ascultă pasajul neclar și contextul de la ${time(part.start)}`} onClick={() => listen(around(part,duration))}>▶ Neclar</button>
            {part.suggestion && <span className="lyric-suggestion">{part.suggestion}</span>}
            {onEdit && <button type="button" onClick={() => onEdit(part,part.suggestion || "")}>
              {part.suggestion ? "Verifică propunerea" : "Corectează pasajul"}</button>}</mark> : part.word}
        </span>)}</div>
        {onEdit && known.length > 0 && <button className="btn line-edit" type="button" onClick={() => onEdit({start:known[0].start,end:known.at(-1).end},known.map(w=>w.word).join(" "))}>Editează rândul</button>}
      </li>
    })}
  </ul>
}

export function ReferenceLyrics({ lines, duration, playback }) {
  if (!lines.length) return null
  const pending = lines.some(line => line.status === "needs_review")
  return <article className="card song-section reference-lyrics">
    <h3>Versuri din fișier</h3>
    {pending && <p className="warning">Rândurile marcate au timpi de verificat. Versurile sincronizate pentru karaoke apar mai jos.</p>}
    <ol className="lyrics-timeline" aria-label="Versuri din fișier în ordinea originală">
      {lines.map((line, index) => {
        if (line.status === "heading") return <li className="reference-heading" key={index}><strong>{line.text}</strong></li>
        const timed = Number.isFinite(line.start) && Number.isFinite(line.end) && line.end > line.start
        const review = line.status === "needs_review"
        return <li key={index}>
          {timed ? <button className="btn line-play" type="button" aria-label={`Ascultă ${review ? "contextul" : "rândul"} de la ${time(line.start)}`}
            onClick={() => playback.play("reference-"+index, around(line,duration), true)}>
            {playback.active === "reference-"+index ? "■" : review ? "▶" : time(line.start)}
          </button> : <span aria-hidden="true" />}
          <div className="lyric-text">{line.text} {review && <mark className="reference-review">Timp de verificat</mark>}</div>
        </li>
      })}
    </ol>
  </article>
}

function TrimEditor({ start, end, setBounds, job, playback, owner }) {
  const video = useRef(null)
  const duration = job.duration
  const active = playback.active === owner + "-trim"
  const maximum = Math.floor(duration * 100) / 100
  const left = Math.max(0, Math.min(100, Number(start) / duration * 100))
  const right = Math.max(left, Math.min(100, Number(end) / duration * 100))
  useEffect(() => {
    if (!active && video.current && !video.current.paused) video.current.pause()
  }, [active])
  useEffect(() => {
    if (active && video.current?.readyState >= 1 && Math.abs(video.current.currentTime - playback.position) > .3) {
      video.current.currentTime = playback.position
    }
  }, [active, playback.position])
  function change(event, edge) {
    const value = Number(event.target.value)
    playback.stop()
    if (edge === "start") setBounds({ start:Math.min(Number(end)-8,Math.max(0,Number(end)-20,value)).toFixed(2), end })
    else setBounds({ start, end:Math.max(Number(start)+8,Math.min(maximum,Number(start)+20,value)).toFixed(2) })
  }
  function preview() {
    if (active) { playback.stop(); return }
    if (!validBounds(start,end,duration)) return
    playback.play(owner+"-trim",{start:Number(start),end:Number(end)},false,() => {
      if (!video.current) return
      video.current.currentTime=Number(start)
      video.current.play().catch(()=>{})
    })
  }
  return <div className="trim">
    {job.source_video && <video ref={video} className="trim-video" src={fileUrl(job.source_video)} aria-label="Previzualizare video original" playsInline muted preload="metadata"
      onLoadedMetadata={event => {event.currentTarget.currentTime=Number(start)}} />}
    <div className="trim-controls">
      <label>Start (s) <input aria-label="Start (s)" type="number" step=".01" min="0" max={maximum} value={start} onChange={event=>setBounds({start:event.target.value,end})} /></label>
      <button className="btn" type="button" onClick={preview} disabled={!validBounds(start,end,duration)}>{active?"■ Oprește previzualizarea":"▶ Ascultă selecția"}</button>
      <label>Final (s) <input aria-label="Final (s)" type="number" step=".01" min="0" max={maximum} value={end} onChange={event=>setBounds({start,end:event.target.value})} /></label>
    </div>
    <div className="trim-track" style={{"--trim-left":left+"%","--trim-right":right+"%","--trim-position":(active ? playback.position/duration*100 : left)+"%"}}>
      <div className="trim-selection" /><div className="trim-playhead" />
      <input className="trim-range" type="range" min="0" max={maximum} step=".01" value={start} aria-label="Începutul momentului" aria-valuetext={time(start)} onChange={e=>change(e,"start")} />
      <input className="trim-range" type="range" min="0" max={maximum} step=".01" value={end} aria-label="Sfârșitul momentului" aria-valuetext={time(end)} onChange={e=>change(e,"end")} />
    </div>
    <div className="trim-times label"><span>0:00</span><span>{time(duration)}</span></div>
  </div>
}

function validBounds(start,end,duration) {
  const length = Number(end)-Number(start)
  return start !== "" && end !== "" && Number(start)>=0 && Number(end)<=duration && length>=7.999 && length<=20.001
}

export function LyricsEditor({ item, hookIndex, editable, job, playback, revise }) {
  const isHook = hookIndex !== undefined
  const owner = isHook ? `hook-${hookIndex}` : `section-${item.id}`
  const review = item.review || item.lyrics_review || []
  const [words,setWords] = useState(() => timedText(item.words || []))
  const [label,setLabel] = useState(item.label || "")
  const [bounds,setBounds] = useState({start:item.start,end:item.end})
  const [working,setWorking] = useState(false)
  const [status,setStatus] = useState("")
  const [target,setTarget] = useState(null)
  const [text,setText] = useState("")
  const [open,setOpen] = useState(false)
  const [dirty,setDirty] = useState(false)
  const sectionName = isHook ? "Corectează intervalul și versurile" : "Corectează secțiunea"

  useEffect(() => {
    if (dirty) return
    setWords(timedText(item.words || []))
    setBounds({start:item.start,end:item.end})
    setLabel(item.label || "")
  }, [item.words,item.start,item.end,item.label,dirty])

  function restore() {
    const initial = item.automatic || item
    setWords(timedText(initial.words || []))
    setBounds({start:initial.start ?? item.start,end:initial.end ?? item.end})
    setLabel(initial.label ?? item.label ?? "")
    setDirty(true)
  }

  async function save(event) {
    event.preventDefault()
    setWorking(true); setStatus("")
    try {
      let edit
      if (isHook) {
        if (!validBounds(bounds.start,bounds.end,job.duration)) throw new Error("Alege un interval de 8–20 s în interiorul piesei.")
        const start=Number(bounds.start), end=Number(bounds.end)
        const added=(job.lyrics_sections || []).flatMap(section=>section.words).filter(w=>w.end<=item.start || w.start>=item.end)
        const bounded=parseWords(words).concat(added).filter(w=>Math.round(w.start*100)/100>=start && Math.round(w.end*100)/100<=end)
        edit={start,end,words:bounded}
      } else {
        edit={label}
        if (words!==timedText(item.words || [])) edit.words=parseWords(words)
      }
      const result=await revise(isHook?`/hooks/${hookIndex}`:`/sections/${encodeURIComponent(item.id)}`,"PATCH",edit)
      setStatus(result.message || "Modificările au fost salvate.")
      setDirty(false)
    } catch (error) {setStatus(error.message)}
    finally {setWorking(false)}
  }

  function applyText() {
    try {
      setWords(timedText(replaceWords(parseWords(words),target,text)))
      setTarget(null)
      setDirty(true)
      setStatus("Text aplicat. Salvează pentru a păstra corecția.")
    } catch (error) {setStatus(error.message)}
  }

  return <>
    <LyricRows words={item.words || []} review={review} duration={job.duration}
      listen={range=>playback.play(owner,range)}
      onEdit={editable ? (range,value)=>{setTarget(range);setText(value);setOpen(true);setStatus("")} : undefined} />
    {editable && <details open={open} onToggle={event=>setOpen(event.currentTarget.open)}>
      <summary>{sectionName}</summary>
      <form className="lyric-form" onSubmit={save}>
        {target && <div className="lyric-fix">
          <label>Textul fragmentului<textarea rows="2" value={text} onChange={event=>setText(event.target.value)} autoFocus /></label>
          <div className="actions"><button className="btn" type="button" onClick={()=>playback.play(owner,around(target,job.duration))}>▶ Ascultă cu context</button>
            <button type="button" className="btn primary" onClick={applyText}>Aplică textul</button></div>
        </div>}
        {isHook ? <TrimEditor {...bounds} setBounds={value=>{setBounds(value);setDirty(true)}} job={job} playback={playback} owner={owner} />
          : <label>Nume <input value={label} maxLength="80" required onChange={e=>{setLabel(e.target.value);setDirty(true)}} /></label>}
        <details><summary>Timpii exacți ai cuvintelor</summary>
          <label>Start, final și cuvânt pe fiecare rând<textarea rows="5" spellCheck={false} value={words} onChange={e=>{setWords(e.target.value);setDirty(true)}} /></label>
        </details>
        <div className="actions">
          {(item.automatic || isHook) && <button type="button" className="btn" onClick={restore}>Încarcă propunerea automată</button>}
          <button type="submit" className="btn primary" disabled={working || job.revision?.status==="pending"}>{isHook ? "Salvează și regenerează" : "Salvează secțiunea"}</button>
        </div>
        <p data-section-status={!isHook || undefined} className="label" role="status">{status}</p>
      </form>
    </details>}
  </>
}
