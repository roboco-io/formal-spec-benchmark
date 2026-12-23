//! `explore --variant <id> --payments <n> --depth <n>`: searches one variant up to the first
//! violation and prints it as JSON. `explore --truth` prints the ground truth of all variants.

use std::process::ExitCode;

const USAGE: &str = "usage: explore --variant <id> --payments <1-3> --depth <n> | explore --truth";

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let args: Vec<&str> = args.iter().map(String::as_str).collect();
    let (variant, payments, depth) = match args[..] {
        ["--truth"] => {
            println!(
                "{}",
                serde_json::to_string_pretty(&saga::explore::truth()).expect("truth is serializable")
            );
            return ExitCode::SUCCESS;
        }
        ["--variant", v, "--payments", p, "--depth", d] => match (p.parse(), d.parse()) {
            (Ok(p @ 1..=3), Ok(d)) => (v, p, d),
            _ => return fail(USAGE),
        },
        _ => return fail(USAGE),
    };
    match saga::explore::explore(variant, payments, depth, true) {
        Ok(found) => {
            println!("{}", serde_json::to_string(&found).expect("result is serializable"));
            ExitCode::SUCCESS
        }
        Err(e) => fail(&e),
    }
}

fn fail(message: &str) -> ExitCode {
    eprintln!("{message}");
    ExitCode::FAILURE
}
