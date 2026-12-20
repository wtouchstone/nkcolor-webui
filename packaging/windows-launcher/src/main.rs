use std::{
    env,
    ffi::OsString,
    fs::{self, File, OpenOptions},
    io::{self, Read, Write},
    path::PathBuf,
    process::{Command, Stdio},
    sync::{Arc, Mutex},
    thread,
    time::{SystemTime, UNIX_EPOCH},
};

const RESTART_EXIT_CODE: i32 = 75;

const STD_INPUT_HANDLE: u32 = -10_i32 as u32;
const ENABLE_QUICK_EDIT_MODE: u32 = 0x0040;
const ENABLE_EXTENDED_FLAGS: u32 = 0x0080;
const STD_OUTPUT_HANDLE: u32 = -11_i32 as u32;
const ENABLE_VIRTUAL_TERMINAL_PROCESSING: u32 = 0x0004;

#[link(name = "Kernel32")]
unsafe extern "system" {
    fn GetStdHandle(nStdHandle: u32) -> *mut std::ffi::c_void;
    fn GetConsoleMode(hConsoleHandle: *mut std::ffi::c_void, lpMode: *mut u32) -> i32;
    fn SetConsoleMode(hConsoleHandle: *mut std::ffi::c_void, dwMode: u32) -> i32;
}

fn disable_console_quick_edit() -> io::Result<()> {
    let input = unsafe { GetStdHandle(STD_INPUT_HANDLE) };
    if input.is_null() || input == (-1_isize as *mut std::ffi::c_void) {
        return Err(io::Error::last_os_error());
    }
    let mut mode = 0_u32;
    if unsafe { GetConsoleMode(input, &mut mode) } == 0 {
        return Err(io::Error::last_os_error());
    }
    let mode = (mode | ENABLE_EXTENDED_FLAGS) & !ENABLE_QUICK_EDIT_MODE;
    if unsafe { SetConsoleMode(input, mode) } == 0 {
        return Err(io::Error::last_os_error());
    }
    Ok(())
}

// The server colours its first-launch question. The classic Windows console
// shows colour codes only when this mode is on (2026-11-13).
fn enable_console_colour() -> io::Result<()> {
    let output = unsafe { GetStdHandle(STD_OUTPUT_HANDLE) };
    if output.is_null() || output == (-1_isize as *mut std::ffi::c_void) {
        return Err(io::Error::last_os_error());
    }
    let mut mode = 0_u32;
    if unsafe { GetConsoleMode(output, &mut mode) } == 0 {
        return Err(io::Error::last_os_error());
    }
    if unsafe { SetConsoleMode(output, mode | ENABLE_VIRTUAL_TERMINAL_PROCESSING) } == 0 {
        return Err(io::Error::last_os_error());
    }
    Ok(())
}

fn server_log_path() -> PathBuf {
    let base = env::var_os("USERPROFILE")
        .map(PathBuf::from)
        .unwrap_or_else(env::temp_dir);
    base.join("Pictures")
        .join("nkcolor")
        .join("logs")
        .join("nkcolor-server.log")
}

fn append_log(log: &Arc<Mutex<File>>, level: &str, message: &str) {
    let seconds = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|value| value.as_secs())
        .unwrap_or(0);
    if let Ok(mut file) = log.lock() {
        let _ = writeln!(file, "[{seconds}] {level} launcher {message}");
        let _ = file.flush();
    }
}

fn mirror_output<R: Read + Send + 'static>(
    mut source: R,
    to_stderr: bool,
    log: Arc<Mutex<File>>,
) -> thread::JoinHandle<()> {
    thread::spawn(move || {
        let mut buffer = [0_u8; 8192];
        loop {
            let count = match source.read(&mut buffer) {
                Ok(0) => break,
                Ok(count) => count,
                Err(_) => break,
            };
            if to_stderr {
                let mut output = io::stderr().lock();
                let _ = output.write_all(&buffer[..count]);
                let _ = output.flush();
            } else {
                let mut output = io::stdout().lock();
                let _ = output.write_all(&buffer[..count]);
                let _ = output.flush();
            }
            if let Ok(mut file) = log.lock() {
                let _ = file.write_all(&buffer[..count]);
                let _ = file.flush();
            }
        }
    })
}

fn main() {
    let log_path = server_log_path();
    fs::create_dir_all(log_path.parent().expect("the server log has no parent"))
        .expect("could not create the nkcolor log folder");
    if log_path.is_file() {
        let _ = fs::remove_file(&log_path);
    }
    let log = Arc::new(Mutex::new(
        OpenOptions::new()
            .create(true)
            .write(true)
            .truncate(true)
            .open(&log_path)
            .expect("could not open the nkcolor server log"),
    ));
    match disable_console_quick_edit() {
        Ok(()) => append_log(&log, "INFO", "console Quick Edit disabled"),
        Err(error) => append_log(
            &log,
            "WARN",
            &format!("could not disable console Quick Edit: {error}"),
        ),
    }
    if let Err(error) = enable_console_colour() {
        append_log(
            &log,
            "WARN",
            &format!("could not turn on console colour: {error}"),
        );
    }
    println!("Server log: {}", log_path.display());
    append_log(&log, "INFO", "launcher started");

    let executable = env::current_exe().expect("could not find the nkcolor executable");
    let root: PathBuf = executable
        .parent()
        .expect("the nkcolor executable has no folder")
        .to_path_buf();
    let python = root.join("runtime").join("python.exe");
    let server = root.join("runtime").join("server.py");
    let nkscan = root.join("bin").join("nkscan.exe");
    let mut child = Command::new(&python)
        .arg(&server)
        .arg("--nkscan")
        .arg(&nkscan)
        .args(env::args_os().skip(1))
        .env("NKCOLOR_CRASH_LOG", &log_path)
        .env("NKCOLOR_LAUNCHER_RESTART", "1")
        .env("PYTHONUNBUFFERED", "1")
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap_or_else(|error| {
            append_log(&log, "ERROR", &format!("could not start Python: {error}"));
            panic!(
                "could not start the embedded Python runtime at {}: {error}",
                python.display()
            )
        });
    append_log(
        &log,
        "INFO",
        &format!("server process started with id {}", child.id()),
    );
    let stdout = mirror_output(
        child.stdout.take().expect("server stdout was not captured"),
        false,
        log.clone(),
    );
    let stderr = mirror_output(
        child.stderr.take().expect("server stderr was not captured"),
        true,
        log.clone(),
    );
    let status = child.wait().expect("could not wait for the nkcolor server");
    let _ = stdout.join();
    let _ = stderr.join();
    append_log(
        &log,
        "INFO",
        &format!("server process stopped with exit code {:?}", status.code()),
    );
    if status.code() == Some(RESTART_EXIT_CODE) {
        append_log(&log, "INFO", "restart requested; relaunching server");
        let mut args: Vec<OsString> = env::args_os().skip(1).collect();
        if !args
            .iter()
            .any(|arg| arg == "--browser" || arg == "--no-browser")
        {
            args.push(OsString::from("--no-browser"));
        }
        drop(log);
        match Command::new(&executable).args(&args).spawn() {
            Ok(_) => std::process::exit(0),
            Err(error) => {
                eprintln!(
                    "nkcolor could not relaunch {}: {error}",
                    executable.display()
                );
                std::process::exit(1);
            }
        }
    }
    eprintln!("nkcolor stopped. See {}", log_path.display());
    std::process::exit(status.code().unwrap_or(1));
}
