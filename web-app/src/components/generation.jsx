import { useEffect, useState } from "react"
import { fileUrl, request, sourceNames, templateNames, time } from "../api"

const basicSources = ["library", "stock", "mixed"]
const videoSources = ["original", "both", "original_stock", "all"]

export function UploadForm({ busy, onSubmit, mode }) {
  const [file, setFile] = useState(null)
  const [lyrics, setLyrics] = useState(null)
  const [duration, setDuration] = useState(null)
  const [source, setSource] = useState("library")
  const [capabilities, setCapabilities] = useState(null)
  const [error, setError] = useState("")
  const [dragging, setDragging] = useState(false)
  const isVideo = /\.mp4$/i.test(file?.name || "")

  useEffect(() => {
    if (mode !== "live") return
    const controller = new AbortController()
    request("/capabilities", { signal: controller.signal }).then(setCapabilities).catch(() => {})
    return () => controller.abort()
  }, [mode])

  useEffect(() => {
    if (!file) return
    const url = URL.createObjectURL(file)
    const probe = document.createElement(isVideo ? "video" : "audio")
    probe.preload = "metadata"
    probe.onloadedmetadata = () => setDuration(probe.duration)
    probe.src = url
    return () => { probe.onloadedmetadata = null; probe.removeAttribute("src"); URL.revokeObjectURL(url) }
  }, [file, isVideo])

  function pick(picked) {
    setFile(picked)
    setDuration(null)
    setError("")
    if (!/\.mp4$/i.test(picked?.name || "") && videoSources.includes(source)) setSource("library")
  }

  async function submit(event) {
    event.preventDefault()
    const form = event.currentTarget
    const limit = isVideo ? 500 : 50
    const issue = !file ? ["no_file", "Alege un fișier MP3 sau MP4."] :
      !file.size ? ["empty_file", "Fișierul încărcat e gol."] :
      !/\.(mp3|mp4)$/i.test(file.name) ? ["wrong_type", "Fișierul trebuie să fie MP3 sau MP4."] :
      file.size > limit * 1048576 ? [isVideo ? "video_too_large" : "too_large", `Fișierul e prea mare (maximum ${limit} MB).`] : null
    if (issue) {
      setError(issue[1])
      if (mode === "live") request("/history/input-error", { method:"POST", data:{ code:issue[0], filename:file?.name.slice(0,180) || "" } }).catch(() => {})
      return
    }
    const data = new FormData(form)
    data.set("mp3", file)
    if (lyrics) data.set("lyrics_txt", lyrics)
    else data.delete("lyrics_txt")
    setError("")
    try { await onSubmit(data) }
    catch (err) { setError(err.message === "Failed to fetch" ? "Serverul nu răspunde. E pornit?" : err.message) }
  }

  const warning = capabilities && [
    ["stock", "mixed", "original_stock", "all"].includes(source) && !capabilities.stock_configured && "Configurează cheia Pexels pe server.",
    ["library", "mixed", "both", "all"].includes(source) && !capabilities.library_count && "Biblioteca locală e goală. Adaugă un MP4 în assets/backgrounds.",
  ].filter(Boolean).join(" ")

  return <section id="secForm">
    <div className="sec-head label">Piesa</div>
    <form className="card upload-form" autoComplete="off" onSubmit={submit}>
      <label className={`drop ${dragging ? "over" : ""}`} onDragOver={event => { event.preventDefault(); setDragging(true) }}
        onDragLeave={() => setDragging(false)} onDrop={event => { event.preventDefault(); setDragging(false); if (event.dataTransfer.files[0]) pick(event.dataTransfer.files[0]) }}>
        <input type="file" id="mp3" name="mp3" accept=".mp3,.mp4,audio/mpeg,video/mp4" className="sr-only"
          onChange={event => pick(event.target.files[0] || null)} />
        <span className="drop-icon" aria-hidden="true">♫</span>
        <span><strong>{file?.name || "Alege un MP3 sau MP4"}</strong>
          <small>{file ? `${duration !== null && Number.isFinite(duration) ? time(duration) + " · " : ""}${(file.size / 1048576).toFixed(1)} MB`
            : "Trage fișierul aici sau apasă · MP3 până la 50 MB · MP4 până la 500 MB"}</small></span>
      </label>
      <div className="fields">
        <label className="field">Artist<input name="artist" placeholder="Nume Artist" /></label>
        <label className="field">Titlu<input name="title" placeholder="Titlul piesei" /></label>
        <label className="field">Limba<select name="language"><option value="auto">Automat</option><option value="ro">Română</option><option value="en">Engleză</option><option value="es">Spaniolă</option></select></label>
        <label className="field">Vibe<select name="vibe">{["auto","party","summer","sad","night","love"].map(value => <option key={value} value={value}>{value[0].toUpperCase()+value.slice(1)}</option>)}</select></label>
        <label className="field file">Versuri (opțional)<input name="lyrics_txt" type="file" accept=".txt,text/plain" className="sr-only"
          onChange={event => setLyrics(event.target.files[0] || null)} /><span>{lyrics?.name || "Alege .txt"}</span></label>
        <label className="field">Font<select name="font"><option value="montserrat">Montserrat</option><option value="anton">Anton</option></select></label>
        <label className="field full">Sursă clipuri<select id="videoSource" name="source_mode" value={source} onChange={event => setSource(event.target.value)}>
          <optgroup label="Fundaluri">{basicSources.map(value => <option key={value} value={value}>{sourceNames[value]}</option>)}</optgroup>
          {isVideo && <optgroup label="Cu videoclipul încărcat">{videoSources.map(value => <option key={value} value={value}>{sourceNames[value]}</option>)}</optgroup>}
        </select></label>
        {warning && <p className="full warning" role="status">{warning}</p>}
        <button id="go" className="btn primary full" disabled={busy}>{busy ? "Se generează…" : "Generează"}</button>
        {error && <p id="formMsg" className="full warning" role="alert">{error}</p>}
      </div>
    </form>
  </section>
}

export function ClipPreview({ clip, job, editable, revise, active = true }) {
  const [error, setError] = useState("")
  const [working, setWorking] = useState(false)
  const [copied, setCopied] = useState(false)
  const [selection, setSelection] = useState(null)
  const kept = clip.keep !== false
  useEffect(() => {
    if (selection === kept) setSelection(null)
  }, [selection, kept])
  const url = fileUrl(clip.file)
  const [readyUrl, setReadyUrl] = useState("")
  const [previewUrl, setPreviewUrl] = useState("")
  useEffect(() => { if (!active) setPreviewUrl("") }, [active])
  const name = templateNamesForClip(clip)
  async function act(path, method, data) {
    setWorking(true); setError("")
    try { await revise(path, method, data) }
    catch (err) { setError(err.message); setSelection(null) }
    finally { setWorking(false) }
  }

  async function copyCaption() {
    try {
      await navigator.clipboard.writeText([clip.caption, (job.hashtags || []).join(" ")].filter(Boolean).join("\n\n"))
      setCopied(true)
    } catch { setError("Textul se poate selecta și copia din card.") }
  }

  return <article className="clip">
    <div className="clip-frame">
      <span className="clip-badge">{name}</span>
      {clip.status === "ok" && url ? active && previewUrl === url ? <>
        <video key={url} src={url} controls playsInline autoPlay preload="metadata" aria-label={name}
          onLoadedMetadata={() => setReadyUrl(url)} onError={() => { setReadyUrl(url); setError("Previzualizarea nu a putut fi redată.") }} />
        {readyUrl !== url && <span className="clip-placeholder loading" role="status">Se încarcă previzualizarea…</span>}
      </> : <button className="btn primary" type="button" onClick={()=>setPreviewUrl(url)} aria-label={"Previzualizează "+name}>▶ Preview</button> : <span className={`clip-placeholder ${clip.status === "pending" ? "loading" : ""}`} role="status">
        {clip.status === "error" ? clip.error || "Clipul nu a putut fi randat." : clip.status === "ok" ? "Previzualizare indisponibilă pentru clipul simulat." : clip.loading_text || "Așteaptă randarea…"}
      </span>}
    </div>
    <div className="clip-info">
      {clip.caption && <p>{clip.caption}</p>}
      {clip.stock_material && <p className="label">
        <a href={clip.stock_material.url || "https://www.pexels.com/"} target="_blank" rel="noreferrer">Pexels {clip.stock_material.author}</a>
        {clip.stock_material.topic && <span> · {clip.stock_material.matched_by === "lyrics" ? "Versuri" : "Vibe"} · {clip.stock_material.topic}</span>}
      </p>}
      <div className="actions">
        {clip.caption && <button className="btn" type="button" onClick={copyCaption}>{copied ? "Copiat" : "Copiază"}</button>}
        {clip.status === "ok" && url && <a className="btn" href={url} download>Descarcă</a>}
        {editable && clip.status === "error" && <button className="btn" disabled={working} onClick={() => act(`/clips/${encodeURIComponent(clip.id)}/retry`, "POST")}>Reîncearcă acest clip</button>}
      </div>
      {editable && clip.status === "ok" && url && <label className="check"><input type="checkbox" checked={selection ?? kept} disabled={working || selection !== null}
        onChange={event => {
          const keep = event.target.checked
          setSelection(keep)
          act(`/clips/${encodeURIComponent(clip.id)}/selection`, "PATCH", {keep})
        }} /> Păstrează în ZIP</label>}
      {error && <p className="warning" role="status">{error}</p>}
    </div>
  </article>
}

function templateNamesForClip(clip) {
  const names = { karaoke:"Karaoke", pov:"POV", beatcut:"Beatcut" }
  return [templateNames[clip.template] || clip.template, sourceNames[clip.source]].filter(Boolean).join(" · ")
}
