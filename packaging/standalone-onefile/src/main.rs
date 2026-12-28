use std::{
    env,
    ffi::OsString,
    fs,
    io::{self, Cursor},
    path::{Path, PathBuf},
    process::Command,
    thread,
    time::Duration,
};
use zip::ZipArchive;

static PAYLOAD: &[u8] = include_bytes!(env!("NKCOLOR_PAYLOAD_ZIP"));
const PAYLOAD_SHA256: &str = env!("NKCOLOR_PAYLOAD_SHA256");
const RESTART_EXIT_CODE: i32 = 75;

#[cfg(windows)]
mod console {
    use std::io;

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

    pub fn configure() -> io::Result<()> {
        let input = unsafe { GetStdHandle(STD_INPUT_HANDLE) };
        if !input.is_null() && input != (-1_isize as *mut std::ffi::c_void) {
            let mut mode = 0_u32;
            if unsafe { GetConsoleMode(input, &mut mode) } != 0 {
                let mode = (mode | ENABLE_EXTENDED_FLAGS) & !ENABLE_QUICK_EDIT_MODE;
                let _ = unsafe { SetConsoleMode(input, mode) };
            }
        }
        let output = unsafe { GetStdHandle(STD_OUTPUT_HANDLE) };
        if !output.is_null() && output != (-1_isize as *mut std::ffi::c_void) {
            let mut mode = 0_u32;
            if unsafe { GetConsoleMode(output, &mut mode) } != 0 {
                let _ = unsafe { SetConsoleMode(output, mode | ENABLE_VIRTUAL_TERMINAL_PROCESSING) };
            }
        }
        Ok(())
    }
}

#[cfg(not(windows))]
mod console {
    use std::io;
    pub fn configure() -> io::Result<()> {
        Ok(())
    }
}

fn runtime_root() -> PathBuf {
    #[cfg(target_os = "windows")]
    let base = env::var_os("LOCALAPPDATA")
        .map(PathBuf::from)
        .unwrap_or_else(env::temp_dir);

    #[cfg(target_os = "macos")]
    let base = env::var_os("HOME")
        .map(|home| PathBuf::from(home).join("Library").join("Application Support"))
        .unwrap_or_else(env::temp_dir);

    #[cfg(all(unix, not(target_os = "macos")))]
    let base = env::var_os("XDG_DATA_HOME")
        .map(PathBuf::from)
        .or_else(|| env::var_os("HOME").map(|home| PathBuf::from(home).join(".local").join("share")))
        .unwrap_or_else(env::temp_dir);

    base.join("nkcolor").join("runtime")
}

fn runtime_matches_payload(root: &Path) -> bool {
    fs::read_to_string(root.join(".complete"))
        .map(|text| text.trim() == PAYLOAD_SHA256)
        .unwrap_or(false)
}

fn extract_payload(destination: &Path) -> Result<(), Box<dyn std::error::Error>> {
    let parent = destination
        .parent()
        .expect("the runtime cache path has no parent");
    fs::create_dir_all(parent)?;
    let staging = parent.join(format!(
        ".runtime-{}-{}.tmp",
        &PAYLOAD_SHA256[..16],
        std::process::id()
    ));
    if staging.exists() {
        fs::remove_dir_all(&staging)?;
    }
    if destination.exists() {
        for attempt in 0..10 {
            match fs::remove_dir_all(destination) {
                Ok(()) => break,
                Err(_) if attempt < 9 => thread::sleep(Duration::from_millis(200)),
                Err(error) => return Err(Box::new(error)),
            }
        }
    }
    fs::create_dir_all(&staging)?;

    let mut archive = ZipArchive::new(Cursor::new(PAYLOAD))?;
    for index in 0..archive.len() {
        let mut entry = archive.by_index(index)?;
        let Some(relative) = entry.enclosed_name() else {
            continue;
        };
        let output = staging.join(relative);
        if entry.is_dir() {
            fs::create_dir_all(&output)?;
            continue;
        }
        if let Some(folder) = output.parent() {
            fs::create_dir_all(folder)?;
        }
        let mut file = fs::File::create(&output)?;
        io::copy(&mut entry, &mut file)?;
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            if let Some(mode) = entry.unix_mode() {
                let perms = fs::Permissions::from_mode(mode & 0o7777);
                fs::set_permissions(&output, perms)?;
            }
        }
    }
    fs::write(staging.join(".complete"), PAYLOAD_SHA256)?;
    fs::rename(&staging, destination)?;
    Ok(())
}

fn server_executable(root: &Path) -> PathBuf {
    #[cfg(windows)]
    let name = "nkcolor-server.exe";
    #[cfg(not(windows))]
    let name = "nkcolor-server";
    root.join("nkcolor-server").join(name)
}

fn sibling_with_suffix(path: &Path, suffix: &str) -> PathBuf {
    let mut text = path.as_os_str().to_os_string();
    text.push(suffix);
    PathBuf::from(text)
}

fn cleanup_previous_executable(startup_exe: &Path) {
    let previous = sibling_with_suffix(startup_exe, ".prev");
    if !previous.is_file() {
        return;
    }
    thread::spawn(move || {
        for _ in 0..10 {
            if fs::remove_file(&previous).is_ok() || !previous.exists() {
                break;
            }
            thread::sleep(Duration::from_millis(250));
        }
    });
}

fn apply_staged_executable(startup_exe: &Path) {
    let staged = sibling_with_suffix(startup_exe, ".new");
    if !staged.is_file() {
        return;
    }
    let previous = sibling_with_suffix(startup_exe, ".prev");
    let _ = fs::remove_file(&previous);
    if fs::rename(startup_exe, &previous).is_err() {
        return;
    }
    if fs::rename(&staged, startup_exe).is_err() {
        let _ = fs::rename(&previous, startup_exe);
    }
}

fn relaunch_args() -> Vec<OsString> {
    let mut args: Vec<OsString> = env::args_os().skip(1).collect();
    let has_browser_flag = args
        .iter()
        .any(|arg| arg == "--browser" || arg == "--no-browser");
    if !has_browser_flag {
        args.push(OsString::from("--no-browser"));
    }
    args
}

fn main() {
    let startup_exe = env::current_exe().ok();
    if let Some(ref exe) = startup_exe {
        cleanup_previous_executable(exe);
    }
    let _ = console::configure();

    let root = runtime_root();
    if !runtime_matches_payload(&root) {
        println!("Preparing nkcolor. This one-time step can take a few minutes.");
        if let Err(error) = extract_payload(&root) {
            eprintln!("Could not prepare nkcolor at {}: {error}", root.display());
            std::process::exit(1);
        }
    }

    let executable = server_executable(&root);
    let status = Command::new(&executable)
        .args(env::args_os().skip(1))
        .env("NKCOLOR_LAUNCHER_RESTART", "1")
        .status()
        .unwrap_or_else(|error| {
            eprintln!(
                "Could not start nkcolor at {}: {error}",
                executable.display()
            );
            std::process::exit(1);
        });

    if status.code() == Some(RESTART_EXIT_CODE) {
        if let Some(ref exe) = startup_exe {
            apply_staged_executable(exe);
            let args = relaunch_args();
            match Command::new(exe).args(&args).spawn() {
                Ok(_) => std::process::exit(0),
                Err(error) => {
                    eprintln!("nkcolor could not relaunch {}: {error}", exe.display());
                    std::process::exit(1);
                }
            }
        }
    }
    std::process::exit(status.code().unwrap_or(1));
}
