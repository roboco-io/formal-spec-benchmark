//! `replay --variant <id> --schedule <file>`: prints the result of one replay as JSON.
//! Exit 2: invalid schedule or unknown variant. Exit 1: usage or read failure.

use std::process::ExitCode;

const USAGE: &str = "usage: replay --variant <id> --schedule <file>";

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let args: Vec<&str> = args.iter().map(String::as_str).collect();
    let (variant, path) = match args[..] {
        ["--variant", v, "--schedule", p] | ["--schedule", p, "--variant", v] => (v, p),
        _ => return fail(1, USAGE),
    };
    let text = match std::fs::read_to_string(path) {
        Ok(text) => text,
        Err(e) => return fail(1, &format!("cannot read {path}: {e}")),
    };
    let schedule: saga::Schedule = match serde_json::from_str(&text) {
        Ok(schedule) => schedule,
        Err(e) => return fail(2, &format!("invalid schedule: {e}")),
    };
    match saga::run(variant, &schedule) {
        Ok(report) => {
            println!("{}", serde_json::to_string(&report).expect("report is serializable"));
            ExitCode::SUCCESS
        }
        Err(e) => fail(2, &e),
    }
}

fn fail(code: u8, message: &str) -> ExitCode {
    eprintln!("{message}");
    ExitCode::from(code)
}
