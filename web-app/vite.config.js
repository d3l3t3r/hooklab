import { fileURLToPath } from "node:url"
import { defineConfig } from "vite"
import react from "@vitejs/plugin-react"
import tailwindcss from "@tailwindcss/vite"

const backend = "http://127.0.0.1:8000"

export default defineConfig({
  base: "/web-app/",
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  plugins: [react(), tailwindcss()],
  server: {
    proxy: Object.fromEntries(
      ["/jobs", "/history", "/capabilities", "/outputs", "/backup", "/fonts", "/brand", "/demo", "/fake_job.json"]
        .map((path) => [path, backend]),
    ),
  },
})
