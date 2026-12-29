// Use an in-memory router. The v2 CLI starts a TCP server even in standalone mode.
import { join } from "node:path"

const emit = (event) => console.log(JSON.stringify(event))
let stage = "loading @opencode/sdk@2.5.1"
try {
  const root = join(process.cwd(), "node_modules", "@opencode", "sdk")
  const manifest = await Bun.file(join(root, "package.json")).json()
  if (manifest.version !== "2.5.1") throw new Error("SDK version mismatch")
  const { OpenCode } = await import(Bun.resolveSync("@opencode/sdk", process.cwd()))
  const input = JSON.parse(await Bun.stdin.text())
  stage = "creating the embedded session"
  await using host = await OpenCode.create()
  const session = await host.sessions.create({
    location: { directory: input.directory },
    title: input.title || "Transist",
    model: { providerID: "openrouter", id: input.model, variant: input.variant || undefined },
    permissions: [{ action: "*", resource: "*", effect: "deny" }],
  })
  const sessionID = session.id
  stage = "requesting the OpenRouter response"
  await host.sessions.prompt({ sessionID, text: input.prompt })
  await host.experimental.session.wait({ sessionID })
  const { data } = await host.message.list({ sessionID, type: "assistant", order: "desc", limit: 1 })
  const reply = data[0]
  if (reply?.error || reply?.finish !== "stop") throw new Error("incomplete response")
  const text = reply.content.filter(part => part.type === "text").map(part => part.text).join("")
  if (!text.trim()) throw new Error("empty response")
  emit({ type: "text", sessionID, part: { text } })
  if (reply.tokens) emit({ type: "step_finish", sessionID, part: { tokens: reply.tokens } })
} catch {
  // SDK exceptions can contain HTTP headers or request bodies.
  emit({ type: "error", error: { message: `OpenCode failed while ${stage}` } })
  process.exitCode = 1
}
