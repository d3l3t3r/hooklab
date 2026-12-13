import { useEffect, useMemo, useRef, useState } from "react"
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
  if (tokens.length && tokens.length !== inside.length && width < .015) {
    throw new Error("Fragmentul este prea scurt pentru textul introdus.")
  }
  const edits = tokens.map((word, i) => tokens.length === inside.length
    ? { ...inside[i], word }
    : { word, start:Number((range.start+i*width).toFixed(2)), end:Number((i===tokens.length-1 ? range.end : range.start+(i+1)*width).toFixed(2)) })
  return words.filter(word => word.start < range.start || word.end > range.end)
    .concat(edits).sort((a,b) => a.start-b.start)
}

function shiftWords(words, delta, minStart, maxEnd) {
  let prevEnd = minStart
  const shifted = []
  for (const w of words) {
    const dur = Math.max(0.04, w.end - w.start)
    let start = Math.max(minStart, Math.min(maxEnd - 0.04, w.start + delta))
    if (start < prevEnd) start = prevEnd
    let end = Math.min(maxEnd, Math.max(start + 0.04, start + dur))
    if (end <= start + 0.005) continue
    start = Number(start.toFixed(2))
    end = Number(end.toFixed(2))
    if (end <= start) continue
    shifted.push({ ...w, start, end })
    prevEnd = end
  }
  return shifted
}

function parseWords(text) {
  return text.split(/\r?\n/).filter(line => line.trim()).map(line => {
    const parts = line.trim().match(/^(\d+(?:[.,]\d+)?)\s+(\d+(?:[.,]\d+)?)\s+(.+)$/)
    if (!parts) throw new Error("Folosește câte un rând de forma 12.30 12.60 cuvânt.")
    return { start:Number(parts[1].replace(",",".")), end:Number(parts[2].replace(",",".")), word:parts[3] }
  })
}
const timedText = (words) => words.map(w => `${w.start} ${w.end} ${w.word}`).join("\n")

function fallbackWaveform(count = 140) {
  return Array.from({ length: count }, (_, i) => {
    const x = i / count
    const base = 30 + 38 * Math.abs(Math.sin(x * Math.PI * 5.5)) + 22 * Math.abs(Math.sin(x * 37.3))
    return Math.max(14, Math.min(96, Math.round(base)))
  })
}

function findPhraseStart(job, currentStart) {
  const allWords = (job.lyrics_sections || [])
    .flatMap(section => section.words || [])
    .slice()
    .sort((a, b) => a.start - b.start)
  if (!allWords.length) return null
  // Caută cuvântul care conține sau e imediat înainte/după currentStart
  let idx = allWords.findIndex(w => w.end >= currentStart - 0.15)
  if (idx < 0) idx = allWords.length - 1
  // Mergi înapoi până la începutul frazei (pauză > 0.55 s sau max 8 cuvinte)
  let steps = 0
  while (idx > 0 && steps < 8 && (allWords[idx].start - allWords[idx - 1].end) <= 0.55) {
    idx--
    steps++
  }
  return Math.max(0, Number((allWords[idx].start - 0.30).toFixed(2)))
}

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
            {onEdit && <button type="button" onClick={() => onEdit(part,"")}>Corectează pasajul</button>}</mark> : part.word}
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
  const trackRef = useRef(null)
  const dragRef = useRef(null)
  const duration = Number(job.duration) || 0
  const active = playback.active === owner + "-trim"
  const maximum = Math.floor(duration * 100) / 100
  const sNum = Number(start) || 0
  const eNum = Number(end) || 0
  const clipLen = Math.max(0, eNum - sNum)
  const left = duration ? Math.max(0, Math.min(100, sNum / duration * 100)) : 0
  const right = duration ? Math.max(left, Math.min(100, eNum / duration * 100)) : 100
  const playPos = duration ? Math.max(0, Math.min(100, (active ? playback.position : sNum) / duration * 100)) : 0
  const bars = useMemo(
    () => (Array.isArray(job.waveform) && job.waveform.length >= 20 ? job.waveform : fallbackWaveform(140)),
    [job.waveform]
  )
  const hasLyrics = (job.lyrics_sections || []).some(s => (s.words || []).length > 0)

  useEffect(() => {
    if (!active && video.current && !video.current.paused) video.current.pause()
  }, [active])
  useEffect(() => {
    if (active && video.current?.readyState >= 1 && Math.abs(video.current.currentTime - playback.position) > .3) {
      video.current.currentTime = playback.position
    }
  }, [active, playback.position])

  function playRange(nextStart, nextEnd) {
    if (!validBounds(nextStart, nextEnd, duration)) return
    playback.play(owner + "-trim", { start: Number(nextStart), end: Number(nextEnd) }, false, () => {
      if (!video.current) return
      video.current.currentTime = Number(nextStart)
      video.current.play().catch(() => {})
    })
  }

  function preview() {
    if (active) { playback.stop(); return }
    playRange(start, end)
  }

  function startDrag(event, mode) {
    if (!trackRef.current || !duration) return
    event.preventDefault()
    event.stopPropagation()
    playback.stop()
    event.currentTarget.setPointerCapture?.(event.pointerId)
    const rect = trackRef.current.getBoundingClientRect()
    dragRef.current = {
      mode,
      startX: event.clientX,
      rectWidth: Math.max(1, rect.width),
      initStart: sNum,
      initEnd: eNum,
      lastStart: sNum,
      lastEnd: eNum,
    }
  }

  function onDragMove(event) {
    const drag = dragRef.current
    if (!drag) return
    const deltaSec = ((event.clientX - drag.startX) / drag.rectWidth) * duration
    let nextStart = drag.initStart
    let nextEnd = drag.initEnd
    if (drag.mode === "move") {
      const span = drag.initEnd - drag.initStart
      nextStart = Math.max(0, Math.min(maximum - span, drag.initStart + deltaSec))
      nextEnd = nextStart + span
    } else if (drag.mode === "start") {
      nextStart = Math.max(0, Math.min(drag.initEnd - 8, Math.max(drag.initEnd - 20, drag.initStart + deltaSec)))
    } else if (drag.mode === "end") {
      nextEnd = Math.min(maximum, Math.max(drag.initStart + 8, Math.min(drag.initStart + 20, drag.initEnd + deltaSec)))
    }
    nextStart = Number(nextStart.toFixed(2))
    nextEnd = Number(nextEnd.toFixed(2))
    drag.lastStart = nextStart
    drag.lastEnd = nextEnd
    setBounds({ start: nextStart.toFixed(2), end: nextEnd.toFixed(2) })
    if (video.current && video.current.readyState >= 1) video.current.currentTime = nextStart
  }

  function endDrag() {
    const drag = dragRef.current
    if (!drag) return
    dragRef.current = null
    playRange(drag.lastStart, drag.lastEnd)
  }

  function clickTrack(event) {
    if (dragRef.current || !trackRef.current || !duration) return
    if (event.target.closest(".ig-window")) return
    const rect = trackRef.current.getBoundingClientRect()
    const ratio = Math.max(0, Math.min(1, (event.clientX - rect.left) / Math.max(1, rect.width)))
    const span = Math.max(8, Math.min(20, clipLen || 12))
    const targetStart = Math.max(0, Math.min(maximum - span, ratio * duration - span / 2))
    const nextStart = Number(targetStart.toFixed(2))
    const nextEnd = Number((nextStart + span).toFixed(2))
    setBounds({ start: nextStart.toFixed(2), end: nextEnd.toFixed(2) })
    playRange(nextStart, nextEnd)
  }

  function onWindowKeyDown(event) {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return
    event.preventDefault()
    const step = (event.shiftKey ? 0.1 : 0.5) * (event.key === "ArrowRight" ? 1 : -1)
    const span = eNum - sNum
    const nextStart = Math.max(0, Math.min(maximum - span, sNum + step))
    const nextEnd = nextStart + span
    setBounds({ start: nextStart.toFixed(2), end: nextEnd.toFixed(2) })
  }

  function snapToPhrase() {
    const snapped = findPhraseStart(job, sNum)
    if (snapped === null) return
    const span = Math.max(8, Math.min(20, clipLen || 12))
    const nextStart = Math.max(0, Math.min(maximum - span, snapped))
    const nextEnd = Number((nextStart + span).toFixed(2))
    setBounds({ start: nextStart.toFixed(2), end: nextEnd.toFixed(2) })
    playRange(nextStart, nextEnd)
  }

  return <div className="trim ig-trim">
    {job.source_video && <video ref={video} className="trim-video" src={fileUrl(job.source_video)} aria-label="Previzualizare video original" playsInline muted preload="metadata"
      onLoadedMetadata={event => {event.currentTarget.currentTime=sNum}} />}
    <div className="ig-header">
      <span className="label">Trage fereastra pe piesă (stil Instagram) · <strong>{time(sNum)} – {time(eNum)}</strong> ({clipLen.toFixed(1)} s)</span>
      <div className="actions">
        <button className="btn primary" type="button" onClick={preview} disabled={!validBounds(start,end,duration)}>
          {active ? "■ Oprește" : "▶ Ascultă selecția"}
        </button>
        {hasLyrics && <button className="btn" type="button" onClick={snapToPhrase} title="Aliniază începutul la începutul versului">
          ↤ Începe cu vers complet
        </button>}
      </div>
    </div>

    <div ref={trackRef} className="ig-wave" onClick={clickTrack}
      style={{"--trim-left": left + "%", "--trim-right": right + "%", "--trim-position": playPos + "%"}}>
      <div className="ig-bars" aria-hidden="true">
        {bars.map((amp, i) => {
          const pct = (i + 0.5) / bars.length * 100
          const inside = pct >= left && pct <= right
          return <span key={i} className={`ig-bar ${inside ? "inside" : ""}`} style={{ height: `${Math.max(12, amp)}%` }} />
        })}
      </div>
      <div className="ig-dim ig-dim-left" aria-hidden="true" />
      <div className="ig-dim ig-dim-right" aria-hidden="true" />
      <div className="ig-window" role="slider" tabIndex={0} aria-label="Mută fereastra selectată din piesă"
        aria-valuemin={0} aria-valuemax={maximum} aria-valuenow={sNum} aria-valuetext={`${time(sNum)} – ${time(eNum)}`}
        onPointerDown={e => startDrag(e, "move")} onPointerMove={onDragMove} onPointerUp={endDrag} onPointerCancel={endDrag}
        onKeyDown={onWindowKeyDown}>
        <div className="ig-handle ig-handle-left" role="presentation" title="Trage pentru a schimba începutul (8–20 s)"
          onPointerDown={e => startDrag(e, "start")} onPointerMove={onDragMove} onPointerUp={endDrag} onPointerCancel={endDrag} />
        <span className="ig-grip" aria-hidden="true">⇄ {clipLen.toFixed(1)}s</span>
        <div className="ig-handle ig-handle-right" role="presentation" title="Trage pentru a schimba finalul (8–20 s)"
          onPointerDown={e => startDrag(e, "end")} onPointerMove={onDragMove} onPointerUp={endDrag} onPointerCancel={endDrag} />
      </div>
      <div className="ig-playhead" aria-hidden="true" />
    </div>

    <div className="trim-times label"><span>0:00</span><span>{time(duration)}</span></div>
    <div className="trim-controls">
      <label className="label">Start (s) <input aria-label="Start (s)" type="number" step=".05" min="0" max={maximum} value={start} onChange={event=>setBounds({start:event.target.value,end})} /></label>
      <label className="label">Final (s) <input aria-label="Final (s)" type="number" step=".05" min="0" max={maximum} value={end} onChange={event=>setBounds({start,end:event.target.value})} /></label>
    </div>
  </div>
}

function validBounds(start,end,duration) {
  const length = Number(end)-Number(start)
  return start !== "" && end !== "" && Number(start)>=0 && Number(end)<=duration && length>=7.999 && length<=20.001
}

export function LyricsEditor({ item, hookIndex, editable, job, playback, revise, open: controlledOpen, onOpenChange }) {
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
  const [internalOpen,setInternalOpen] = useState(false)
  const [dirty,setDirty] = useState(false)
  const [offsetAccum, setOffsetAccum] = useState(0)
  const open = controlledOpen !== undefined ? controlledOpen : internalOpen
  const setOpen = (next) => {
    if (onOpenChange) onOpenChange(next)
    else setInternalOpen(next)
  }
  const sectionName = isHook ? "Editează secvența audio și versurile" : "Corectează secțiunea"

  useEffect(() => {
    if (dirty) return
    setWords(timedText(item.words || []))
    setBounds({start:item.start,end:item.end})
    setLabel(item.label || "")
    setOffsetAccum(0)
  }, [item.words,item.start,item.end,item.label,dirty])

  function restore() {
    const initial = item.automatic || item
    setWords(timedText(initial.words || []))
    setBounds({start:initial.start ?? item.start,end:initial.end ?? item.end})
    setLabel(initial.label ?? item.label ?? "")
    setOffsetAccum(0)
    setDirty(true)
  }

  function nudgeLyrics(delta) {
    try {
      const parsed = parseWords(words)
      if (!parsed.length) return
      const minStart = Number(bounds.start)
      const maxEnd = Number(bounds.end)
      const next = shiftWords(parsed, delta, minStart, maxEnd)
      setWords(timedText(next))
      setOffsetAccum(prev => Number((prev + delta).toFixed(2)))
      setDirty(true)
      setStatus(`Versuri deplasate cu ${delta > 0 ? "+" : ""}${delta.toFixed(2)} s. Apasă „Salvează și regenerează”.`)
    } catch (error) {
      setStatus(error.message)
    }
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
      setOffsetAccum(0)
    } catch (error) {setStatus(error.message)}
    finally {setWorking(false)}
  }

  function applyText() {
    try {
      setWords(timedText(replaceWords(parseWords(words),target,text)))
      setTarget(null)
      setDirty(true)
      setStatus("Text aplicat. Salvează pentru a regenera clipurile cu noile versuri.")
    } catch (error) {setStatus(error.message)}
  }

  function startAddManualLyrics() {
    setTarget({ start: Number(bounds.start) + 0.3, end: Number(bounds.end) - 0.3 })
    setText("")
    setOpen(true)
    setStatus("")
  }

  const parsedHasWords = words.trim().length > 0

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
            <button type="button" className="btn primary" onClick={applyText}>Aplică textul</button>
            <button type="button" className="btn" onClick={()=>setTarget(null)}>Renunță</button></div>
        </div>}
        {isHook ? <TrimEditor {...bounds} setBounds={value=>{setBounds(value);setDirty(true)}} job={job} playback={playback} owner={owner} />
          : <label>Nume <input value={label} maxLength="80" required onChange={e=>{setLabel(e.target.value);setDirty(true)}} /></label>}
        {isHook && <div className="sync-bar">
          <span className="label">Decalaj sincronizare versuri{offsetAccum ? ` (${offsetAccum > 0 ? "+" : ""}${offsetAccum.toFixed(2)}s)` : ""}:</span>
          <div className="actions">
            {[-0.25, -0.10, 0.10, 0.25].map(delta => (
              <button key={delta} type="button" className="btn" disabled={!parsedHasWords} onClick={() => nudgeLyrics(delta)}>
                {delta > 0 ? `+${delta.toFixed(2)}s` : `${delta.toFixed(2)}s`}
              </button>
            ))}
            {!parsedHasWords && <button type="button" className="btn" onClick={startAddManualLyrics}>+ Adaugă versuri manual</button>}
          </div>
        </div>}
        <details><summary>Avansat: timpii exacți ai cuvintelor</summary>
          <label>Start, final și cuvânt pe fiecare rând<textarea rows="5" spellCheck={false} value={words} onChange={e=>{setWords(e.target.value);setDirty(true)}} /></label>
        </details>
        <div className="actions">
          {(item.automatic || isHook) && <button type="button" className="btn" onClick={restore}>Încarcă propunerea automată</button>}
          <button type="submit" className="btn primary" disabled={working || job.revision?.status==="pending"}>{isHook ? "Salvează și regenerează clipurile" : "Salvează secțiunea"}</button>
        </div>
        <p data-section-status={!isHook || undefined} className="label" role="status">{status}</p>
      </form>
    </details>}
  </>
}
