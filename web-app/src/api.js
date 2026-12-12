export async function request(path, { method = "GET", data, signal } = {}) {
  const form = data instanceof FormData
  const response = await fetch(path, {
    method, signal, cache: "no-store",
    headers: data && !form ? { "Content-Type": "application/json" } : undefined,
    body: form ? data : data ? JSON.stringify(data) : undefined,
  })
  const result = await response.json().catch(() => ({}))
  if (!response.ok) {
    const error = new Error(typeof result.detail === "string" ? result.detail : "Cererea nu a putut fi procesată.")
    error.status = response.status
    throw error
  }
  return result
}

export const fileUrl = (file) => file && (/^(https?:\/\/|\/)/.test(file) ? file : "/" + file)
export const jobUrl = (id) => "/jobs/" + encodeURIComponent(id)
export const historyUrl = (id) => "/history/" + encodeURIComponent(id)
export const pageUrl = (params = "") => location.pathname + params
export const sourceNames = {
  library: "Bibliotecă locală", stock: "Pexels", mixed: "Bibliotecă locală + Pexels",
  original: "Video original", both: "Video original + bibliotecă locală",
  original_stock: "Video original + Pexels", all: "Video original + bibliotecă locală + Pexels",
}
export const statusNames = {
  queued: "În așteptare", hooks: "Detecție", lyrics: "Transcriere", captions: "Texte",
  render: "Randare", done: "Finalizat", error: "Eroare", pending: "În așteptare",
  ok: "Gata", applying: "Se aplică", approved: "Aprobată", declined: "Respinsă", resolved: "Rezolvată",
}
export const templateNames = { karaoke: "Karaoke", pov: "POV", beatcut: "Beatcut" }
export function time(seconds) {
  const whole = Math.max(0, Math.floor(Number(seconds) || 0))
  return Math.floor(whole / 60) + ":" + String(whole % 60).padStart(2, "0")
}
export function around(range, duration) {
  const end = Math.min(duration, Math.max(Math.min(duration, range.end + 2), 4))
  const start = Math.min(Math.max(0, range.start - 2), Math.max(0, end - 4))
  return { start, end }
}
