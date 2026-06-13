import { useState, useEffect, useRef } from "react";
import { textQuery, speakText } from "../api";

const VOICEBOT = import.meta.env.VITE_VOICEBOT_URL || "http://localhost:8081";

export default function Ask({ farmerId = "" }) {
  const [messages,  setMessages]  = useState([
    { role: "vaani", text: "வணக்கம்! நான் AgriLens Vaani. உங்கள் விவசாய கேள்விகளுக்கு பதில் சொல்கிறேன். என்ன கேட்கலாம்?" }
  ]);
  const [input,     setInput]     = useState("");
  const [loading,   setLoading]   = useState(false);
  const [recording, setRecording] = useState(false);
  const [sessionId, setSessionId] = useState(() => localStorage.getItem("vaani_session") || "");

  const bottomRef    = useRef(null);
  const mediaRef     = useRef(null);   // MediaRecorder instance
  const chunksRef    = useRef([]);     // recorded audio chunks

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  // ── Text send ─────────────────────────────────────────────────────────────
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
      // Get audio for the response and auto-play
      let audioUrl = null;
      try {
        audioUrl = await speakText(res.response);
        new Audio(audioUrl).play();
      } catch (_) { /* TTS optional — text still shows */ }
      setMessages((m) => [...m, { role: "vaani", text: res.response, audioUrl }]);
    } catch (e) {
      setMessages((m) => [...m, { role: "vaani", text: `மன்னிக்கவும், பிழை: ${e.message}` }]);
    } finally {
      setLoading(false);
    }
  }

  // ── Voice record ──────────────────────────────────────────────────────────
  async function startRecording() {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const mr = new MediaRecorder(stream);
      mediaRef.current  = mr;
      chunksRef.current = [];
      mr.ondataavailable = (e) => { if (e.data.size > 0) chunksRef.current.push(e.data); };
      mr.onstop = () => {
        stream.getTracks().forEach((t) => t.stop());
        sendVoice(new Blob(chunksRef.current, { type: mr.mimeType }));
      };
      mr.start();
      setRecording(true);
    } catch (e) {
      alert("Microphone access denied. Please allow mic permissions.");
    }
  }

  function stopRecording() {
    mediaRef.current?.stop();
    setRecording(false);
  }

  async function sendVoice(audioBlob) {
    setLoading(true);
    setMessages((m) => [...m, { role: "user", text: "🎙 [voice message]" }]);

    try {
      const form = new FormData();
      form.append("audio",      audioBlob, "recording.webm");
      form.append("session_id", sessionId);
      form.append("farmer_id",  farmerId);

      const res = await fetch(`${VOICEBOT}/voice`, { method: "POST", body: form });
      if (!res.ok) throw new Error(`Server error ${res.status}`);

      // Session ID from response header
      const newSession = res.headers.get("X-Session-ID");
      if (newSession) {
        setSessionId(newSession);
        localStorage.setItem("vaani_session", newSession);
      }

      // Play the MP3 audio response
      const audioBytes = await res.arrayBuffer();
      const blob        = new Blob([audioBytes], { type: "audio/mpeg" });
      const url         = URL.createObjectURL(blob);
      const audio       = new Audio(url);
      audio.play();

      // Also show text (fetch text version in parallel for the chat bubble)
      // We don't get text back from /voice — show a placeholder
      setMessages((m) => [...m, { role: "vaani", text: "🔊 [playing audio response]", audioUrl: url }]);

    } catch (e) {
      setMessages((m) => [...m, { role: "vaani", text: `மன்னிக்கவும், பிழை: ${e.message}` }]);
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
          <div className="screen-subtitle">Vaani · Tamil voice &amp; text assistant</div>
        </div>
        <button className="ghost-btn" onClick={clearSession}>Clear</button>
      </div>

      <div className="chat-body">
        {messages.map((m, i) => (
          <div key={i} className={`bubble ${m.role === "user" ? "bubble-user" : "bubble-vaani"}`}>
            {m.role === "vaani" && <div className="bubble-label">Vaani</div>}
            <div className="bubble-text">{m.text}</div>
            {m.audioUrl && (
              <button
                className="replay-btn"
                onClick={() => new Audio(m.audioUrl).play()}
              >▶ Replay</button>
            )}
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
        {/* Mic button */}
        <button
          className={`mic-btn ${recording ? "mic-active" : ""}`}
          onMouseDown={startRecording}
          onMouseUp={stopRecording}
          onTouchStart={startRecording}
          onTouchEnd={stopRecording}
          disabled={loading}
          title="Hold to speak"
        >
          {recording ? "🔴" : "🎙"}
        </button>

        <input
          className="chat-input"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && send()}
          placeholder={recording ? "Recording…" : "Type in Tamil or English…"}
          disabled={loading || recording}
        />
        <button className="send-btn" onClick={send} disabled={loading || recording || !input.trim()}>
          ↑
        </button>
      </div>

      <div className="chat-hint">
        {recording
          ? "🔴 Recording… release to send"
          : "Hold 🎙 to speak · Type and press Enter · Try: \"என் நெல் பயிருக்கு என்ன செய்ய வேண்டும்?\""}
      </div>
    </div>
  );
}
