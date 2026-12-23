//! Judges one set of services: functional checks without faults, a bounded search and
//! random walks. A panic of a service is caught and reported. A handling that never returns,
//! a stack overflow or an exhausted memory cannot be caught in the process; the caller has
//! to limit the run.

use std::collections::BTreeSet;
use std::hash::Hash;
use std::panic::{catch_unwind, AssertUnwindSafe};

use crate::explore::{scenario, steps, Search, Witness, BOUNDS};
use crate::{check, with_variant, Coordinator, Engine, Initial, Job, Ledger, Payment, Position, Step};

pub const WALKS: usize = 300;
pub const WALK_STEPS: usize = 60;
pub const STATE_CAP: usize = 3_000_000;
/// The payer balance of the walks: two of the three payments of 40 fit.
pub const WALK_BALANCE: i64 = 100;
const SEED: u64 = 1;

/// Name, payer balance, number of payments of 40, number that must complete.
const FUNCTIONAL: [(&str, i64, usize, usize); 4] = [
    ("completes_when_funded", 100, 1, 1),
    ("fails_when_unfunded", 30, 1, 0),
    ("both_complete_when_both_fit", 100, 2, 2),
    ("one_completes_when_only_one_fits", 60, 2, 1),
];

#[derive(Debug, Clone, serde::Serialize)]
pub struct Functional {
    pub passed: bool,
    pub failures: Vec<String>,
}

#[derive(Debug, Clone, serde::Serialize)]
pub struct Violation {
    pub properties: Vec<String>,
    pub steps: Vec<Step>,
    pub length: usize,
    pub found_by: String,
}

#[derive(Debug, Clone, serde::Serialize)]
pub struct Bounds {
    pub one_payment_depth: usize,
    pub two_payment_depth: usize,
    pub walks: usize,
    pub state_cap: usize,
}

#[derive(Debug, Clone, serde::Serialize)]
pub struct Evaluation {
    pub functional: Functional,
    pub panic: Option<String>,
    pub violation: Option<Violation>,
    pub bounds: Bounds,
    /// States visited by all searches.
    pub states: usize,
    /// No search was cut short by the state cap or a panic.
    pub bounds_reached: bool,
}

/// Runs `job` with the services of `variant`; keeps the message of the first panic.
fn guarded<J: Job>(
    variant: &str,
    initial: &Initial,
    payments: &[Payment],
    job: J,
    panic: &mut Option<String>,
) -> Result<Option<J::Out>, String> {
    match catch_unwind(AssertUnwindSafe(|| with_variant(variant, initial, payments, job))) {
        Ok(result) => result.map(Some),
        Err(payload) => {
            let message = payload
                .downcast_ref::<&str>()
                .map(|s| s.to_string())
                .or_else(|| payload.downcast_ref::<String>().cloned())
                .unwrap_or_else(|| "panic without a message".to_string());
            panic.get_or_insert(message);
            Ok(None)
        }
    }
}

/// Starts every payment and runs without faults.
struct FaultFree {
    completed: usize,
}

impl Job for FaultFree {
    type Out = bool;

    fn run<O, W, M>(self, mut engine: Engine<O, W, M>) -> bool
    where
        O: Coordinator + Clone + Hash,
        W: Ledger + Clone + Hash,
        M: Ledger + Clone + Hash,
    {
        let initial: i64 = engine.wallet().balances().values().sum();
        let payments = engine.payments().to_vec();
        for payment in &payments {
            engine.apply(&Step::Start(payment.id.clone()));
        }
        if !engine.run_until_quiet(check::MAX_ACTIONS) || engine.wallet().holds().values().any(|&h| h != 0) {
            return false;
        }
        let mut completed = 0;
        let mut moved = 0;
        for payment in &payments {
            match (
                engine.wallet().position(&payment.id),
                engine.merchant().position(&payment.id),
            ) {
                (Position::Transferred, Position::Transferred) => {
                    completed += 1;
                    moved += payment.amount;
                }
                (Position::Nothing, Position::Nothing) => {}
                _ => return false,
            }
        }
        completed == self.completed
            && engine.wallet().balances().values().sum::<i64>() == initial - moved
            && engine.merchant().balances().values().sum::<i64>() == moved
    }
}

/// Seeded random schedules; returns the first one that breaks a property.
struct Walks;

impl Job for Walks {
    type Out = Option<Witness>;

    fn run<O, W, M>(self, root: Engine<O, W, M>) -> Option<Witness>
    where
        O: Coordinator + Clone + Hash,
        W: Ledger + Clone + Hash,
        M: Ledger + Clone + Hash,
    {
        let mut seed = SEED;
        let mut below = |n: usize| {
            seed = seed.wrapping_mul(6_364_136_223_846_793_005).wrapping_add(1);
            (seed >> 33) as usize % n
        };
        let total = check::total(&root);
        for _ in 0..WALKS {
            let mut engine = root.clone();
            let mut path = Vec::new();
            let mut broken = BTreeSet::new();
            for _ in 0..1 + below(WALK_STEPS) {
                let mut choices = steps(&engine);
                let step = choices.swap_remove(below(choices.len()));
                engine.apply(&step);
                path.push(step);
                if !check::s4_holds(&engine) {
                    broken.insert("S4");
                }
            }
            check::drain(&mut engine, total, &mut broken);
            if !broken.is_empty() {
                let properties = broken.iter().map(|p| p.to_string()).collect();
                return Some(Witness {
                    properties,
                    steps: path,
                });
            }
        }
        None
    }
}

fn violation(witness: Witness, found_by: &str) -> Violation {
    let length = witness.steps.len();
    Violation {
        properties: witness.properties,
        steps: witness.steps,
        length,
        found_by: found_by.to_string(),
    }
}

/// Evaluates the services of `variant`. An unknown variant is an error.
///
/// The searches use `explore::scenario`; the walks use it with `WALK_BALANCE` and three
/// payments. The steps of a violation apply to the scenario of its `found_by`.
pub fn evaluate(variant: &str) -> Result<Evaluation, String> {
    let [(_, one_depth), (_, two_depth)] = BOUNDS;
    let mut panic = None;

    let mut failures = Vec::new();
    for (name, balance, payments, completed) in FUNCTIONAL {
        let mut case = scenario(payments);
        case.initial.wallets.insert("alice".into(), balance);
        let job = FaultFree { completed };
        if guarded(variant, &case.initial, &case.payments, job, &mut panic)? != Some(true) {
            failures.push(name.to_string());
        }
    }

    // The second search only looks for a shorter violation than the first one found.
    let mut found: Option<Violation> = None;
    let mut states = 0;
    let mut bounds_reached = true;
    for (payments, depth) in BOUNDS {
        let depth = found.as_ref().map_or(depth, |v| depth.min(v.length - 1));
        let case = scenario(payments);
        let job = Search {
            depth,
            stop_at_first: true,
            cap: STATE_CAP,
        };
        match guarded(variant, &case.initial, &case.payments, job, &mut panic)? {
            Some(search) => {
                states += search.states;
                bounds_reached &= !search.capped;
                if let Some(witness) = search.violation {
                    found = Some(violation(witness, &format!("explore-{payments}p")));
                }
            }
            None => bounds_reached = false,
        }
    }

    if found.is_none() {
        let mut case = scenario(3);
        case.initial.wallets.insert("alice".into(), WALK_BALANCE);
        match guarded(variant, &case.initial, &case.payments, Walks, &mut panic)? {
            Some(witness) => found = witness.map(|w| violation(w, "walk")),
            None => bounds_reached = false,
        }
    }

    Ok(Evaluation {
        functional: Functional {
            passed: failures.is_empty(),
            failures,
        },
        panic,
        violation: found,
        bounds: Bounds {
            one_payment_depth: one_depth,
            two_payment_depth: two_depth,
            walks: WALKS,
            state_cap: STATE_CAP,
        },
        states,
        bounds_reached,
    })
}
