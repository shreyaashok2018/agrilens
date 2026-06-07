import { useState, useEffect, useRef } from "react";
import { textQuery } from "../api";

export default function Ask({ farmerId = "" }) {
  const [messages,   setMessages]   = useState([
    { role: "vaani", text: "வணக்கம்! நான் AgriLens Vaani. உங்கள் விவசாய கேள்விகளுக்கு பதில் சொல்கிறேன். என்ன கேட்கலாம்?" }
  ]);
  const [input,      setInput]      = useState("");
  const [loading,    setLoading]    = useState(false);
  const [sessionId,  setSessionId]  = useState(() => localStorage.getItem("vaani_session") || "");
  const bottomRef = useRef(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  async function send() {
    const q = input.trim();
    if (!q || loading) return;

    setMessages((m) => [...m, { role: "user", text: q }]);
    setInput("");
    setLoading(true);

    try {
      const res = await textQuery(q, sessionId, farmerId);
      if (res.session_id) {
        setSessionId(res.session_id);
        localStorage.setItem("vaani_session", res.session_id);
      }
      setMessages((m) => [...m, { role: "vaani", text: res.response }]);
    } catch (e) {
      setMessages((m) => [...m, { role: "vaani", text: `மன்னிக்கவும், பிழை ஏற்பட்டது: ${e.message}` }]);
    } finally {
      setLoading(false);
    }
  }

  function clearSession() {
    localStorage.removeItem("vaani_session");
    setSessionId("");
    setMessages([{ role: "vaani", text: "வணக்கம்! புதிய உரையாடல் தொடங்கலாம். என்ன கேட்கலாம்?" }]);
  }

  return (
    <div className="screen screen-chat">
      <div className="screen-header">
        <div>
          <div className="screen-title">Ask AgriLens</div>
          <div className="screen-subtitle">Vaani · Tamil voice assistant</div>
        </div>
        <button className="ghost-btn" onClick={clearSession}>Clear</button>
      </div>

      <div className="chat-body">
        {messages.map((m, i) => (
          <div key={i} className={`bubble ${m.role === "user" ? "bubble-user" : "bubble-vaani"}`}>
            {m.role === "vaani" && <div className="bubble-label">Vaani</div>}
            <div className="bubble-text">{m.text}</div>
          </div>
        ))}
        {loading && (
          <div className="bubble bubble-vaani">
            <div className="bubble-label">Vaani</div>
            <div className="typing-dots"><span /><span /><span /></div>
          </div>
        )}
        <div ref={bottomRef} />
      </div>

      <div className="chat-input-row">
        <input
          className="chat-input"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && send()}
          placeholder="Type in Tamil or English…"
          disabled={loading}
        />
        <button className="send-btn" onClick={send} disabled={loading || !input.trim()}>
          ↑
        </button>
      </div>

      <div className="chat-hint">
        Try: "என் நெல் பயிருக்கு என்ன செய்ய வேண்டும்?" · "What to do for groundnut?"
      </div>
    </div>
  );
}
