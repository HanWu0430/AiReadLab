mod backend;

use std::sync::Mutex;
use tauri::Manager;

pub fn run() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .setup(|app| {
            let resource_dir = app.path().resource_dir().ok();
            match backend::BackendProcess::start(resource_dir) {
                Ok(backend) => {
                    app.manage(Mutex::new(backend));
                }
                Err(err) => {
                    if std::env::var_os("PAPER_AGENT_REQUIRE_NEW_BACKEND").is_some() {
                        return Err(err.into());
                    }
                    eprintln!("{err}");
                    app.manage(Mutex::new(backend::BackendProcess::default()));
                }
            }
            Ok(())
        })
        .on_window_event(|window, event| {
            if matches!(event, tauri::WindowEvent::CloseRequested { .. }) {
                let backend_state = window.state::<Mutex<backend::BackendProcess>>();
                match backend_state.lock() {
                    Ok(mut backend) => backend.stop(),
                    Err(err) => eprintln!("Failed to lock backend process state: {err}"),
                };
            }
        })
        .build(tauri::generate_context!())
        .expect("error while building tauri application");

    app.run(|app_handle, event| {
        // Guarantee backend cleanup on app exit even when the quit path does not
        // emit WindowEvent::CloseRequested (e.g. macOS Cmd+Q / AppleScript quit).
        if let tauri::RunEvent::Exit = event {
            if let Some(state) = app_handle.try_state::<Mutex<backend::BackendProcess>>() {
                match state.lock() {
                    Ok(mut backend) => backend.stop(),
                    Err(err) => eprintln!("Failed to lock backend process state on exit: {err}"),
                };
            }
        }
    });
}
