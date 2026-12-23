//! Wallet service: holds payer balances.

use crate::sim::*;

#[derive(Debug, Clone, PartialEq, Eq, Hash)]
pub struct Wallet {
    available: Balances,
}

impl Wallet {
    pub fn new(available: Balances) -> Self {
        Wallet { available }
    }
}

impl Service for Wallet {
    fn on_message(&mut self, _message: &Message, _ctx: &mut Context) {}
}

impl Ledger for Wallet {
    fn balances(&self) -> &Balances {
        &self.available
    }

    fn holds(&self) -> Balances {
        Balances::new()
    }

    fn position(&self, _payment: &str) -> Position {
        Position::Nothing
    }
}
