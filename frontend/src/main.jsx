import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App.jsx";
import "./index.css";

// In the native Tauri v2 macOS app, WKWebView blocks target="_blank" links by default.
// Route external http(s) links (RYM, Bandcamp, Spotify, Tickets, etc.) to macOS's default browser.
if (typeof window !== "undefined" && window.__TAURI_INTERNALS__?.invoke) {
  const isExternalHttp = url =>
    typeof url === "string" &&
    /^https?:\/\//i.test(url) &&
    !/^https?:\/\/(127\.0\.0\.1|localhost)(:\d+)?(\/|$)/i.test(url);

  document.addEventListener("click", e => {
    const anchor = e.target?.closest?.("a[href]");
    if (!anchor) return;
    const href = anchor.getAttribute("href") || "";
    if (isExternalHttp(href)) {
      e.preventDefault();
      window.__TAURI_INTERNALS__.invoke("open_external_url", { url: href }).catch(() => {});
    }
  });

  const nativeOpen = window.open.bind(window);
  window.open = (url, target, features) => {
    if (isExternalHttp(String(url || ""))) {
      window.__TAURI_INTERNALS__.invoke("open_external_url", { url: String(url) }).catch(() => {});
      return null;
    }
    return nativeOpen(url, target, features);
  };
}

ReactDOM.createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
);
