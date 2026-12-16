use std::{
    env,
    fs,
    io::{Read, Write},
    net::{SocketAddr, TcpStream},
    path::{Path, PathBuf},
    process::{Child, Command, Stdio},
    thread,
    time::Duration,
};

#[cfg(unix)]
use std::os::unix::process::CommandExt;

#[cfg(windows)]
use std::os::windows::{io::AsRawHandle, process::CommandExt};

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x08000000;

const BACKEND_HOST: &str = "127.0.0.1";
const DEFAULT_BACKEND_PORT: u16 = 8765;
const BUNDLED_BACKEND_DIR: &str = "paper-agent-backend";
const BUNDLED_BACKEND_NAME: &str = "paper-agent-backend";

pub struct BackendProcess {
    child: Option<Child>,
    #[cfg(windows)]
    job: Option<ProcessJob>,
}

impl Default for BackendProcess {
    fn default() -> Self {
        Self {
            child: None,
            #[cfg(windows)]
            job: None,
        }
    }
}

impl BackendProcess {
    pub fn start(resource_dir: Option<PathBuf>) -> Result<Self, String> {
        let port = backend_port()?;
        if backend_is_ready(port) {
            if env::var_os("PAPER_AGENT_REQUIRE_NEW_BACKEND").is_some() {
                return Err(format!("Port {port} is already occupied. Close the other demo session and try again."));
            }
            println!("Paper Read Agent backend is already running.");
            return Ok(Self::default());
        }

        if backend_port_is_open(port) {
            return Err(format!(
                "Port {port} is occupied, but Paper Read Agent /health did not respond. Close the other process using 127.0.0.1:{port}, or restart the app."
            ));
        }

        let launch = resolve_backend_launch(resource_dir.as_deref())?;

        let mut command = launch.command(port);

        if cfg!(debug_assertions) {
            command.stdout(Stdio::inherit()).stderr(Stdio::inherit());
        } else {
            command.stdout(Stdio::null()).stderr(Stdio::null());
        }

        #[cfg(windows)]
        let job = ProcessJob::new()?;

        let child = command
            .spawn()
            .map_err(|err| format!("Failed to start backend: {err}"))?;

        #[cfg(windows)]
        let child = {
            let mut child = child;
            if let Err(err) = job.assign(&child) {
                let _ = child.kill();
                let _ = child.wait();
                return Err(err);
            }
            child
        };

        let mut backend = Self {
            child: Some(child),
            #[cfg(windows)]
            job: Some(job),
        };
        backend.wait_until_ready(port)?;
        Ok(backend)
    }

    pub fn stop(&mut self) {
        let Some(mut child) = self.child.take() else {
            return;
        };

        let pid = child.id();

        // PyInstaller onefile re-executes the real server as a grandchild of
        // the process we started, and killing only the direct child leaves an
        // orphan holding the backend port. On unix the child was started with
        // process_group(0), so signal the whole group; on Windows the Job
        // Object already covers the tree.
        #[cfg(unix)]
        kill_process_group(pid, libc::SIGTERM);

        if child.try_wait().ok().flatten().is_none() {
            for _ in 0..20 {
                if child.try_wait().ok().flatten().is_some() {
                    break;
                }
                thread::sleep(Duration::from_millis(50));
            }
        }

        if child.try_wait().ok().flatten().is_none() {
            if let Err(err) = child.kill() {
                eprintln!("Failed to stop backend process: {err}");
            }
            let _ = child.wait();
        }

        #[cfg(unix)]
        kill_process_group(pid, libc::SIGKILL);

        #[cfg(windows)]
        {
            self.job = None;
        }
    }

    fn wait_until_ready(&mut self, port: u16) -> Result<(), String> {
        for _ in 0..150 {
            if backend_is_ready(port) {
                println!("Paper Read Agent backend is ready.");
                return Ok(());
            }

            if let Some(child) = self.child.as_mut() {
                if let Ok(Some(status)) = child.try_wait() {
                    self.child = None;
                    return Err(format!("Backend exited before it was ready: {status}"));
                }
            }

            thread::sleep(Duration::from_millis(200));
        }

        self.stop();
        Err("Timed out waiting for backend to become ready.".to_string())
    }
}

impl Drop for BackendProcess {
    fn drop(&mut self) {
        self.stop();
    }
}

fn backend_port() -> Result<u16, String> {
    match env::var("PAPER_AGENT_BACKEND_PORT") {
        Ok(value) => value.parse::<u16>().ok().filter(|port| *port > 0)
            .ok_or_else(|| "PAPER_AGENT_BACKEND_PORT must be a valid nonzero port.".to_string()),
        Err(env::VarError::NotPresent) => Ok(DEFAULT_BACKEND_PORT),
        Err(err) => Err(format!("Cannot read PAPER_AGENT_BACKEND_PORT: {err}")),
    }
}

fn backend_is_ready(port: u16) -> bool {
    let Ok(addr) = format!("{BACKEND_HOST}:{port}").parse::<SocketAddr>() else {
        return false;
    };

    let Ok(mut stream) = TcpStream::connect_timeout(&addr, Duration::from_millis(300)) else {
        return false;
    };

    let _ = stream.set_read_timeout(Some(Duration::from_millis(500)));
    let _ = stream.set_write_timeout(Some(Duration::from_millis(500)));

    let request = format!(
        "GET /health HTTP/1.1\r\nHost: {BACKEND_HOST}:{port}\r\nConnection: close\r\n\r\n"
    );

    if stream.write_all(request.as_bytes()).is_err() {
        return false;
    }

    let mut response = String::new();
    stream.read_to_string(&mut response).is_ok() && response.starts_with("HTTP/1.1 200")
}

fn backend_port_is_open(port: u16) -> bool {
    let Ok(addr) = format!("{BACKEND_HOST}:{port}").parse::<SocketAddr>() else {
        return false;
    };

    TcpStream::connect_timeout(&addr, Duration::from_millis(300)).is_ok()
}

#[cfg(unix)]
fn kill_process_group(pid: u32, signal: libc::c_int) {
    if pid == 0 {
        return;
    }
    // The backend was started with process_group(0), so its process group id
    // equals its pid; a negative pid targets the whole group.
    unsafe {
        libc::kill(-(pid as libc::c_int), signal);
    }
}

fn find_project_root() -> Result<PathBuf, String> {
    let mut candidates = Vec::new();

    if let Ok(root) = env::var("PAPER_AGENT_PROJECT_ROOT") {
        candidates.push(PathBuf::from(root));
    }

    if let Ok(current_dir) = env::current_dir() {
        candidates.extend(ancestors(current_dir));
    }

    candidates.push(PathBuf::from(env!("CARGO_MANIFEST_DIR")));

    if let Some(parent) = Path::new(env!("CARGO_MANIFEST_DIR")).parent() {
        candidates.push(parent.to_path_buf());
    }

    if let Ok(exe) = env::current_exe() {
        if let Some(exe_dir) = exe.parent() {
            candidates.extend(ancestors(exe_dir.to_path_buf()));
        }
    }

    candidates
        .into_iter()
        .find(|candidate| candidate.join("backend").join("app").join("main.py").exists())
        .ok_or_else(|| {
            "Could not find project root. Set PAPER_AGENT_PROJECT_ROOT to the repository directory."
                .to_string()
        })
}

fn ancestors(path: PathBuf) -> Vec<PathBuf> {
    path.ancestors().take(6).map(Path::to_path_buf).collect()
}

enum BackendLaunch {
    Bundled { executable: PathBuf, working_dir: PathBuf },
    Python { python: PathBuf, project_root: PathBuf },
}

impl BackendLaunch {
    fn command(&self, port: u16) -> Command {
        match self {
            Self::Bundled {
                executable,
                working_dir,
            } => {
                println!(
                    "Starting bundled Paper Read Agent backend with {} from {}",
                    executable.display(),
                    working_dir.display()
                );
                let mut command = Command::new(executable);
                #[cfg(unix)]
                command.process_group(0);
                #[cfg(windows)]
                command.creation_flags(CREATE_NO_WINDOW);
                command
                    .arg("--host")
                    .arg(BACKEND_HOST)
                    .arg("--port")
                    .arg(port.to_string())
                    .current_dir(working_dir)
                    .env("PYTHONUTF8", "1")
                    .stdin(Stdio::null());
                command
            }
            Self::Python {
                python,
                project_root,
            } => {
                println!(
                    "Starting Paper Read Agent backend with {} from {}",
                    python.display(),
                    project_root.display()
                );
                let mut command = Command::new(python);
                #[cfg(unix)]
                command.process_group(0);
                #[cfg(windows)]
                command.creation_flags(CREATE_NO_WINDOW);
                command
                    .arg("-m")
                    .arg("uvicorn")
                    .arg("backend.app.main:app")
                    .arg("--host")
                    .arg(BACKEND_HOST)
                    .arg("--port")
                    .arg(port.to_string())
                    .current_dir(project_root)
                    .env("PYTHONUTF8", "1")
                    .stdin(Stdio::null());
                command
            }
        }
    }
}

fn resolve_backend_launch(resource_dir: Option<&Path>) -> Result<BackendLaunch, String> {
    if env::var_os("PAPER_AGENT_USE_PROJECT_BACKEND").is_none() {
        if let Some(executable) = find_bundled_backend(resource_dir) {
            let working_dir = executable
                .parent()
                .map(Path::to_path_buf)
                .unwrap_or_else(|| PathBuf::from("."));
            return Ok(BackendLaunch::Bundled {
                executable,
                working_dir,
            });
        }
    }

    let project_root = find_project_root()?;
    let python = find_python(&project_root)?;
    Ok(BackendLaunch::Python {
        python,
        project_root,
    })
}

fn find_bundled_backend(resource_dir: Option<&Path>) -> Option<PathBuf> {
    if let Ok(value) = env::var("PAPER_AGENT_BACKEND_EXECUTABLE") {
        let candidate = PathBuf::from(value);
        if executable_exists(&candidate) {
            return Some(candidate);
        }
    }

    let resource_dir = resource_dir?;
    bundled_backend_candidates(resource_dir)
        .into_iter()
        .find(|candidate| executable_exists(candidate))
}

fn bundled_backend_candidates(resource_dir: &Path) -> Vec<PathBuf> {
    let executable_name = if cfg!(windows) {
        format!("{BUNDLED_BACKEND_NAME}.exe")
    } else {
        BUNDLED_BACKEND_NAME.to_string()
    };

    vec![
        resource_dir
            .join(BUNDLED_BACKEND_DIR)
            .join(&executable_name),
        resource_dir.join(&executable_name),
    ]
}

fn executable_exists(candidate: &Path) -> bool {
    fs::metadata(candidate)
        .map(|metadata| metadata.is_file())
        .unwrap_or(false)
}

fn find_python(project_root: &Path) -> Result<PathBuf, String> {
    if let Ok(value) = env::var("PAPER_AGENT_PYTHON") {
        let candidate = PathBuf::from(value);
        if python_can_start(&candidate) {
            return Ok(candidate);
        }
    }

    let venv_python = if cfg!(windows) {
        project_root.join(".venv").join("Scripts").join("python.exe")
    } else {
        project_root.join(".venv").join("bin").join("python")
    };

    if fs::metadata(&venv_python).is_ok() && python_can_start(&venv_python) {
        return Ok(venv_python);
    }

    let system_python = PathBuf::from(if cfg!(windows) { "python" } else { "python3" });
    if python_can_start(&system_python) {
        return Ok(system_python);
    }

    Err(format!(
        "Could not find a usable Python runtime. Create the project .venv, install backend requirements, or set PAPER_AGENT_PYTHON to a Python executable. Checked project root: {}",
        project_root.display()
    ))
}

fn python_can_start(candidate: &Path) -> bool {
    let mut command = Command::new(candidate);
    #[cfg(windows)]
    command.creation_flags(CREATE_NO_WINDOW);
    command
        .arg("--version")
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status()
        .is_ok()
}

#[cfg(windows)]
struct ProcessJob {
    handle: windows_sys::Win32::Foundation::HANDLE,
}

#[cfg(windows)]
unsafe impl Send for ProcessJob {}

#[cfg(windows)]
impl ProcessJob {
    fn new() -> Result<Self, String> {
        use std::{mem, ptr};
        use windows_sys::Win32::{
            Foundation::CloseHandle,
            System::JobObjects::{
                CreateJobObjectW, JobObjectExtendedLimitInformation,
                SetInformationJobObject, JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
                JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
            },
        };

        let handle = unsafe { CreateJobObjectW(ptr::null(), ptr::null()) };
        if handle.is_null() {
            return Err("Failed to create Windows job object for backend process.".to_string());
        }

        let mut info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION::default();
        info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;

        let ok = unsafe {
            SetInformationJobObject(
                handle,
                JobObjectExtendedLimitInformation,
                &info as *const _ as *const _,
                mem::size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
            )
        };

        if ok == 0 {
            unsafe {
                CloseHandle(handle);
            }
            return Err("Failed to configure Windows job object for backend process.".to_string());
        }

        Ok(Self { handle })
    }

    fn assign(&self, child: &Child) -> Result<(), String> {
        use windows_sys::Win32::System::JobObjects::AssignProcessToJobObject;

        let child_handle = child.as_raw_handle() as windows_sys::Win32::Foundation::HANDLE;
        let ok = unsafe { AssignProcessToJobObject(self.handle, child_handle) };

        if ok == 0 {
            return Err("Failed to attach backend process to Windows job object.".to_string());
        }

        Ok(())
    }
}

#[cfg(windows)]
impl Drop for ProcessJob {
    fn drop(&mut self) {
        use windows_sys::Win32::Foundation::CloseHandle;

        if !self.handle.is_null() {
            unsafe {
                CloseHandle(self.handle);
            }
        }
    }
}
