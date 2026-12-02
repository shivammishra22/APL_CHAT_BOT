import { useEffect, useRef, useState } from "react";
import { Check, FileUp, Loader2, Plus, SendHorizontal, Square, X } from "lucide-react";
import { AUTO, DEPARTMENTS, findDept } from "../departments";

/**
 * Message box with a "+" menu:
 *  - choose the department the question is restricted to (or Auto)
 *  - upload a document into the selected department
 */
export default function Composer({ department, onDepartmentChange, onSend, onStop, busy,
                                   onUpload, uploading, inputRef }) {
  const [text, setText] = useState("");
  const [open, setOpen] = useState(false);
  const menuRef = useRef(null);
  const fileRef = useRef(null);
  const dept = findDept(department);
  const DeptIcon = dept.icon;

  // close the menu on outside click / Esc
  useEffect(() => {
    if (!open) return;
    const onDoc = (e) => { if (menuRef.current && !menuRef.current.contains(e.target)) setOpen(false); };
    const onKey = (e) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", onDoc);
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("mousedown", onDoc); document.removeEventListener("keydown", onKey); };
  }, [open]);

  // auto-grow textarea
  useEffect(() => {
    const el = inputRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = Math.min(el.scrollHeight, 200) + "px";
  }, [text, inputRef]);

  const submit = (e) => {
    e?.preventDefault();
    const q = text.trim();
    if (!q || busy) return;
    onSend(q);
    setText("");
  };

  const pick = (id) => { onDepartmentChange(id); setOpen(false); inputRef.current?.focus(); };

  return (
    <form className="composer" onSubmit={submit}>
      <div className="composer-box">
        <div className="plus-wrap" ref={menuRef}>
          <button type="button" className={`plus-btn ${open ? "open" : ""}`} onClick={() => setOpen((o) => !o)}
                  aria-label="Choose department or add a document" aria-expanded={open}>
            <Plus size={20} />
          </button>

          {open && (
            <div className="plus-menu" role="menu">
              <div className="menu-title">Ask within a department</div>
              {[AUTO, ...DEPARTMENTS].map((d) => {
                const Icon = d.icon;
                const active = d.id === department;
                return (
                  <button type="button" key={d.label} role="menuitemradio" aria-checked={active}
                          className={`menu-item ${active ? "active" : ""}`} onClick={() => pick(d.id)}>
                    <span className="menu-icon" style={{ background: d.color }}><Icon size={16} /></span>
                    <span className="menu-text">
                      <strong>{d.label}</strong>
                      <small>{d.description}</small>
                    </span>
                    {active && <Check size={16} className="menu-check" />}
                  </button>
                );
              })}

              <div className="menu-divider" />
              <button type="button" className="menu-item" disabled={!department || uploading}
                      onClick={() => fileRef.current?.click()}>
                <span className="menu-icon" style={{ background: "#475467" }}>
                  {uploading ? <Loader2 size={16} className="spin" /> : <FileUp size={16} />}
                </span>
                <span className="menu-text">
                  <strong>Add document{department ? ` to ${dept.label}` : ""}</strong>
                  <small>{department ? "PDF, DOCX, CSV or image" : "Select a department first"}</small>
                </span>
              </button>
              <input ref={fileRef} type="file" hidden
                     accept=".pdf,.docx,.csv,.png,.jpg,.jpeg,.tif,.tiff,.bmp"
                     onChange={(e) => { const f = e.target.files?.[0]; e.target.value = "";
                                        if (f) { setOpen(false); onUpload(f); } }} />
            </div>
          )}
        </div>

        {department && (
          <span className="dept-chip" style={{ "--chip": dept.color }}>
            <DeptIcon size={14} /> {dept.label}
            <button type="button" aria-label="Clear department" onClick={() => onDepartmentChange(null)}>
              <X size={12} />
            </button>
          </span>
        )}

        <textarea
          ref={inputRef}
          rows={1}
          value={text}
          placeholder={department ? `Ask about ${dept.label}…` : "Ask anything about Apollo Pipes — IT, HR, plants or products…"}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) submit(e); }}
          maxLength={2000}
        />

        {busy ? (
          <button type="button" className="send-btn stop" onClick={onStop} aria-label="Stop generating">
            <Square size={16} fill="currentColor" />
          </button>
        ) : (
          <button type="submit" className="send-btn" disabled={!text.trim()} aria-label="Send">
            <SendHorizontal size={18} />
          </button>
        )}
      </div>
      <p className="composer-hint">
        APL-AI answers only from Apollo Pipes documents and shows its sources. Verify critical figures.
      </p>
    </form>
  );
}
