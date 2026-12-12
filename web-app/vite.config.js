import { readFileSync } from "node:fs"
import { fileURLToPath } from "node:url"
import { defineConfig } from "vite"
import react from "@vitejs/plugin-react"
import tailwindcss from "@tailwindcss/vite"

const workflowPath = fileURLToPath(new URL("../web/index.html", import.meta.url))

// Keep the fallback page and the React app on the same workflow and API contract.
function hookLabWorkflow() {
  const modules = new Set(["virtual:hooklab-workflow", "virtual:hooklab-runtime"])
  return {
    name: "hooklab-workflow",
    resolveId(id) {
      return modules.has(id) ? "\0" + id : null
    },
    load(id) {
      if (!id.startsWith("\0") || !modules.has(id.slice(1))) return null
      this.addWatchFile(workflowPath)
      const html = readFileSync(workflowPath, "utf8")
      const style = html.match(/<style>([\s\S]*?)<\/style>/)
      const body = html.match(/<body>([\s\S]*?)<script>([\s\S]*?)<\/script>/)
      if (!style || !body) throw new Error("Cannot locate the HookLab workflow in web/index.html.")
      if (id.endsWith("runtime")) return body[2]
      return `export const markup = ${JSON.stringify(body[1])}; export const styles = ${JSON.stringify(style[1])};`
    },
    handleHotUpdate({ file, server }) {
      if (file !== workflowPath) return
      for (const id of modules) {
        const module = server.moduleGraph.getModuleById("\0" + id)
        if (module) server.moduleGraph.invalidateModule(module)
      }
      server.ws.send({ type: "full-reload" })
      return []
    },
  }
}

const backend = "http://127.0.0.1:8000"

export default defineConfig({
  base: "/web-app/",
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  plugins: [hookLabWorkflow(), react(), tailwindcss()],
  server: {
    proxy: Object.fromEntries(
      ["/jobs", "/history", "/capabilities", "/outputs", "/backup", "/fonts", "/brand", "/demo", "/fake_job.json"]
        .map((path) => [path, backend]),
    ),
  },
})
