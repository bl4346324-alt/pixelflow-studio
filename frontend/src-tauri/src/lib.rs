#[cfg(not(any(target_os = "android", target_os = "ios")))]
mod desktop_runtime {
    use std::sync::Mutex;
    use tauri::{App, AppHandle, Emitter, Manager, RunEvent};
    use tauri_plugin_shell::process::CommandChild;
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
            if let Ok(cmd) = app.shell().sidecar("pixelflow-backend") {
                if let Ok((_rx, child)) = cmd.args(["--host", "0.0.0.0"]).spawn() {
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

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let builder = desktop_runtime::configure_builder(tauri::Builder::default()).setup(|app| {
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
