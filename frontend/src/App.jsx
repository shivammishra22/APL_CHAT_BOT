import { useCallback, useEffect, useRef, useState } from "react";
import { Menu } from "lucide-react";
import Sidebar from "./components/Sidebar";
import Hero from "./components/Hero";
import Message from "./components/Message";
import Composer from "./components/Composer";
import { useChatSessions } from "./hooks/useChatSessions";
import { apiKey, getConfig, getReady, streamChat, uploadDocument, waitForJob } from "./api";
import { findDept } from "./departments";

export default function App() {
  const { sessions, active, setActiveId, createSession, deleteSession, updateMessages, uid } = useChatSessions();
  const [department, setDepartment] = useState(null);
  const [busy, setBusy] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [toast, setToast] = useState(null);
  const [status, setStatus] = useState(null);
  const [authRequired, setAuthRequired] = useState(false);
  const [keyOpen, setKeyOpen] = useState(false);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const abortRef = useRef(null);
  const inputRef = useRef(null);
  const endRef = useRef(null);

  // backend config + health (re-checked every 60 s)
  useEffect(() => {
    getConfig().then((c) => {
      setAuthRequired(c.auth_required);
      if (c.auth_required && !apiKey.get()) setKeyOpen(true);
    }).catch(() => {});
    const check = () => getReady().then(setStatus);
    check();
    const t = setInterval(check, 60000);
    return () => clearInterval(t);
  }, []);

  useEffect(() => { endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [active.messages]);

  const notify = (text, kind = "info", ms = 5000) => {
    setToast({ text, kind });
    if (ms) setTimeout(() => setToast((t) => (t?.text === text ? null : t)), ms);
  };

  const send = useCallback(async (question, deptOverride) => {
    const dept = deptOverride !== undefined ? deptOverride : department;
    if (deptOverride !== undefined) setDepartment(deptOverride);
    const sessionId = active.id;
    const history = active.messages
      .filter((m) => m.status !== "error" && m.content)
      .slice(-12)
      .map((m) => ({ role: m.role, content: m.content }));

    const botId = uid();
    updateMessages(sessionId, (msgs) => [
      ...msgs,
      { id: uid(), role: "user", content: question, department: dept },
      { id: botId, role: "assistant", content: "", status: "streaming" },
    ]);
    const patch = (fn) => updateMessages(sessionId, (msgs) => msgs.map((m) => (m.id === botId ? fn(m) : m)));

    const controller = new AbortController();
    abortRef.current = controller;
    setBusy(true);
    try {
      await streamChat({
        question, department: dept, history, signal: controller.signal,
        onEvent: (ev) => {
          if (ev.type === "meta") patch((m) => ({ ...m, meta: ev }));
          else if (ev.type === "token") patch((m) => ({ ...m, content: m.content + ev.content }));
          else if (ev.type === "done") patch((m) => ({ ...m, status: "done", sources: ev.sources, timings: ev.timings }));
        },
      });
    } catch (e) {
      if (e.name === "AbortError") patch((m) => ({ ...m, status: "stopped" }));
      else {
        patch((m) => ({ ...m, status: "error", error: e.message || "Something went wrong" }));
        if (/api key/i.test(e.message)) setKeyOpen(true);
      }
    } finally {
      setBusy(false);
      abortRef.current = null;
    }
  }, [active, department, updateMessages, uid]);

  const stop = () => abortRef.current?.abort();

  const upload = async (file) => {
    if (!department) return;
    setUploading(true);
    notify(`Uploading ${file.name} to ${findDept(department).label}…`, "info", 0);
    try {
      const job = await uploadDocument(file, department);
      notify(`Processing ${file.name} (OCR and indexing can take a minute)…`, "info", 0);
      const done = await waitForJob(job.job_id);
      if (done.status === "done") notify(`${file.name} is ready — you can ask about it now.`, "ok");
      else if (done.status === "busy") notify(done.detail, "warn", 8000);
      else notify(`Could not process ${file.name}: ${done.files?.[0]?.error || done.detail || "unknown error"}`, "bad", 9000);
    } catch (e) {
      notify(e.message, "bad", 8000);
    } finally {
      setUploading(false);
    }
  };

  const pickDepartment = (id) => { setDepartment(id); inputRef.current?.focus(); };
  const empty = active.messages.length === 0;

  return (
    <div className="app">
      <Sidebar
        sessions={sessions} activeId={active.id}
        onSelect={(id) => { if (!busy) { setActiveId(id); setSidebarOpen(false); } }}
        onNew={() => { if (!busy) { createSession(); setSidebarOpen(false); } }}
        onDelete={(id) => { if (!busy) deleteSession(id); }}
        status={status} authRequired={authRequired} onApiKey={() => setKeyOpen(true)}
        open={sidebarOpen} onClose={() => setSidebarOpen(false)}
      />
      {sidebarOpen && <div className="scrim" onClick={() => setSidebarOpen(false)} />}

      <main className="main">
        <header className="topbar only-mobile">
          <button type="button" className="icon-btn" onClick={() => setSidebarOpen(true)} aria-label="Open menu">
            <Menu size={20} />
          </button>
          <span className="brand-name">APL-AI-Platform</span>
        </header>

        <div className="scroll">
          {empty ? (
            <Hero onPickDepartment={pickDepartment} onAsk={(q, d) => send(q, d)} />
          ) : (
            <div className="thread">
              {active.messages.map((m) => <Message key={m.id} msg={m} />)}
              <div ref={endRef} />
            </div>
          )}
        </div>

        <Composer
          department={department} onDepartmentChange={setDepartment}
          onSend={(q) => send(q)} onStop={stop} busy={busy}
          onUpload={upload} uploading={uploading} inputRef={inputRef}
        />
      </main>

      {toast && <div className={`toast ${toast.kind}`} role="status">{toast.text}</div>}

      {keyOpen && (
        <div className="modal-scrim" onClick={() => setKeyOpen(false)}>
          <form className="modal" onClick={(e) => e.stopPropagation()}
                onSubmit={(e) => { e.preventDefault(); apiKey.set(new FormData(e.target).get("key").trim());
                                   setKeyOpen(false); notify("API key saved", "ok"); }}>
            <h3>Enter API key</h3>
            <p className="muted small">Ask your IT administrator for the APL-AI-Platform access key.
               It is stored only in this browser.</p>
            <input name="key" type="password" defaultValue={apiKey.get()} autoFocus placeholder="X-API-Key" />
            <div className="modal-actions">
              <button type="button" className="btn ghost" onClick={() => setKeyOpen(false)}>Cancel</button>
              <button type="submit" className="btn primary">Save</button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}