//! `evaluate [--variant <id>] [bounds]`: prints the evaluation of one set of services as JSON.
//! The default variant is `submitted`, which needs the cargo feature of that name. With any
//! option, the number of walks performed goes to stderr.

use std::process::ExitCode;

use saga::evaluate::{evaluate, Options};

const USAGE: &str =
    "usage: evaluate [--variant <id>] [--walks N] [--walk-steps N] [--walk-payments N] \
                     [--seed N] [--depth1 N] [--depth2 N] [--state-cap N]";

/// The variant and the bounds, or `None` for arguments that do not fit `USAGE`.
fn parse(args: &[String]) -> Option<(&str, Options)> {
    let mut variant = "submitted";
    let mut options = Options::default();
    for pair in args.chunks(2) {
        let [name, value] = pair else { return None };
        let number = || value.parse::<usize>().ok();
        match name.as_str() {
            "--variant" => variant = value,
            "--walks" => options.walks = number()?,
            "--walk-steps" => options.walk_steps = number()?,
            "--walk-payments" => options.walk_payments = number()?,
            "--seed" => options.seed = value.parse().ok()?,
            "--depth1" => options.depth1 = number()?,
            "--depth2" => options.depth2 = number()?,
            "--state-cap" => options.state_cap = number()?,
            _ => return None,
        }
    }
    Some((variant, options))
}

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let Some((variant, options)) = parse(&args) else {
        eprintln!("{USAGE}");
        return ExitCode::FAILURE;
    };
    // Panics are part of the result; the default hook would only repeat them.
    std::panic::set_hook(Box::new(|_| {}));
    match evaluate(variant, &options) {
        Ok(evaluation) => {
            println!(
                "{}",
                serde_json::to_string(&evaluation).expect("evaluation is serializable")
            );
            if args.iter().any(|a| a != "--variant" && a.starts_with("--")) {
                eprintln!("walks run: {}", evaluation.walks_run);
            }
            ExitCode::SUCCESS
        }
        Err(e) => {
            eprintln!("{e}");
            ExitCode::FAILURE
        }
    }
}
