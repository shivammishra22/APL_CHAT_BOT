import { useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { AlertTriangle, Check, ChevronDown, Copy, FileText, Table2, Image, BarChart3 } from "lucide-react";
import { findDept } from "../departments";

const TYPE_ICON = { table: Table2, image: Image, summary: BarChart3 };

// turn "[2]" into a link the markdown renderer can show as a citation chip
const linkCitations = (text) => text.replace(/\[(\d{1,2})\](?!\()/g, "[$1](#cite-$1)");

function Sources({ sources, highlight, open, setOpen }) {
  const shown = sources.some((s) => s.cited) ? sources.filter((s) => s.cited) : sources.slice(0, 3);
  const others = sources.filter((s) => !shown.includes(s));
  const list = open ? [...shown, ...others] : shown;
  return (
    <div className="sources">
      <button type="button" className="sources-toggle" onClick={() => setOpen(!open)}>
        <FileText size={14} /> {shown.length} source{shown.length !== 1 && "s"}
        {others.length > 0 && <span className="muted"> · {others.length} more searched</span>}
        <ChevronDown size={14} className={open ? "rot" : ""} />
      </button>
      <div className="source-grid">
        {list.map((s) => {
          const Icon = TYPE_ICON[s.content_type] || FileText;
          const loc = s.page ? `Page ${s.page}` : s.rows ? `Rows ${s.rows}` : s.section || "";
          return (
            <div key={s.ref} id={`src-${s.ref}`}
                 className={`source-card ${highlight === s.ref ? "hl" : ""} ${s.cited ? "" : "dim"}`}>
              <div className="source-head">
                <span className="ref">{s.ref}</span>
                <Icon size={14} />
                <span className="fname" title={s.file_path}>{s.file_name}</span>
              </div>
              <div className="source-meta">
                <span className="tag" style={{ "--chip": findDept(s.department).color }}>
                  {findDept(s.department).label}
                </span>
                {loc && <span>{loc}</span>}
              </div>
              {open && <p className="snippet">{s.snippet}</p>}
            </div>
          );
        })}
      </div>
    </div>
  );
}

export default function Message({ msg }) {
  const [copied, setCopied] = useState(false);
  const [open, setOpen] = useState(false);
  const [highlight, setHighlight] = useState(null);

  if (msg.role === "user") {
    const d = msg.department ? findDept(msg.department) : null;
    return (
      <div className="msg-row user">
        <div className="bubble user">
          {d && <span className="tag" style={{ "--chip": d.color }}>{d.label}</span>}
          {msg.content}
        </div>
      </div>
    );
  }

  const copy = async () => {
    try { await navigator.clipboard.writeText(msg.content); setCopied(true); setTimeout(() => setCopied(false), 1500); }
    catch { /* clipboard blocked */ }
  };

  const cite = (n) => {
    setOpen(true);
    setHighlight(n);
    setTimeout(() => document.getElementById(`src-${n}`)?.scrollIntoView({ behavior: "smooth", block: "nearest" }), 50);
  };

  const dept = msg.meta?.department ? findDept(msg.meta.department) : null;
  const broadened = msg.meta?.route_reason?.includes("fallback");

  return (
    <div className="msg-row bot">
      <div className="avatar">APL</div>
      <div className="bubble bot">
        <div className="bot-meta">
          {msg.status === "streaming" && !msg.content && <span className="thinking"><i /><i /><i /> Searching documents</span>}
          {msg.meta && (dept
            ? <span className="tag" style={{ "--chip": dept.color }}>{dept.label}</span>
            : <span className="tag" style={{ "--chip": "#6b4fd8" }}>
                {broadened ? "Few matches in department · searched all" : "All departments"}
              </span>)}
        </div>

        {msg.status === "error" ? (
          <div className="error"><AlertTriangle size={16} /> {msg.error}</div>
        ) : (
          <div className="markdown">
            <ReactMarkdown
              remarkPlugins={[remarkGfm]}
              components={{
                a: ({ href, children }) => {
                  const m = /^#cite-(\d+)$/.exec(href || "");
                  if (m) return <button type="button" className="cite" onClick={() => cite(+m[1])}>{m[1]}</button>;
                  return <a href={href} target="_blank" rel="noreferrer">{children}</a>;
                },
              }}
            >
              {linkCitations(msg.content || "")}
            </ReactMarkdown>
            {msg.status === "streaming" && msg.content && <span className="caret" />}
            {msg.status === "stopped" && <p className="muted small">— stopped</p>}
          </div>
        )}

        {msg.sources?.length > 0 && (
          <Sources sources={msg.sources} highlight={highlight} open={open} setOpen={setOpen} />
        )}

        {msg.status === "done" && (
          <div className="msg-actions">
            <button type="button" onClick={copy} aria-label="Copy answer">
              {copied ? <Check size={14} /> : <Copy size={14} />} {copied ? "Copied" : "Copy"}
            </button>
            {msg.timings?.generate_s != null && (
              <span className="muted small">
                {(Object.values(msg.timings).reduce((a, b) => a + b, 0)).toFixed(1)}s
              </span>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
