import { useCallback, useRef, useState } from "react"
import { motion, useReducedMotion } from "motion/react"
import { ChevronLeft, ChevronRight, GalleryHorizontal, LayoutGrid } from "lucide-react"
import { sourceNames, templateNames } from "../api"
import { ClipPreview } from "./generation"

export function ClipGallery({ clips, job, editable, revise }) {
  const [picked, setPicked] = useState(null)
  const [layout, setLayout] = useState("carousel")
  const touch = useRef(null)
  const reduced = useReducedMotion()
  const current = Math.max(0, clips.findIndex((clip) => clip.id === picked))
  const [height, setHeight] = useState(null)

  function pick(index) {
    const next = clips[Math.max(0, Math.min(clips.length - 1, index))]
    if (next) setPicked(next.id)
  }

  const measure = useCallback(element => {
    if (!element) return
    const observer = new ResizeObserver(() => setHeight(element.offsetHeight))
    observer.observe(element)
    return () => observer.disconnect()
  }, [])

  function keys(event) {
    if (layout !== "carousel" || event.target !== event.currentTarget) return
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return
    event.preventDefault()
    pick(current + (event.key === "ArrowRight" ? 1 : -1))
  }

  return <section className="clip-gallery" aria-label="Variante clipuri">
    {clips.length > 1 && <div className="gallery-toolbar">
      <span className="label">{clips.length} variante</span>
      <div className="actions" aria-label="Afișare variante">
        <button className="btn icon-btn" type="button" aria-label="Afișare carusel" aria-pressed={layout === "carousel"} onClick={() => setLayout("carousel")}><GalleryHorizontal size={16} /></button>
        <button className="btn icon-btn" type="button" aria-label="Afișare grilă" aria-pressed={layout === "grid"} onClick={() => setLayout("grid")}><LayoutGrid size={16} /></button>
      </div>
    </div>}
    <div className={layout === "grid" || clips.length === 1 ? "clips" : "clip-carousel"}
      tabIndex={layout === "carousel" && clips.length > 1 ? 0 : undefined} onKeyDown={keys}
      aria-roledescription={layout === "carousel" && clips.length > 1 ? "carusel" : undefined}
      aria-label="Previzualizări clipuri" style={layout === "carousel" && clips.length > 1 && height ? { height } : undefined}
      onTouchStart={event => { touch.current = event.touches[0]?.clientX }}
      onTouchEnd={event => {
        if (layout !== "carousel" || touch.current == null) return
        const delta = event.changedTouches[0].clientX - touch.current
        touch.current = null
        if (Math.abs(delta) > 40) pick(current + (delta < 0 ? 1 : -1))
      }}>
      {clips.map((clip, index) => {
        const carousel = layout === "carousel" && clips.length > 1
        const offset = index - current
        const active = !carousel || offset === 0
        return <motion.div key={clip.id}
          className={carousel ? "clip-slide" : undefined}
          ref={carousel && active ? measure : undefined}
          initial={false}
          animate={{ x: carousel ? `${offset * 96}%` : 0, scale: active ? 1 : .78,
            rotateY: active || reduced ? 0 : offset > 0 ? -18 : 18,
            opacity: active ? 1 : Math.abs(offset) === 1 ? .55 : 0 }}
          transition={reduced ? { duration: 0 } : { duration: .5, ease: [.22, 1, .36, 1] }}
          style={carousel ? { zIndex: active ? 20 : 10 - Math.abs(offset), pointerEvents: Math.abs(offset) > 1 ? "none" : "auto" } : undefined}>
          <div inert={!active} aria-hidden={!active || undefined}>
            <ClipPreview clip={clip} job={job} editable={editable} revise={revise} active={active} />
          </div>
          {carousel && Math.abs(offset) === 1 && <button className="clip-slide-target" type="button" onClick={() => pick(index)}
            aria-label={`Arată clipul ${index + 1} · ${templateNames[clip.template] || clip.template} · ${sourceNames[clip.source] || ""}`} />}
        </motion.div>
      })}
    </div>
    {layout === "carousel" && clips.length > 1 && <div className="carousel-controls">
      <button className="btn icon-btn" type="button" aria-label="Clipul anterior" onClick={() => pick(current - 1)} disabled={current === 0}><ChevronLeft size={18}/></button>
      <div className="carousel-dots">{clips.map((clip, index) => <button key={clip.id} className="carousel-dot" type="button"
        aria-label={`Clipul ${index + 1}`} aria-pressed={index === current} onClick={() => pick(index)} />)}</div>
      <button className="btn icon-btn" type="button" aria-label="Clipul următor" onClick={() => pick(current + 1)} disabled={current === clips.length - 1}><ChevronRight size={18}/></button>
    </div>}
  </section>
}
