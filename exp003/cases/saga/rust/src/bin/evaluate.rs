//! `evaluate [--variant <id>]`: prints the evaluation of one set of services as JSON. The
//! default variant is `submitted`, which needs the cargo feature of that name.

use std::process::ExitCode;

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let args: Vec<&str> = args.iter().map(String::as_str).collect();
    let variant = match args[..] {
        [] => "submitted",
        ["--variant", v] => v,
        _ => {
            eprintln!("usage: evaluate [--variant <id>]");
            return ExitCode::FAILURE;
        }
    };
    // Panics are part of the result; the default hook would only repeat them.
    std::panic::set_hook(Box::new(|_| {}));
    match saga::evaluate::evaluate(variant) {
        Ok(evaluation) => {
            println!(
                "{}",
                serde_json::to_string(&evaluation).expect("evaluation is serializable")
            );
            ExitCode::SUCCESS
        }
        Err(e) => {
            eprintln!("{e}");
            ExitCode::FAILURE
        }
    }
}
