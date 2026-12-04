import ChatInterface from "./components/ChatInterface";

const PORTFOLIO_URL = 'https://bganguly.github.io/#edgar_10k_agent';

function handleBack(e: React.MouseEvent<HTMLAnchorElement>) {
  e.preventDefault();
  try {
    if (window.opener && !window.opener.closed) {
      window.opener.location.href = PORTFOLIO_URL;
      window.close();
      return;
    }
  } catch (_) {}
  window.location.href = PORTFOLIO_URL;
}

export default function App() {
  return (
    <div style={{ display: "flex", flexDirection: "column", height: "100vh" }}>
      <header style={{
        position: "sticky",
        top: 0,
        zIndex: 40,
        width: "100%",
        height: "3.5rem",
        display: "flex",
        alignItems: "center",
        padding: "0 1.25rem",
        background: "rgba(15,15,19,0.9)",
        backdropFilter: "blur(16px)",
        WebkitBackdropFilter: "blur(16px)",
        borderBottom: "1px solid rgba(255,255,255,0.08)",
        flexShrink: 0,
      }}>
        <a
          href={PORTFOLIO_URL}
          onClick={handleBack}
          style={{ fontSize: "0.8125rem", color: "#a1a1aa", textDecoration: "none", display: "flex", alignItems: "center", gap: "0.4rem", transition: "color 0.15s" }}
          onMouseEnter={e => (e.currentTarget.style.color = "#fff")}
          onMouseLeave={e => (e.currentTarget.style.color = "#a1a1aa")}
        >
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
            <path d="M19 12H5M5 12l7-7M5 12l7 7" />
          </svg>
          Portfolio
        </a>
        <span style={{ flex: 1, textAlign: "center", fontWeight: 600, fontSize: "0.9375rem", color: "#e2e4ef" }}>
          EDGAR Agent
        </span>
      </header>
      <ChatInterface />
    </div>
  );
}
