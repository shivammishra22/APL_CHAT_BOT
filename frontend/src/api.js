// Thin client for the FastAPI backend (same origin in production, Vite proxy in dev).

const KEY_STORAGE = "apl.apiKey";

export const apiKey = {
  get: () => { try { return localStorage.getItem(KEY_STORAGE) || ""; } catch { return ""; } },
  set: (v) => { try { localStorage.setItem(KEY_STORAGE, v); } catch { /* storage disabled */ } },
};

const headers = (extra = {}) => {
  const h = { ...extra };
  const key = apiKey.get();
  if (key) h["X-API-Key"] = key;
  return h;
};

async function errorText(res) {
  try { const j = await res.json(); return j.detail || res.statusText; }
  catch { return res.statusText || `HTTP ${res.status}`; }
}

export async function getConfig() {
  const res = await fetch("/api/config");
  if (!res.ok) throw new Error(await errorText(res));
  return res.json();
}

export async function getReady() {
  try {
    const res = await fetch("/ready");
    return { ok: res.ok, ...(await res.json()) };
  } catch (e) {
    return { ok: false, status: "offline", error: String(e) };
  }
}

/**
 * Streams an answer. onEvent receives {type:"meta"|"token"|"done"|"error", ...}
 * Pass an AbortController signal to stop generation.
 */
export async function streamChat({ question, department, history, signal, onEvent }) {
  const res = await fetch("/api/chat/stream", {
    method: "POST",
    headers: headers({ "Content-Type": "application/json" }),
    body: JSON.stringify({ question, department: department || null, history }),
    signal,
  });
  if (!res.ok) throw new Error(res.status === 401 ? "Invalid or missing API key" : await errorText(res));

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let idx;
    while ((idx = buffer.indexOf("\n\n")) >= 0) {
      const raw = buffer.slice(0, idx).replace(/^data: /, "");
      buffer = buffer.slice(idx + 2);
      if (!raw.trim()) continue;
      const ev = JSON.parse(raw);
      if (ev.type === "error") throw new Error(ev.message);
      onEvent(ev);
    }
  }
}

export async function uploadDocument(file, department) {
  const form = new FormData();
  form.append("file", file);
  form.append("department", department);
  const res = await fetch("/api/upload", { method: "POST", headers: headers(), body: form });
  if (!res.ok) throw new Error(await errorText(res));
  return res.json();
}

export async function waitForJob(jobId, { intervalMs = 2000, timeoutMs = 10 * 60 * 1000 } = {}) {
  const started = Date.now();
  for (;;) {
    const res = await fetch(`/api/jobs/${jobId}`, { headers: headers() });
    if (!res.ok) throw new Error(await errorText(res));
    const job = await res.json();
    if (!["queued", "running"].includes(job.status)) return job;
    if (Date.now() - started > timeoutMs) throw new Error("Processing is taking long — check again later");
    await new Promise((r) => setTimeout(r, intervalMs));
  }
}
