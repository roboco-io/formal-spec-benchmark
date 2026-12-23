//! Payment saga cases: the services, a replayer and a bounded explorer.

pub mod check;
pub mod engine;
pub mod evaluate;
pub mod explore;
pub mod sim;

#[path = "../variants/c0"]
pub mod c0 {
    pub mod merchant;
    pub mod orchestrator;
    pub mod wallet;
}
#[path = "../variants/c1"]
pub mod c1 {
    pub mod merchant;
    pub mod orchestrator;
    pub mod wallet;
}
#[path = "../variants/s1"]
pub mod s1 {
    pub mod merchant;
    pub mod orchestrator;
    pub mod wallet;
}
#[path = "../variants/s2"]
pub mod s2 {
    pub mod merchant;
    pub mod orchestrator;
    pub mod wallet;
}
#[path = "../variants/s3"]
pub mod s3 {
    pub mod merchant;
    pub mod orchestrator;
    pub mod wallet;
}
#[path = "../variants/s4"]
pub mod s4 {
    pub mod merchant;
    pub mod orchestrator;
    pub mod wallet;
}

/// Service files under evaluation. They name each other as `crate::wallet` and so on.
#[cfg(feature = "submitted")]
#[rustfmt::skip] // the folder exists only during an evaluation
#[path = "../variants/submitted"]
pub mod submitted {
    pub mod merchant;
    pub mod orchestrator;
    pub mod wallet;
}
#[cfg(feature = "submitted")]
pub use submitted::{merchant, orchestrator, wallet};

use std::collections::BTreeMap;
use std::hash::Hash;

pub use engine::{Engine, Step, Target};
pub use sim::{Balances, Coordinator, Kind, Ledger, Payment, Position, Role, Service};

pub const VARIANTS: &[&str] = &["c0", "c1", "s1", "s2", "s3", "s4"];

const MAX_PAYERS: usize = 2;
const MAX_MERCHANTS: usize = 2;
const MAX_PAYMENTS: usize = 3;
const MAX_STEPS: usize = 60;
/// Bound on balances and amounts, so that no sum can overflow.
const MAX_VALUE: i64 = 1_000_000_000_000;

#[derive(Debug, Clone, PartialEq, Eq, serde::Serialize, serde::Deserialize)]
pub struct Initial {
    pub wallets: Balances,
    pub merchants: Balances,
}

/// A schedule, in the format of `requirements.md`.
#[derive(Debug, Clone, serde::Serialize, serde::Deserialize)]
pub struct Schedule {
    pub initial: Initial,
    pub payments: Vec<Payment>,
    pub steps: Vec<Step>,
}

#[derive(Debug, Clone, PartialEq, Eq, serde::Serialize)]
pub struct WalletReport {
    pub available: i64,
    pub holds: i64,
}

/// The result of one replay. `payments` lists the started payments and their states.
#[derive(Debug, Clone, PartialEq, Eq, serde::Serialize)]
pub struct Report {
    pub violations: Vec<String>,
    pub skipped_steps: usize,
    pub wallets: BTreeMap<String, WalletReport>,
    pub merchants: Balances,
    pub payments: BTreeMap<String, String>,
}

/// Work that is generic over the service types of a variant.
pub trait Job {
    type Out;

    fn run<O, W, M>(self, engine: Engine<O, W, M>) -> Self::Out
    where
        O: Coordinator + Clone + Hash,
        W: Ledger + Clone + Hash,
        M: Ledger + Clone + Hash;
}

/// Runs `job` on a fresh engine built from the services of `variant`.
pub fn with_variant<J: Job>(variant: &str, initial: &Initial, payments: &[Payment], job: J) -> Result<J::Out, String> {
    macro_rules! engine {
        ($v:ident) => {
            job.run(Engine::new(
                $v::orchestrator::Orchestrator::default(),
                $v::wallet::Wallet::new(initial.wallets.clone()),
                $v::merchant::Merchant::new(initial.merchants.clone()),
                payments.to_vec(),
            ))
        };
    }
    Ok(match variant {
        "c0" => engine!(c0),
        "c1" => engine!(c1),
        "s1" => engine!(s1),
        "s2" => engine!(s2),
        "s3" => engine!(s3),
        "s4" => engine!(s4),
        #[cfg(feature = "submitted")]
        "submitted" => engine!(submitted),
        _ => return Err(format!("unknown variant: {variant}")),
    })
}

struct Replay<'a>(&'a Schedule);

impl Job for Replay<'_> {
    type Out = Report;

    fn run<O, W, M>(self, engine: Engine<O, W, M>) -> Report
    where
        O: Coordinator + Clone + Hash,
        W: Ledger + Clone + Hash,
        M: Ledger + Clone + Hash,
    {
        check::replay(engine, self.0)
    }
}

/// Runs one variant against a schedule.
pub fn run(variant: &str, schedule: &Schedule) -> Result<Report, String> {
    if !VARIANTS.contains(&variant) {
        return Err(format!("unknown variant: {variant}"));
    }
    validate(schedule).map_err(|reason| format!("invalid schedule: {reason}"))?;
    with_variant(variant, &schedule.initial, &schedule.payments, Replay(schedule))
}

fn validate(s: &Schedule) -> Result<(), String> {
    let Initial { wallets, merchants } = &s.initial;
    if wallets.len() > MAX_PAYERS {
        return Err(format!("at most {MAX_PAYERS} payers"));
    }
    if merchants.len() > MAX_MERCHANTS {
        return Err(format!("at most {MAX_MERCHANTS} merchants"));
    }
    if s.payments.len() > MAX_PAYMENTS {
        return Err(format!("at most {MAX_PAYMENTS} payments"));
    }
    if s.steps.len() > MAX_STEPS {
        return Err(format!("at most {MAX_STEPS} steps"));
    }
    if let Some((name, _)) = wallets
        .iter()
        .chain(merchants)
        .find(|(_, b)| !(0..=MAX_VALUE).contains(*b))
    {
        return Err(format!("initial balance of {name} must be between 0 and {MAX_VALUE}"));
    }
    for (i, p) in s.payments.iter().enumerate() {
        if !(1..=MAX_VALUE).contains(&p.amount) {
            return Err(format!("{}: amount must be between 1 and {MAX_VALUE}", p.id));
        }
        if !wallets.contains_key(&p.payer) {
            return Err(format!("{}: unknown payer {}", p.id, p.payer));
        }
        if !merchants.contains_key(&p.merchant) {
            return Err(format!("{}: unknown merchant {}", p.id, p.merchant));
        }
        if s.payments[..i].iter().any(|earlier| earlier.id == p.id) {
            return Err(format!("duplicate payment id {}", p.id));
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::sim::{Context, Message, Position, Service};
    use super::*;

    /// Arms a timer on start, never arms one again, and logs the timers that fire.
    #[derive(Default)]
    struct Once {
        fired: Vec<String>,
        restarts: usize,
    }

    impl Service for Once {
        fn on_message(&mut self, _: &Message, _: &mut Context) {}
        fn on_timer(&mut self, payment: &str, _: &mut Context) {
            self.fired.push(payment.to_string());
        }
        fn on_restart(&mut self, _: &mut Context) {
            self.restarts += 1;
        }
    }

    impl Coordinator for Once {
        fn on_start(&mut self, payment: &Payment, ctx: &mut Context) {
            ctx.arm(&payment.id);
        }
        fn state(&self, _: &str) -> Option<String> {
            None
        }
    }

    #[derive(Default)]
    struct Empty(Balances);

    impl Service for Empty {
        fn on_message(&mut self, _: &Message, _: &mut Context) {}
    }

    impl Ledger for Empty {
        fn balances(&self) -> &Balances {
            &self.0
        }
        fn position(&self, _: &str) -> Position {
            Position::Nothing
        }
    }

    fn engine() -> Engine<Once, Empty, Empty> {
        let payments = ["p2", "p1"].map(|id| Payment {
            id: id.into(),
            payer: "a".into(),
            merchant: "m".into(),
            amount: 1,
        });
        let mut engine = Engine::new(Once::default(), Empty::default(), Empty::default(), payments.to_vec());
        assert!(engine.apply(&Step::Start("p1".into())));
        assert!(engine.apply(&Step::Start("p2".into())));
        engine
    }

    #[test]
    fn test_drain_delivers_oldest_then_fires_first_timer() {
        let mut engine = engine();
        assert!(engine.run_until_quiet(10));
        assert_eq!(engine.orchestrator().fired, ["p2", "p1"]);
    }

    #[test]
    fn test_crash_drops_timers_and_runs_restart() {
        let mut engine = engine();
        assert!(engine.apply(&Step::Crash(Role::Wallet)));
        assert_eq!(engine.armed_timers().len(), 2);
        assert!(engine.apply(&Step::Crash(Role::Orchestrator)));
        assert_eq!(engine.orchestrator().restarts, 1);
        assert!(!engine.apply(&Step::Timeout("p1".into())));
        assert!(engine.is_quiet());
    }

    #[test]
    fn test_duplicate_keeps_position_in_flight_order() {
        let payments = ["p1", "p2"].map(|id| Payment {
            id: id.into(),
            payer: "alice".into(),
            merchant: "shop".into(),
            amount: 40,
        });
        let mut engine = Engine::new(
            c0::orchestrator::Orchestrator::default(),
            c0::wallet::Wallet::new([("alice".into(), 100)].into()),
            c0::merchant::Merchant::new([("shop".into(), 0)].into()),
            payments.to_vec(),
        );
        for id in ["p1", "p2"] {
            assert!(engine.apply(&Step::Start(id.into())));
        }
        let oldest = Target {
            to: Role::Wallet,
            kind: Kind::Reserve,
            payment: "p1".into(),
        };
        assert!(engine.apply(&Step::Duplicate(oldest)));
        let order = |e: &Engine<_, _, _>| -> Vec<(Kind, String)> {
            e.in_flight().iter().map(|m| (m.kind, m.payment.id.clone())).collect()
        };
        let of = |kind, id: &str| (kind, id.to_string());
        // The duplicated message is still the oldest, so the drain delivers it first.
        assert_eq!(
            order(&engine),
            [
                of(Kind::Reserve, "p1"),
                of(Kind::Reserve, "p2"),
                of(Kind::Reserved, "p1")
            ]
        );
        assert!(engine.advance());
        assert_eq!(
            order(&engine),
            [
                of(Kind::Reserve, "p2"),
                of(Kind::Reserved, "p1"),
                of(Kind::Reserved, "p1")
            ]
        );
    }
}
