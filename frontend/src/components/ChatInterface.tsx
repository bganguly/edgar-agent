import { useState, useRef, useEffect, FormEvent } from "react";

interface ToolCall {
  tool: string;
  input: Record<string, string>;
}

interface Message {
  role: "user" | "assistant";
  content: string;
  toolCalls?: ToolCall[];
}

const TOOL_LABELS: Record<string, string> = {
  search_edgar: "Searching EDGAR",
  fetch_filing: "Fetching filing",
};

export default function ChatInterface() {
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [activeTools, setActiveTools] = useState<ToolCall[]>([]);
  const [elapsed, setElapsed] = useState(0);
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const [agentMessages, setAgentMessages] = useState<any[]>([]);
  const [inputHistory, setInputHistory] = useState<string[]>([]);
  const [historyIndex, setHistoryIndex] = useState(-1);
  const [draftInput, setDraftInput] = useState("");
  const bottomRef = useRef<HTMLDivElement>(null);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, activeTools]);

  useEffect(() => {
    if (loading) {
      setElapsed(0);
      timerRef.current = setInterval(() => setElapsed((e) => e + 1), 1000);
    } else {
      if (timerRef.current) clearInterval(timerRef.current);
      timerRef.current = null;
    }
    return () => { if (timerRef.current) clearInterval(timerRef.current); };
  }, [loading]);

  async function sendMessage(e: FormEvent) {
    e.preventDefault();
    const text = input.trim();
    if (!text || loading) return;

    setInput("");
    setInputHistory((prev) => [text, ...prev]);
    setHistoryIndex(-1);
    setDraftInput("");
    setLoading(true);
    setActiveTools([]);

    setMessages((prev) => [...prev, { role: "user", content: text }]);
    setMessages((prev) => [...prev, { role: "assistant", content: "", toolCalls: [] }]);

    try {
      const resp = await fetch("/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          session_id: sessionId,
          message: text,
          ...(agentMessages.length > 0 ? { messages: agentMessages } : {}),
        }),
      });

      const reader = resp.body!.getReader();
      const decoder = new TextDecoder();
      const collectedTools: ToolCall[] = [];

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;

        const raw = decoder.decode(value);
        const lines = raw.split("\n").filter((l) => l.startsWith("data:"));

        for (const line of lines) {
          const jsonStr = line.replace(/^data:\s*/, "").trim();
          if (!jsonStr) continue;
          try {
            const event = JSON.parse(jsonStr);

            if (event.type === "token") {
              setMessages((prev) => {
                const next = [...prev];
                const last = next[next.length - 1];
                if (last.role === "assistant") {
                  next[next.length - 1] = { ...last, content: last.content + event.text };
                }
                return next;
              });
            } else if (event.type === "tool_call") {
              const tc: ToolCall = { tool: event.tool, input: event.input };
              collectedTools.push(tc);
              setActiveTools((prev) => [...prev, tc]);
            } else if (event.type === "messages") {
              setAgentMessages(event.messages || []);
            } else if (event.type === "starting_fresh") {
              setAgentMessages([]);
              setMessages((prev) => [
                ...prev,
                {
                  role: "assistant" as const,
                  content: "Starting fresh — the previous session was lost (server restarted). I'll begin a new conversation from here.",
                  toolCalls: [],
                },
              ]);
            } else if (event.type === "session_id") {
              setSessionId(event.session_id);
            } else if (event.type === "error") {
                              setMessages((prev) => {
                                const next = [...prev];
                                next[next.length - 1] = {
                                  role: "assistant",
                                  content: `Error: ${event.message}`,
                                };
                                return next;
                              });
                            } else if (event.type === "done") {
              setMessages((prev) => {
                const next = [...prev];
                const last = next[next.length - 1];
                if (last.role === "assistant") {
                  next[next.length - 1] = { ...last, toolCalls: collectedTools };
                }
                return next;
              });
              setActiveTools([]);
            }
          } catch {
            // skip malformed
          }
        }
      }
    } catch (err) {
      setMessages((prev) => {
        const next = [...prev];
        next[next.length - 1] = {
          role: "assistant",
          content: `Error: ${err instanceof Error ? err.message : "Unknown error"}`,
        };
        return next;
      });
    } finally {
      setLoading(false);
      setActiveTools([]);
    }
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", flex: 1, overflow: "hidden" }}>
      <div style={{ flex: 1, overflowY: "auto", padding: "20px", display: "flex", flexDirection: "column", gap: "16px" }}>
        {messages.length === 0 && (
          <div style={{ textAlign: "center", color: "#718096", marginTop: "60px" }}>
            <div style={{ fontSize: "40px", marginBottom: "12px" }}>📊</div>
            <div style={{ fontSize: "16px" }}>Ask about any public company</div>
            <div style={{ fontSize: "13px", marginTop: "6px", color: "#4a5568" }}>
              e.g. "What were Apple's revenue and net income in 2023?"
            </div>
          </div>
        )}

        {messages.map((msg, i) => (
          <div key={i} style={{ display: "flex", justifyContent: msg.role === "user" ? "flex-end" : "flex-start" }}>
            <div style={{
              maxWidth: "75%",
              padding: "12px 16px",
              borderRadius: msg.role === "user" ? "18px 18px 4px 18px" : "18px 18px 18px 4px",
              background: msg.role === "user" ? "#3182ce" : "#2d3748",
              color: "#e2e8f0",
              fontSize: "14px",
              lineHeight: "1.6",
              whiteSpace: "pre-wrap",
            }}>
              {msg.toolCalls && msg.toolCalls.length > 0 && (
                <div style={{ marginBottom: "8px", display: "flex", flexDirection: "column", gap: "4px" }}>
                  {msg.toolCalls.map((tc, j) => (
                    <span key={j} style={{
                      fontSize: "11px",
                      color: "#90cdf4",
                      background: "#1a365d",
                      padding: "2px 8px",
                      borderRadius: "12px",
                      display: "inline-block",
                      width: "fit-content",
                    }}>
                      ✓ {TOOL_LABELS[tc.tool] ?? tc.tool}
                      {tc.tool === "search_edgar" && tc.input.company_name && ` "${tc.input.company_name}"`}
                    </span>
                  ))}
                </div>
              )}
              {msg.content || (msg.role === "assistant" && loading && i === messages.length - 1 ? (
                <span style={{ color: "#718096", fontSize: "13px", display: "inline-flex", alignItems: "center", gap: "8px" }}>
                  <span className="spin-indicator" />
                  {activeTools.length > 0
                    ? `${TOOL_LABELS[activeTools[activeTools.length - 1].tool] ?? activeTools[activeTools.length - 1].tool}…`
                    : "Thinking…"}
                  <span style={{ color: "#4a5568", fontFamily: "monospace", fontSize: "12px" }}>{elapsed}s</span>
                </span>
              ) : null)}
            </div>
          </div>
        ))}

        {activeTools.length > 0 && (
          <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", paddingLeft: "8px" }}>
            {activeTools.map((tc, i) => (
              <span key={i} style={{
                fontSize: "12px",
                color: "#90cdf4",
                background: "#1a365d",
                padding: "4px 10px",
                borderRadius: "12px",
                display: "inline-flex",
                alignItems: "center",
                gap: "6px",
              }}>
                <span className="spin-indicator" style={{ width: "10px", height: "10px", borderWidth: "1.5px" }} />
                {TOOL_LABELS[tc.tool] ?? tc.tool}
                {tc.tool === "search_edgar" && tc.input.company_name && ` "${tc.input.company_name}"`}
              </span>
            ))}
          </div>
        )}

        <div ref={bottomRef} />
      </div>

      <form onSubmit={sendMessage} style={{
        padding: "16px 20px",
        borderTop: "1px solid #2d3748",
        background: "#1a202c",
        display: "flex",
        gap: "10px",
      }}>
        <input
          value={input}
          onChange={(e) => { setInput(e.target.value); setHistoryIndex(-1); }}
          onKeyDown={(e) => {
            if (e.key === "ArrowUp") {
              e.preventDefault();
              if (inputHistory.length === 0) return;
              const next = historyIndex === -1 ? 0 : Math.min(historyIndex + 1, inputHistory.length - 1);
              if (historyIndex === -1) setDraftInput(input);
              setHistoryIndex(next);
              setInput(inputHistory[next]);
            } else if (e.key === "ArrowDown") {
              e.preventDefault();
              if (historyIndex === -1) return;
              const next = historyIndex - 1;
              if (next === -1) {
                setHistoryIndex(-1);
                setInput(draftInput);
              } else {
                setHistoryIndex(next);
                setInput(inputHistory[next]);
              }
            }
          }}
          placeholder="Ask about a company's 10-K filing..."
          disabled={loading}
          style={{
            flex: 1,
            padding: "10px 16px",
            borderRadius: "24px",
            border: "1px solid #4a5568",
            background: "#2d3748",
            color: "#e2e8f0",
            fontSize: "14px",
            outline: "none",
          }}
        />
        <button
          type="submit"
          disabled={loading || !input.trim()}
          style={{
            padding: "10px 20px",
            borderRadius: "24px",
            border: "none",
            background: loading ? "#4a5568" : "#3182ce",
            color: "white",
            cursor: loading ? "not-allowed" : "pointer",
            fontSize: "14px",
            fontWeight: 600,
          }}
        >
          {loading ? `${elapsed}s…` : "Send"}
        </button>
      </form>

      <style>{`
        .spin-indicator {
          display: inline-block;
          width: 12px;
          height: 12px;
          border: 2px solid rgba(144,205,244,0.3);
          border-top-color: #90cdf4;
          border-radius: 50%;
          animation: spin 0.7s linear infinite;
          flex-shrink: 0;
        }
        @keyframes spin {
          to { transform: rotate(360deg); }
        }
      `}</style>
    </div>
  );
}
