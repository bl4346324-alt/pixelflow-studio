use std::sync::Mutex;
use tauri::{Emitter, Manager, RunEvent};
use tauri_plugin_shell::process::CommandChild;
use tauri_plugin_shell::ShellExt;

struct SidecarState(Mutex<Option<CommandChild>>);

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .manage(SidecarState(Mutex::new(None)))
        .setup(|app| {
            // 仅在打包态或已存在 Sidecar 二进制时拉起本地 Python 服务；开发态由 scripts/dev.py 管理
            if !cfg!(debug_assertions) {
                if let Ok(cmd) = app.shell().sidecar("pixelflow-backend") {
                    if let Ok((_rx, child)) = cmd.spawn() {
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
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building PixelFlow Studio");

    app.run(|app_handle, event| {
        if let RunEvent::Exit = event {
            if let Some(state) = app_handle.try_state::<SidecarState>() {
                if let Some(child) = state.0.lock().unwrap().take() {
                    let _ = child.kill();
                }
            }
        }
    });
}
