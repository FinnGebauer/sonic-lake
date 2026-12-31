use std::env;
use std::fs;
use std::io::{Read, Write};
use std::net::{SocketAddr, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::Duration;

use tauri::menu::{MenuBuilder, MenuItemBuilder, PredefinedMenuItem, SubmenuBuilder};
use tauri::{DragDropEvent, Manager, RunEvent, Url, WebviewWindow, WindowEvent};

const BACKEND_HOST: &str = "127.0.0.1";
const BACKEND_PORT: u16 = 8000;
const MENU_RELOAD: &str = "view_reload";
const MENU_BACK: &str = "view_back";
const MENU_FORWARD: &str = "view_forward";
const MENU_OPEN_VAULT: &str = "vault_open_library";
const MENU_OPEN_INBOX: &str = "vault_open_inbox";
const MENU_OPEN_LOGS: &str = "vault_open_logs";
const MENU_OPEN_DOCS: &str = "vault_open_docs";

#[derive(Clone, Default)]
struct BackendSupervisor {
    child: Arc<Mutex<Option<Child>>>,
}

impl BackendSupervisor {
    fn shutdown(&self) {
        if let Ok(mut guard) = self.child.lock() {
            if let Some(mut child) = guard.take() {
                let pid = child.id();
                // Send SIGTERM first so FastAPI's lifespan handler shuts down gracefully
                let _ = Command::new("kill")
                    .args(["-TERM", &pid.to_string()])
                    .status();
                for _ in 0..15 {
                    if let Ok(Some(_)) = child.try_wait() {
                        return;
                    }
                    thread::sleep(Duration::from_millis(100));
                }
                let _ = child.kill();
                let _ = child.wait();
            }
        }
    }
}

/// Resolve the Sonic Lake repository root (env override -> compile-time repo path).
fn resolve_repo_root() -> PathBuf {
    if let Ok(override_dir) = env::var("SONIC_LAKE_REPO_DIR") {
        let p = PathBuf::from(override_dir);
        if p.exists() {
            return p;
        }
    }
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .map(Path::to_path_buf)
        .unwrap_or_else(|| PathBuf::from("."))
}

fn resolve_vault_dir() -> PathBuf {
    if let Ok(override_dir) = env::var("SONIC_LAKE_VAULT_DIR") {
        if !override_dir.trim().is_empty() {
            return PathBuf::from(override_dir);
        }
    }
    let home = env::var("HOME").unwrap_or_else(|_| "/tmp".to_string());
    PathBuf::from(home).join("Music").join("Vault")
}

/// Lightweight HTTP GET /api/health probe using std::net (zero extra HTTP crates).
fn check_backend_health(port: u16) -> bool {
    let addr: SocketAddr = format!("{BACKEND_HOST}:{port}").parse().unwrap();
    let Ok(mut stream) = TcpStream::connect_timeout(&addr, Duration::from_millis(350)) else {
        return false;
    };
    let _ = stream.set_read_timeout(Some(Duration::from_millis(500)));
    let _ = stream.set_write_timeout(Some(Duration::from_millis(500)));
    let req = format!(
        "GET /api/health HTTP/1.1\r\nHost: {BACKEND_HOST}:{port}\r\nConnection: close\r\n\r\n"
    );
    if stream.write_all(req.as_bytes()).is_err() {
        return false;
    }
    let mut buf = [0u8; 256];
    match stream.read(&mut buf) {
        Ok(n) if n > 0 => {
            let head = String::from_utf8_lossy(&buf[..n]);
            head.starts_with("HTTP/1.1 200") || head.starts_with("HTTP/1.0 200")
        }
        _ => false,
    }
}

fn spawn_local_backend(repo_root: &Path, port: u16) -> Result<Child, String> {
    let uvicorn = repo_root.join(".venv").join("bin").join("uvicorn");
    if !uvicorn.exists() {
        return Err(format!(
            "Could not find uvicorn at {}. Run `uv sync --extra web` in {}.",
            uvicorn.display(),
            repo_root.display()
        ));
    }

    let backend_dir = repo_root.join("backend");
    Command::new(&uvicorn)
        .args([
            "app.main:app",
            "--app-dir",
            &backend_dir.to_string_lossy(),
            "--host",
            BACKEND_HOST,
            "--port",
            &port.to_string(),
        ])
        .current_dir(repo_root)
        .env("PATH", "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin")
        .env("HF_HUB_OFFLINE", "1")
        .env("PYTHONUNBUFFERED", "1")
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
        .map_err(|e| format!("Failed spawning uvicorn: {e}"))
}

fn update_boot_status(window: &WebviewWindow, status: &str, detail: &str) {
    let s_json = serde_json::to_string(status).unwrap_or_else(|_| "\"\"".to_string());
    let d_json = serde_json::to_string(detail).unwrap_or_else(|_| "\"\"".to_string());
    let js = format!(
        "(() => {{ const s = document.getElementById('status'); const d = document.getElementById('detail'); if (s) s.textContent = {s_json}; if (d) d.textContent = {d_json}; }})();"
    );
    let _ = window.eval(&js);
}

fn show_toast(window: &WebviewWindow, message: &str, is_error: bool) {
    let msg_json = serde_json::to_string(message).unwrap_or_else(|_| "\"\"".to_string());
    let accent = if is_error { "#ef4444" } else { "#10b981" };
    let js = format!(
        r#"(() => {{
            let el = document.getElementById('__sl_native_toast');
            if (!el) {{
                el = document.createElement('div');
                el.id = '__sl_native_toast';
                el.style.cssText = 'position:fixed;bottom:24px;right:24px;z-index:99999;padding:12px 16px;border-radius:12px;background:#121626;color:#f1f5f9;font:500 13px/1.4 -apple-system,BlinkMacSystemFont,sans-serif;box-shadow:0 12px 32px rgba(0,0,0,0.5);border:1px solid {accent};transition:opacity 0.25s ease;max-width:380px;';
                document.body.appendChild(el);
            }}
            el.style.borderColor = '{accent}';
            el.textContent = {msg_json};
            el.style.opacity = '1';
            clearTimeout(window.__sl_toast_timer);
            window.__sl_toast_timer = setTimeout(() => {{ el.style.opacity = '0'; }}, 4200);
        }})();"#
    );
    let _ = window.eval(&js);
}

fn is_supported_vault_drop(path: &Path) -> bool {
    if path.is_dir() {
        return true;
    }
    let Some(ext) = path.extension().and_then(|e| e.to_str()) else {
        return false;
    };
    matches!(
        ext.to_ascii_lowercase().as_str(),
        "zip" | "flac" | "mp3" | "m4a" | "aac" | "wav" | "aiff" | "aif" | "ogg" | "opus"
    )
}

fn copy_dir_recursive(src: &Path, dst: &Path) -> std::io::Result<()> {
    fs::create_dir_all(dst)?;
    for entry in fs::read_dir(src)? {
        let entry = entry?;
        let target = dst.join(entry.file_name());
        if entry.file_type()?.is_dir() {
            copy_dir_recursive(&entry.path(), &target)?;
        } else {
            fs::copy(entry.path(), target)?;
        }
    }
    Ok(())
}

fn unique_dest_path(inbox: &Path, name: &Path) -> PathBuf {
    let candidate = inbox.join(name);
    if !candidate.exists() {
        return candidate;
    }
    let stem = name
        .file_stem()
        .and_then(|s| s.to_str())
        .unwrap_or("import");
    let ext = name.extension().and_then(|e| e.to_str());
    for i in 1..1000 {
        let next = match ext {
            Some(e) => format!("{stem}-{i}.{e}"),
            None => format!("{stem}-{i}"),
        };
        let p = inbox.join(next);
        if !p.exists() {
            return p;
        }
    }
    candidate
}

fn set_drop_overlay(window: &WebviewWindow, visible: bool) {
    let js = if visible {
        r#"(() => {
            let el = document.getElementById('__sl_drop_overlay');
            if (!el) {
                el = document.createElement('div');
                el.id = '__sl_drop_overlay';
                el.style.cssText = 'position:fixed;inset:12px;z-index:99998;border-radius:16px;border:2px dashed #D9A441;background:rgba(20,18,16,0.82);backdrop-filter:blur(6px);display:flex;flex-direction:column;align-items:center;justify-content:center;gap:8px;pointer-events:none;color:#F3EFE6;font-family:-apple-system,BlinkMacSystemFont,sans-serif;';
                el.innerHTML = '<div style="font-size:20px;font-weight:600;color:#D9A441;">Drop to Import into Owned Vault</div><div style="font-size:13px;color:#CFC7BC;">Bandcamp ZIPs, lossless FLACs, or CD rip folders</div>';
                document.body.appendChild(el);
            }
            el.style.display = 'flex';
        })();"#
    } else {
        r#"(() => {
            const el = document.getElementById('__sl_drop_overlay');
            if (el) el.style.display = 'none';
        })();"#
    };
    let _ = window.eval(js);
}

fn handle_vault_drop(window: &WebviewWindow, paths: Vec<PathBuf>) {
    let supported: Vec<PathBuf> = paths
        .into_iter()
        .filter(|p| is_supported_vault_drop(p))
        .collect();
    if supported.is_empty() {
        show_toast(
            window,
            "Drop a Bandcamp .zip, lossless audio file, or album folder to import into your Vault.",
            true,
        );
        return;
    }

    let inbox = resolve_vault_dir().join("_inbox");
    if let Err(e) = fs::create_dir_all(&inbox) {
        show_toast(window, &format!("Could not access Vault inbox: {e}"), true);
        return;
    }

    let mut copied = Vec::new();
    for src in supported {
        let Some(file_name) = src.file_name() else {
            continue;
        };
        let dest = unique_dest_path(&inbox, Path::new(file_name));
        let res = if src.is_dir() {
            copy_dir_recursive(&src, &dest)
        } else {
            fs::copy(&src, &dest).map(|_| ())
        };
        match res {
            Ok(()) => copied.push(file_name.to_string_lossy().to_string()),
            Err(e) => {
                show_toast(
                    window,
                    &format!("Failed importing {}: {e}", file_name.to_string_lossy()),
                    true,
                );
                return;
            }
        }
    }

    if !copied.is_empty() {
        let summary = if copied.len() == 1 {
            format!("Queued \"{}\" in Vault Inbox — importing automatically…", copied[0])
        } else {
            format!("Queued {} items in Vault Inbox — importing automatically…", copied.len())
        };
        show_toast(window, &summary, false);
    }
}

fn open_in_macos(target: &str) {
    let _ = Command::new("open").arg(target).spawn();
}

#[tauri::command]
fn open_external_url(url: String) -> Result<(), String> {
    let trimmed = url.trim();
    if !(trimmed.starts_with("https://") || trimmed.starts_with("http://")) {
        return Err("Only http(s) URLs may be opened externally".to_string());
    }
    open_in_macos(trimmed);
    Ok(())
}

fn build_macos_menu(app: &tauri::App) -> tauri::Result<tauri::menu::Menu<tauri::Wry>> {
    let app_submenu = SubmenuBuilder::new(app, "Sonic Lake")
        .about(None)
        .separator()
        .hide()
        .hide_others()
        .show_all()
        .separator()
        .quit()
        .build()?;

    let edit_submenu = SubmenuBuilder::new(app, "Edit")
        .undo()
        .redo()
        .separator()
        .cut()
        .copy()
        .paste()
        .select_all()
        .build()?;

    let reload_item = MenuItemBuilder::with_id(MENU_RELOAD, "Reload")
        .accelerator("CmdOrCtrl+R")
        .build(app)?;
    let back_item = MenuItemBuilder::with_id(MENU_BACK, "Back")
        .accelerator("CmdOrCtrl+[")
        .build(app)?;
    let forward_item = MenuItemBuilder::with_id(MENU_FORWARD, "Forward")
        .accelerator("CmdOrCtrl+]")
        .build(app)?;

    let view_submenu = SubmenuBuilder::new(app, "View")
        .item(&reload_item)
        .separator()
        .item(&back_item)
        .item(&forward_item)
        .separator()
        .fullscreen()
        .build()?;

    let open_vault = MenuItemBuilder::with_id(MENU_OPEN_VAULT, "Open Vault Library in Finder")
        .accelerator("CmdOrCtrl+Shift+V")
        .build(app)?;
    let open_inbox = MenuItemBuilder::with_id(MENU_OPEN_INBOX, "Open Vault Inbox in Finder")
        .build(app)?;
    let open_logs = MenuItemBuilder::with_id(MENU_OPEN_LOGS, "Open Logs Folder")
        .build(app)?;
    let open_docs = MenuItemBuilder::with_id(MENU_OPEN_DOCS, "Open API Docs (/docs)")
        .build(app)?;

    let vault_submenu = SubmenuBuilder::new(app, "Vault")
        .item(&open_vault)
        .item(&open_inbox)
        .separator()
        .item(&open_logs)
        .item(&open_docs)
        .build()?;

    let window_submenu = SubmenuBuilder::new(app, "Window")
        .minimize()
        .item(&PredefinedMenuItem::maximize(app, None)?)
        .separator()
        .close_window()
        .build()?;

    MenuBuilder::new(app)
        .items(&[
            &app_submenu,
            &edit_submenu,
            &view_submenu,
            &vault_submenu,
            &window_submenu,
        ])
        .build()
}

pub fn run() {
    let supervisor = BackendSupervisor::default();
    let supervisor_for_setup = supervisor.clone();
    let supervisor_for_exit = supervisor.clone();

    let app = tauri::Builder::default()
        .invoke_handler(tauri::generate_handler![open_external_url])
        .setup(move |app| {
            let menu = build_macos_menu(app)?;
            app.set_menu(menu)?;

            let repo_root = resolve_repo_root();
            let repo_for_menu = repo_root.clone();
            app.on_menu_event(move |app_handle, event| {
                let id = event.id().as_ref();
                match id {
                    MENU_RELOAD => {
                        if let Some(win) = app_handle.get_webview_window("main") {
                            let _ = win.eval("window.location.reload()");
                        }
                    }
                    MENU_BACK => {
                        if let Some(win) = app_handle.get_webview_window("main") {
                            let _ = win.eval("window.history.back()");
                        }
                    }
                    MENU_FORWARD => {
                        if let Some(win) = app_handle.get_webview_window("main") {
                            let _ = win.eval("window.history.forward()");
                        }
                    }
                    MENU_OPEN_VAULT => {
                        let p = resolve_vault_dir().join("Library");
                        open_in_macos(&p.to_string_lossy());
                    }
                    MENU_OPEN_INBOX => {
                        let p = resolve_vault_dir().join("_inbox");
                        let _ = fs::create_dir_all(&p);
                        open_in_macos(&p.to_string_lossy());
                    }
                    MENU_OPEN_LOGS => {
                        let p = repo_for_menu.join("data").join("logs");
                        let _ = fs::create_dir_all(&p);
                        open_in_macos(&p.to_string_lossy());
                    }
                    MENU_OPEN_DOCS => {
                        open_in_macos(&format!("http://{BACKEND_HOST}:{BACKEND_PORT}/docs"));
                    }
                    _ => {}
                }
            });

            if let Some(window) = app.get_webview_window("main") {
                let win_for_drop = window.clone();
                window.on_window_event(move |event| {
                    if let WindowEvent::DragDrop(drop_ev) = event {
                        match drop_ev {
                            DragDropEvent::Enter { .. } => set_drop_overlay(&win_for_drop, true),
                            DragDropEvent::Leave => set_drop_overlay(&win_for_drop, false),
                            DragDropEvent::Drop { paths, .. } => {
                                set_drop_overlay(&win_for_drop, false);
                                handle_vault_drop(&win_for_drop, paths.clone());
                            }
                            _ => {}
                        }
                    }
                });

                let win_for_boot = window.clone();
                let sup = supervisor_for_setup.clone();
                thread::spawn(move || {
                    let target_url = format!("http://{BACKEND_HOST}:{BACKEND_PORT}");

                    if !check_backend_health(BACKEND_PORT) {
                        update_boot_status(
                            &win_for_boot,
                            "Starting Sonic Lake FastAPI & DuckDB engine…",
                            "",
                        );
                        match spawn_local_backend(&repo_root, BACKEND_PORT) {
                            Ok(child) => {
                                if let Ok(mut guard) = sup.child.lock() {
                                    *guard = Some(child);
                                }
                            }
                            Err(err) => {
                                update_boot_status(
                                    &win_for_boot,
                                    "Could not start Sonic Lake backend",
                                    &err,
                                );
                                return;
                            }
                        }

                        let mut ready = false;
                        for attempt in 0..150 {
                            if check_backend_health(BACKEND_PORT) {
                                ready = true;
                                break;
                            }
                            if attempt == 20 {
                                update_boot_status(
                                    &win_for_boot,
                                    "Loading 512-D CLAP embeddings & Vault index…",
                                    "",
                                );
                            }
                            thread::sleep(Duration::from_millis(200));
                        }

                        if !ready {
                            update_boot_status(
                                &win_for_boot,
                                "Backend took too long to respond on port 8000",
                                "Check data/logs/sonic_lake.log for details.",
                            );
                            return;
                        }
                    }

                    if let Ok(url) = Url::parse(&target_url) {
                        let _ = win_for_boot.navigate(url);
                    }
                });
            }

            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building Sonic Lake desktop app");

    app.run(move |_app_handle, event| {
        if let RunEvent::Exit = event {
            supervisor_for_exit.shutdown();
        }
    });
}
