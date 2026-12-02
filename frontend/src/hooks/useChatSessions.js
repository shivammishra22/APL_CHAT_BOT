import { useCallback, useEffect, useState } from "react";

const STORAGE = "apl.sessions.v1";
const MAX_SESSIONS = 30;

const uid = () => Math.random().toString(36).slice(2, 10) + Date.now().toString(36);

const load = () => {
  try { return JSON.parse(localStorage.getItem(STORAGE)) || []; } catch { return []; }
};

const newSession = () => ({ id: uid(), title: "New chat", createdAt: Date.now(), messages: [] });

/** Chat sessions kept in the browser (per user, per device). */
export function useChatSessions() {
  const [sessions, setSessions] = useState(() => {
    const s = load();
    return s.length ? s : [newSession()];
  });
  const [activeId, setActiveId] = useState(() => sessions[0].id);

  useEffect(() => {
    const t = setTimeout(() => {
      try {
        // never persist half-streamed messages
        const clean = sessions.slice(0, MAX_SESSIONS).map((s) => ({
          ...s, messages: s.messages.map((m) => (m.status === "streaming" ? { ...m, status: "stopped" } : m)),
        }));
        localStorage.setItem(STORAGE, JSON.stringify(clean));
      } catch { /* storage full or disabled */ }
    }, 400);
    return () => clearTimeout(t);
  }, [sessions]);

  const active = sessions.find((s) => s.id === activeId) || sessions[0];

  const createSession = useCallback(() => {
    const s = newSession();
    setSessions((prev) => {
      const empty = prev.find((p) => p.messages.length === 0);
      if (empty) { setActiveId(empty.id); return prev; }
      setActiveId(s.id);
      return [s, ...prev];
    });
  }, []);

  const deleteSession = useCallback((id) => {
    setSessions((prev) => {
      const rest = prev.filter((p) => p.id !== id);
      const next = rest.length ? rest : [newSession()];
      setActiveId((cur) => (cur === id ? next[0].id : cur));
      return next;
    });
  }, []);

  const updateMessages = useCallback((sessionId, fn) => {
    setSessions((prev) => prev.map((s) => {
      if (s.id !== sessionId) return s;
      const messages = fn(s.messages);
      const firstUser = messages.find((m) => m.role === "user");
      const title = s.title === "New chat" && firstUser ? firstUser.content.slice(0, 48) : s.title;
      return { ...s, messages, title };
    }));
  }, []);

  return { sessions, active, setActiveId, createSession, deleteSession, updateMessages, uid };
}
