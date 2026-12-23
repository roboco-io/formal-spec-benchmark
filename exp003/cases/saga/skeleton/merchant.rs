//! Merchant service: holds merchant balances.

use crate::sim::*;

#[derive(Debug, Clone, PartialEq, Eq, Hash)]
pub struct Merchant {
    balances: Balances,
}

impl Merchant {
    pub fn new(balances: Balances) -> Self {
        Merchant { balances }
    }
}

impl Service for Merchant {
    fn on_message(&mut self, _message: &Message, _ctx: &mut Context) {}
}

impl Ledger for Merchant {
    fn balances(&self) -> &Balances {
        &self.balances
    }

    fn position(&self, _payment: &str) -> Position {
        Position::Nothing
    }
}
