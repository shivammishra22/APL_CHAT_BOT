import { KeyRound, MessageSquare, PanelLeftClose, Plus, Trash2 } from "lucide-react";

export default function Sidebar({ sessions, activeId, onSelect, onNew, onDelete, status,
                                  authRequired, onApiKey, open, onClose }) {
  const statusLabel = status === null ? "Checking…" : status.ok ? "All systems ready" : "Service not ready";
  const statusClass = status === null ? "pending" : status.ok ? "ok" : "bad";

  return (
    <aside className={`sidebar ${open ? "open" : ""}`}>
      <div className="brand">
        <div className="brand-badge">APL</div>
        <div>
          <div className="brand-name">APL-AI-Platform</div>
          <div className="brand-sub">Apollo Pipes Ltd</div>
        </div>
        <button type="button" className="icon-btn only-mobile" onClick={onClose} aria-label="Close menu">
          <PanelLeftClose size={18} />
        </button>
      </div>

      <button type="button" className="new-chat" onClick={onNew}><Plus size={16} /> New chat</button>

      <div className="history-label">Recent chats</div>
      <nav className="history">
        {sessions.map((s) => (
          <div key={s.id} className={`history-item ${s.id === activeId ? "active" : ""}`}>
            <button type="button" className="history-open" onClick={() => onSelect(s.id)} title={s.title}>
              <MessageSquare size={14} /> <span>{s.title}</span>
            </button>
            <button type="button" className="icon-btn del" onClick={() => onDelete(s.id)} aria-label="Delete chat">
              <Trash2 size={14} />
            </button>
          </div>
        ))}
      </nav>

      <div className="sidebar-foot">
        <div className={`status ${statusClass}`} title={status?.checks ? JSON.stringify(status.checks) : ""}>
          <i /> {statusLabel}
        </div>
        {authRequired && (
          <button type="button" className="key-btn" onClick={onApiKey}><KeyRound size={14} /> API key</button>
        )}
      </div>
    </aside>
  );
}
