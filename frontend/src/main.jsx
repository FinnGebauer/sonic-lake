import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App.jsx";
import "./index.css";

// In the native Tauri v2 macOS app, WKWebView blocks target="_blank" links by default.
// Route external http(s) links (RYM, Bandcamp, Spotify, Tickets, etc.) to macOS's default browser,
// with a localhost FastAPI fallback so links never fail silently if Tauri IPC rejects.
if (typeof window !== "undefined") {
  const isTauri = Boolean(window.__TAURI_INTERNALS__?.invoke);
  const isExternalHttp = url =>
    typeof url === "string" &&
    /^https?:\/\//i.test(url) &&
    !/^https?:\/\/(127\.0\.0\.1|localhost)(:\d+)?(\/|$)/i.test(url);

  const openExternally = url => {
    const openViaBackend = () =>
      fetch("/api/system/open-url", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url }),
      }).catch(() => {});

    if (window.__TAURI_INTERNALS__?.invoke) {
      window.__TAURI_INTERNALS__
        .invoke("open_external_url", { url })
        .catch(() => openViaBackend());
    } else {
      openViaBackend();
    }
  };

  if (isTauri) {
    document.addEventListener(
      "click",
      e => {
        const el = e.target?.nodeType === 3 ? e.target.parentElement : e.target;
        const anchor = el?.closest?.("a[href]");
        if (!anchor) return;
        const href = anchor.getAttribute("href") || "";
        if (isExternalHttp(href)) {
          e.preventDefault();
          e.stopPropagation();
          openExternally(href);
        }
      },
      true
    );

    const nativeOpen = window.open.bind(window);
    window.open = (url, target, features) => {
      if (isExternalHttp(String(url || ""))) {
        openExternally(String(url));
        return null;
      }
      return nativeOpen(url, target, features);
    };
  }
}

ReactDOM.createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
);
