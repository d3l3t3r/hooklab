import { useEffect, useLayoutEffect, useRef, useState } from "react"
import { createPortal } from "react-dom"
import { createRoot } from "react-dom/client"
import { AnimatePresence, motion, useReducedMotion } from "motion/react"
import { markup, styles } from "virtual:hooklab-workflow"
import { Button } from "./components/ui/button"
import "./index.css"

const phrases = ["momentul.", "inspirația.", "viralul.", "hookul."]
const workflowMarkup = { __html: markup }
let runtime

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

function WorkflowApp() {
  const host = useRef(null)
  const [heading, setHeading] = useState(null)
  const [error, setError] = useState("")
  const query = new URLSearchParams(location.search)
  const reduced = useReducedMotion()
  const [intro, setIntro] = useState(() => {
    if (matchMedia("(prefers-reduced-motion: reduce)").matches || query.has("job") || query.has("view")) return false
    try { return !sessionStorage.getItem("hooklab-intro-seen") } catch { return true }
  })
  const dismissIntro = useRef(() => {
    try { sessionStorage.setItem("hooklab-intro-seen", "1") } catch { /* storage disabled */ }
    setIntro(false)
  }).current

  useLayoutEffect(() => {
    const line = host.current.querySelector(".hero-line")
    if (line) {
      const slot = document.createElement("span")
      line.replaceWith(slot)
      setHeading(slot)
    }
    runtime ??= import("virtual:hooklab-runtime")
    runtime.catch(() => setError("Interfața HookLab nu s-a putut porni. Reîncarcă pagina."))
  }, [])

  return (
    <>
      <style>{styles}</style>
      {error && <p role="alert" className="mx-auto max-w-3xl p-4">{error}</p>}
      <div ref={host} inert={intro && !reduced ? true : undefined} dangerouslySetInnerHTML={workflowMarkup} />
      {heading && createPortal(<AnimatedHeading />, heading)}
      <AnimatePresence>{intro && !reduced && <Intro onDone={dismissIntro} />}</AnimatePresence>
    </>
  )
}

createRoot(document.getElementById("root")).render(<WorkflowApp />)
