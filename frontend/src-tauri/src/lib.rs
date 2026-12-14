#[cfg(not(any(target_os = "android", target_os = "ios")))]
mod desktop_runtime {
    use std::fs::OpenOptions;
    use std::io::Write;
    use std::sync::Mutex;
    use tauri::{App, AppHandle, Emitter, Manager, RunEvent};
    use tauri_plugin_shell::process::{CommandChild, CommandEvent};
    use tauri_plugin_shell::ShellExt;

    pub struct SidecarState(pub Mutex<Option<CommandChild>>);

    pub fn configure_builder(builder: tauri::Builder<tauri::Wry>) -> tauri::Builder<tauri::Wry> {
        builder
            .plugin(tauri_plugin_shell::init())
            .manage(SidecarState(Mutex::new(None)))
    }

    pub fn setup_app(app: &mut App) {
        // 仅在发布打包态自动拉起 Python Sidecar（默认绑定 0.0.0.0 以便同 Wi-Fi / 虚拟局域网手机端直连）；开发态由 scripts/dev.py 管理
        if !cfg!(debug_assertions) {
            let exe_name = if cfg!(windows) {
                "pixelflow-backend.exe"
            } else {
                "pixelflow-backend"
            };
            let onedir_cmd = app
                .path()
                .resource_dir()
                .ok()
                .map(|dir| dir.join("sidecar").join(exe_name))
                .filter(|path| path.is_file())
                .map(|path| app.shell().command(path));
            let sidecar_cmd = onedir_cmd.or_else(|| app.shell().sidecar("pixelflow-backend").ok());

            if let Some(cmd) = sidecar_cmd {
                if let Ok((mut rx, child)) = cmd
                    .env("PYTHONUNBUFFERED", "1")
                    .args(["--host", "0.0.0.0"])
                    .spawn()
                {
                    let log_path = std::env::temp_dir().join("pixelflow-sidecar.log");
                    if let Ok(mut f) = OpenOptions::new()
                        .create(true)
                        .write(true)
                        .truncate(true)
                        .open(&log_path)
                    {
                        let _ = writeln!(f, "[tauri] spawned pixelflow-backend pid={}", child.pid());
                    }

                    // 必须持续消费 rx 事件通道，避免管道写端关闭或缓冲区满导致后端挂起/触发 SIGPIPE 退出
                    tauri::async_runtime::spawn(async move {
                        let mut log_file = OpenOptions::new().create(true).append(true).open(&log_path).ok();
                        while let Some(event) = rx.recv().await {
                            if let Some(ref mut file) = log_file {
                                match event {
                                    CommandEvent::Stdout(line) => {
                                        let _ = file.write_all(&line);
                                        let _ = writeln!(file);
                                    }
                                    CommandEvent::Stderr(line) => {
                                        let _ = file.write_all(&line);
                                        let _ = writeln!(file);
                                    }
                                    CommandEvent::Error(err) => {
                                        let _ = writeln!(file, "[sidecar error] {err}");
                                    }
                                    CommandEvent::Terminated(payload) => {
                                        let _ = writeln!(
                                            file,
                                            "[sidecar terminated] code={:?} signal={:?}",
                                            payload.code, payload.signal
                                        );
                                    }
                                    _ => {}
                                }
                            }
                        }
                    });

                    if let Some(state) = app.try_state::<SidecarState>() {
                        *state.0.lock().unwrap() = Some(child);
                    }
                }
            }
        }

        if let Some(window) = app.get_webview_window("main") {
            let win_clone = window.clone();
            window.on_window_event(move |event| {
                if let tauri::WindowEvent::DragDrop(tauri::DragDropEvent::Drop { paths, .. }) = event {
                    let path_strings: Vec<String> = paths
                        .iter()
                        .filter_map(|p| p.to_str().map(|s| s.to_string()))
                        .collect();
                    let _ = win_clone.emit("pixelflow://native-drop", path_strings);
                }
            });
        }
    }

    pub fn on_run_event(app_handle: &AppHandle, event: &RunEvent) {
        if let RunEvent::Exit = event {
            if let Some(state) = app_handle.try_state::<SidecarState>() {
                if let Some(child) = state.0.lock().unwrap().take() {
                    let _ = child.kill();
                }
            }
        }
    }
}

#[cfg(any(target_os = "android", target_os = "ios"))]
mod desktop_runtime {
    use tauri::{App, AppHandle, RunEvent};

    pub fn configure_builder(builder: tauri::Builder<tauri::Wry>) -> tauri::Builder<tauri::Wry> {
        builder
    }

    pub fn setup_app(_app: &mut App) {}

    pub fn on_run_event(_app_handle: &AppHandle, _event: &RunEvent) {}
}

mod lan_bridge {
    use std::io;
    use std::net::{Shutdown, SocketAddr, TcpListener, TcpStream, ToSocketAddrs};
    use std::sync::{Arc, OnceLock, RwLock};
    use std::thread;
    use std::time::Duration;

    pub(crate) struct BridgeHandle {
        pub(crate) local_port: u16,
        pub(crate) target: Arc<RwLock<Option<SocketAddr>>>,
    }

    static BRIDGE: OnceLock<BridgeHandle> = OnceLock::new();

    pub fn parse_http_host_port(raw_url: &str) -> Result<(String, u16), String> {
        let trimmed = raw_url.trim().trim_end_matches('/');
        let rest = trimmed
            .strip_prefix("http://")
            .ok_or_else(|| format!("仅对 http:// 地址启用本地桥接: {trimmed}"))?;
        let authority = rest.split('/').next().unwrap_or("");
        let authority = authority.rsplit('@').next().unwrap_or(authority);
        if authority.is_empty() {
            return Err("服务地址缺少主机名或 IP".to_string());
        }
        if authority.starts_with('[') {
            let end = authority.find(']').ok_or_else(|| "无效 IPv6 地址格式".to_string())?;
            let host = &authority[1..end];
            let port_part = &authority[end + 1..];
            let port = if let Some(p) = port_part.strip_prefix(':') {
                p.parse::<u16>().map_err(|_| "无效端口号".to_string())?
            } else {
                80
            };
            return Ok((host.to_string(), port));
        }
        if let Some((host, port_str)) = authority.rsplit_once(':') {
            if !host.is_empty() && port_str.chars().all(|c| c.is_ascii_digit()) {
                let port = port_str.parse::<u16>().map_err(|_| "无效端口号".to_string())?;
                return Ok((host.to_string(), port));
            }
        }
        Ok((authority.to_string(), 80))
    }

    pub(crate) fn relay_bidirectional(client: TcpStream, target: SocketAddr) {
        let Ok(upstream) = TcpStream::connect_timeout(&target, Duration::from_secs(5)) else {
            let _ = client.shutdown(Shutdown::Both);
            return;
        };
        let _ = client.set_nodelay(true);
        let _ = upstream.set_nodelay(true);

        let Ok(mut client_read) = client.try_clone() else {
            return;
        };
        let Ok(mut upstream_write) = upstream.try_clone() else {
            return;
        };

        let c2u = thread::spawn(move || {
            let _ = io::copy(&mut client_read, &mut upstream_write);
            let _ = upstream_write.shutdown(Shutdown::Write);
        });

        let mut upstream_read = upstream;
        let mut client_write = client;
        let _ = io::copy(&mut upstream_read, &mut client_write);
        let _ = client_write.shutdown(Shutdown::Write);
        let _ = c2u.join();
    }

    pub(crate) fn get_or_start_bridge() -> Result<&'static BridgeHandle, String> {
        if let Some(existing) = BRIDGE.get() {
            return Ok(existing);
        }
        let listener = TcpListener::bind("127.0.0.1:0")
            .map_err(|e| format!("无法创建手机本地桥接端口: {e}"))?;
        let local_port = listener
            .local_addr()
            .map_err(|e| format!("无法获取桥接端口: {e}"))?
            .port();
        let target = Arc::new(RwLock::new(None::<SocketAddr>));
        let target_clone = target.clone();

        thread::spawn(move || {
            for incoming in listener.incoming() {
                let Ok(stream) = incoming else {
                    continue;
                };
                let maybe_target = *target_clone.read().unwrap();
                if let Some(addr) = maybe_target {
                    thread::spawn(move || relay_bidirectional(stream, addr));
                }
            }
        });

        let handle = BridgeHandle { local_port, target };
        let _ = BRIDGE.set(handle);
        Ok(BRIDGE.get().expect("bridge initialized"))
    }

    pub fn prepare(target_url: &str) -> Result<String, String> {
        let trimmed = target_url.trim().trim_end_matches('/').to_string();
        if trimmed.starts_with("https://") {
            return Ok(trimmed);
        }
        let (host, port) = parse_http_host_port(&trimmed)?;
        if matches!(host.as_str(), "127.0.0.1" | "localhost" | "::1") {
            return Ok(trimmed);
        }
        let addrs: Vec<SocketAddr> = (host.as_str(), port)
            .to_socket_addrs()
            .map_err(|e| format!("解析 {host}:{port} 失败: {e}"))?
            .collect();
        if addrs.is_empty() {
            return Err(format!("无法解析地址: {host}:{port}"));
        }

        let mut last_err = String::new();
        let mut reachable: Option<SocketAddr> = None;
        for addr in addrs {
            match TcpStream::connect_timeout(&addr, Duration::from_secs(3)) {
                Ok(stream) => {
                    let _ = stream.shutdown(Shutdown::Both);
                    reachable = Some(addr);
                    break;
                }
                Err(e) => {
                    last_err = e.to_string();
                }
            }
        }
        let resolved_addr = reachable.ok_or_else(|| {
            format!("手机原生网络无法连接 {host}:{port}（{last_err}）。请确认电脑端已启动且系统已允许本 App 使用 WLAN")
        })?;

        let bridge = get_or_start_bridge()?;
        *bridge.target.write().unwrap() = Some(resolved_addr);
        Ok(format!("http://127.0.0.1:{}", bridge.local_port))
    }
}

#[tauri::command]
fn prepare_lan_bridge(target_url: String) -> Result<String, String> {
    lan_bridge::prepare(&target_url)
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let builder = desktop_runtime::configure_builder(tauri::Builder::default())
        .invoke_handler(tauri::generate_handler![prepare_lan_bridge])
        .setup(|app| {
            desktop_runtime::setup_app(app);
            Ok(())
        });

    let app = builder
        .build(tauri::generate_context!())
        .expect("error while building PixelFlow Studio");

    app.run(|app_handle, event| {
        desktop_runtime::on_run_event(app_handle, &event);
    });
}

#[cfg(test)]
mod tests {
    use super::lan_bridge;
    use std::io::{Read, Write};
    use std::net::{Shutdown, TcpListener, TcpStream};
    use std::thread;

    #[test]
    fn test_parse_http_host_port() {
        assert_eq!(
            lan_bridge::parse_http_host_port("http://192.168.10.116:8000/").unwrap(),
            ("192.168.10.116".to_string(), 8000)
        );
        assert_eq!(
            lan_bridge::parse_http_host_port("http://studio-mac.local").unwrap(),
            ("studio-mac.local".to_string(), 80)
        );
    }

    #[test]
    fn test_tcp_loopback_bridge_forwards_http() {
        let upstream = TcpListener::bind("127.0.0.1:0").unwrap();
        let upstream_addr = upstream.local_addr().unwrap();
        let server_thread = thread::spawn(move || {
            let (mut conn, _) = upstream.accept().unwrap();
            let mut buf = [0u8; 256];
            let n = conn.read(&mut buf).unwrap();
            assert!(String::from_utf8_lossy(&buf[..n]).contains("GET /api/health"));
            conn.write_all(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok")
                .unwrap();
        });

        let bridge = lan_bridge::get_or_start_bridge().unwrap();
        *bridge.target.write().unwrap() = Some(upstream_addr);

        let mut client = TcpStream::connect(("127.0.0.1", bridge.local_port)).unwrap();
        client
            .write_all(b"GET /api/health HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
            .unwrap();
        client.shutdown(Shutdown::Write).unwrap();

        let mut resp = String::new();
        client.read_to_string(&mut resp).unwrap();
        assert!(resp.contains("HTTP/1.1 200 OK"));
        assert!(resp.ends_with("ok"));
        server_thread.join().unwrap();
    }
}
