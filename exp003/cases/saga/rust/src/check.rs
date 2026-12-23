//! Property checks S1 to S5 around one engine.

use std::collections::BTreeSet;
use std::hash::Hash;

use crate::sim::Position;
use crate::{Balances, Coordinator, Engine, Ledger, Report, Schedule, WalletReport};

/// Drain actions after which a system that is not quiet breaks S5.
pub const MAX_ACTIONS: usize = 500;

/// S4 holds in the current state.
pub fn s4_holds<O: Coordinator, W: Ledger, M: Ledger>(engine: &Engine<O, W, M>) -> bool {
    let balances = engine
        .wallet()
        .balances()
        .values()
        .chain(engine.merchant().balances().values());
    balances.into_iter().all(|&b| b >= 0)
}

/// The sum of all available balances, holds and merchant balances.
pub fn total<O: Coordinator, W: Ledger, M: Ledger>(engine: &Engine<O, W, M>) -> i64 {
    let holds: i64 = engine.wallet().holds().values().sum();
    holds + engine.wallet().balances().values().sum::<i64>() + engine.merchant().balances().values().sum::<i64>()
}

/// Runs the engine until quiet and adds every broken property to `broken`.
pub fn drain<O: Coordinator, W: Ledger, M: Ledger>(
    engine: &mut Engine<O, W, M>,
    initial_total: i64,
    broken: &mut BTreeSet<&'static str>,
) {
    for _ in 0..MAX_ACTIONS {
        if !engine.advance() {
            break;
        }
        if !s4_holds(engine) {
            broken.insert("S4");
        }
    }
    if !engine.is_quiet() {
        broken.insert("S5");
        return;
    }
    if total(engine) != initial_total {
        broken.insert("S1");
    }
    let split = engine.payments().iter().filter(|p| engine.is_started(&p.id)).any(|p| {
        let sides = (engine.wallet().position(&p.id), engine.merchant().position(&p.id));
        !matches!(
            sides,
            (Position::Transferred, Position::Transferred) | (Position::Nothing, Position::Nothing)
        )
    });
    if split {
        broken.insert("S2");
    }
    if engine.wallet().holds().values().any(|&held| held != 0) {
        broken.insert("S3");
    }
}

/// Applies the steps of a validated schedule, drains and reports.
pub fn replay<O, W, M>(mut engine: Engine<O, W, M>, schedule: &Schedule) -> Report
where
    O: Coordinator + Clone + Hash,
    W: Ledger + Clone + Hash,
    M: Ledger + Clone + Hash,
{
    let initial: &[&Balances] = &[&schedule.initial.wallets, &schedule.initial.merchants];
    let initial_total = initial.iter().flat_map(|b| b.values()).sum();
    let mut broken = BTreeSet::new();
    let mut skipped_steps = 0;
    for step in &schedule.steps {
        if !engine.apply(step) {
            skipped_steps += 1;
        }
        if !s4_holds(&engine) {
            broken.insert("S4");
        }
    }
    drain(&mut engine, initial_total, &mut broken);

    let holds = engine.wallet().holds();
    Report {
        violations: broken.into_iter().map(String::from).collect(),
        skipped_steps,
        wallets: engine
            .wallet()
            .balances()
            .iter()
            .map(|(name, &available)| {
                let holds = holds.get(name).copied().unwrap_or(0);
                (name.clone(), WalletReport { available, holds })
            })
            .collect(),
        merchants: engine.merchant().balances().clone(),
        payments: engine
            .payments()
            .iter()
            .filter_map(|p| Some((p.id.clone(), engine.orchestrator().state(&p.id)?)))
            .collect(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::sim::{Context, Message, Payment, Service};
    use crate::{Kind, Step};

    /// Sends Reserve on start; the wallet side below answers, and this asks again.
    struct Echo;

    impl Service for Echo {
        fn on_message(&mut self, message: &Message, ctx: &mut Context) {
            ctx.send(Kind::Reserve, &message.payment);
        }
    }

    impl Coordinator for Echo {
        fn on_start(&mut self, payment: &Payment, ctx: &mut Context) {
            ctx.send(Kind::Reserve, payment);
        }
        fn state(&self, _: &str) -> Option<String> {
            None
        }
    }

    struct Books(Balances, i64);

    impl Service for Books {
        fn on_message(&mut self, message: &Message, ctx: &mut Context) {
            *self.0.entry("a".into()).or_default() += self.1;
            self.1 = -self.1;
            ctx.send(Kind::Reserved, &message.payment);
        }
    }

    impl Ledger for Books {
        fn balances(&self) -> &Balances {
            &self.0
        }
        fn position(&self, _: &str) -> Position {
            Position::Nothing
        }
    }

    fn broken(delta: i64) -> Vec<&'static str> {
        let payment = Payment {
            id: "p1".into(),
            payer: "a".into(),
            merchant: "m".into(),
            amount: 1,
        };
        let books = |d| Books(Balances::new(), d);
        let mut engine = Engine::new(Echo, books(delta), books(0), vec![payment]);
        engine.apply(&Step::Start("p1".into()));
        let mut broken = BTreeSet::new();
        drain(&mut engine, 0, &mut broken);
        broken.into_iter().collect()
    }

    #[test]
    fn test_s5_when_not_quiet_after_500_actions() {
        assert_eq!(broken(0), ["S5"]);
    }

    #[test]
    fn negative_balance_during_the_drain_is_reported() {
        assert_eq!(broken(-1), ["S4", "S5"]);
    }
}
