//! Judges one set of services: functional checks without faults, a bounded search and
//! random walks. A panic of a service is caught and reported. A handling that never returns,
//! a stack overflow or an exhausted memory cannot be caught in the process; the caller has
//! to limit the run.

use std::collections::BTreeSet;
use std::hash::Hash;
use std::panic::{catch_unwind, AssertUnwindSafe};

use crate::explore::{scenario, steps, Search, Witness, BOUNDS};
use crate::{
    check, with_variant, Coordinator, Engine, Initial, Job, Ledger, Payment, Position, Schedule,
    Step,
};

pub const WALKS: usize = 300;
pub const WALK_STEPS: usize = 60;
pub const STATE_CAP: usize = 3_000_000;
/// The payer balance of the walks: two of the three payments of 40 fit.
pub const WALK_BALANCE: i64 = 100;
pub const WALK_PAYMENTS: usize = 3;
pub const SEED: u64 = 1;

/// What may differ from the contract bounds.
#[derive(Debug, Clone, Copy)]
pub struct Options {
    pub walks: usize,
    pub walk_steps: usize,
    pub walk_payments: usize,
    pub seed: u64,
    pub depth1: usize,
    pub depth2: usize,
    pub state_cap: usize,
}

impl Default for Options {
    fn default() -> Self {
        let [(_, depth1), (_, depth2)] = BOUNDS;
        Options {
            walks: WALKS,
            walk_steps: WALK_STEPS,
            walk_payments: WALK_PAYMENTS,
            seed: SEED,
            depth1,
            depth2,
            state_cap: STATE_CAP,
        }
    }
}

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
    /// Walks performed, up to and including the first that breaks a property.
    #[serde(skip)]
    pub walks_run: usize,
}

/// Runs `job` with the services of `variant`; keeps the message of the first panic.
fn guarded<J: Job>(
    variant: &str,
    initial: &Initial,
    payments: &[Payment],
    job: J,
    panic: &mut Option<String>,
) -> Result<Option<J::Out>, String> {
    match catch_unwind(AssertUnwindSafe(|| {
        with_variant(variant, initial, payments, job)
    })) {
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
        if !engine.run_until_quiet(check::MAX_ACTIONS)
            || engine.wallet().holds().values().any(|&h| h != 0)
        {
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

/// The schedule, without steps, of walk `i`. The first `WALKS` walks share one payer with
/// `WALK_BALANCE`. Later walks rotate through a short balance and two payers with two
/// merchants and unequal amounts.
pub fn walk_scenario(i: usize, payments: usize) -> Schedule {
    let mut case = scenario(payments);
    let kind = if i < WALKS { 0 } else { i % 4 };
    let balance = if kind == 1 { 60 } else { WALK_BALANCE };
    case.initial.wallets.insert("alice".into(), balance);
    if kind >= 2 {
        let other = if kind == 2 { 40 } else { WALK_BALANCE };
        case.initial.wallets.insert("bob".into(), other);
        case.initial.merchants.insert("cafe".into(), 10);
        for (n, payment) in case.payments.iter_mut().enumerate() {
            payment.amount = [40, 30, 50][n % 3];
            if n % 2 == 1 {
                payment.payer = "bob".into();
            }
            if n % 4 >= 2 || (kind == 3 && n % 2 == 1) {
                payment.merchant = "cafe".into();
            }
        }
    }
    case
}

/// How often a walk picks a step of this kind, relative to the others.
fn weight(step: &Step) -> usize {
    match step {
        Step::Deliver(_) => 8,
        Step::Start(_) => 6,
        Step::Timeout(_) => 3,
        Step::Duplicate(_) => 2,
        Step::Drop(_) | Step::Crash(_) => 1,
    }
}

/// A seeded generator of numbers below a bound.
struct Random(u64);

impl Random {
    fn below(&mut self, n: usize) -> usize {
        self.0 = self
            .0
            .wrapping_mul(6_364_136_223_846_793_005)
            .wrapping_add(1);
        (self.0 >> 33) as usize % n
    }

    /// Picks one of the applicable steps, all alike or by `weight`.
    fn step(&mut self, mut choices: Vec<Step>, weighted: bool) -> Step {
        let index = if weighted {
            let mut at = self.below(choices.iter().map(weight).sum());
            let found = choices.iter().position(|step| {
                let inside = at < weight(step);
                at = at.wrapping_sub(weight(step));
                inside
            });
            found.expect("below the sum of the weights")
        } else {
            self.below(choices.len())
        };
        choices.swap_remove(index)
    }
}

/// One random schedule of up to `steps_at_most` steps; returns it if it breaks a property.
struct Walk<'a> {
    random: &'a mut Random,
    steps_at_most: usize,
    weighted: bool,
}

impl Job for Walk<'_> {
    type Out = Option<Witness>;

    fn run<O, W, M>(self, mut engine: Engine<O, W, M>) -> Option<Witness>
    where
        O: Coordinator + Clone + Hash,
        W: Ledger + Clone + Hash,
        M: Ledger + Clone + Hash,
    {
        let total = check::total(&engine);
        let mut path = Vec::new();
        let mut broken = BTreeSet::new();
        for _ in 0..1 + self.random.below(self.steps_at_most) {
            let step = self.random.step(steps(&engine), self.weighted);
            engine.apply(&step);
            path.push(step);
            if !check::s4_holds(&engine) {
                broken.insert("S4");
            }
        }
        check::drain(&mut engine, total, &mut broken);
        if broken.is_empty() {
            return None;
        }
        let properties = broken.iter().map(|p| p.to_string()).collect();
        Some(Witness {
            properties,
            steps: path,
        })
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
/// The searches use `explore::scenario`; the walks use `walk_scenario`. The steps of a
/// violation apply to the scenario of its `found_by`.
pub fn evaluate(variant: &str, options: &Options) -> Result<Evaluation, String> {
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
    for (payments, depth) in [(1, options.depth1), (2, options.depth2)] {
        let depth = found
            .as_ref()
            .map_or(depth, |v| depth.min(v.length.saturating_sub(1)));
        let case = scenario(payments);
        let job = Search {
            depth,
            stop_at_first: true,
            cap: options.state_cap,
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

    let mut walks_run = 0;
    if found.is_none() {
        let mut random = Random(options.seed);
        while walks_run < options.walks && found.is_none() {
            let case = walk_scenario(walks_run, options.walk_payments);
            let job = Walk {
                random: &mut random,
                steps_at_most: options.walk_steps.max(1),
                // Beyond the default walks, every other one favours progress.
                weighted: walks_run >= WALKS && walks_run % 8 >= 4,
            };
            walks_run += 1;
            match guarded(variant, &case.initial, &case.payments, job, &mut panic)? {
                Some(witness) => found = witness.map(|w| violation(w, "walk")),
                None => {
                    bounds_reached = false;
                    break;
                }
            }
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
            one_payment_depth: options.depth1,
            two_payment_depth: options.depth2,
            walks: options.walks,
            state_cap: options.state_cap,
        },
        states,
        bounds_reached,
        walks_run,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{Kind, Role, Target};

    #[test]
    fn later_walks_use_two_payers_and_two_merchants() {
        let parties = |i| {
            let initial = walk_scenario(i, 3).initial;
            (initial.wallets.len(), initial.merchants.len())
        };
        assert!((0..WALKS).all(|i| parties(i) == (1, 1)));
        assert!((WALKS..WALKS + 4).any(|i| parties(i) == (2, 2)));
    }

    #[test]
    fn both_choices_reach_every_kind_of_step() {
        let target = Target {
            to: Role::Wallet,
            kind: Kind::Reserve,
            payment: "p1".into(),
        };
        let all = vec![
            Step::Start("p1".into()),
            Step::Deliver(target.clone()),
            Step::Duplicate(target.clone()),
            Step::Drop(target),
            Step::Timeout("p1".into()),
            Step::Crash(Role::Orchestrator),
            Step::Crash(Role::Wallet),
            Step::Crash(Role::Merchant),
        ];
        for weighted in [false, true] {
            let mut random = Random(SEED);
            let mut seen = Vec::new();
            for _ in 0..1000 {
                let step = random.step(all.clone(), weighted);
                if !seen.contains(&step) {
                    seen.push(step);
                }
            }
            assert_eq!(seen.len(), all.len(), "weighted: {weighted}");
        }
    }
}
