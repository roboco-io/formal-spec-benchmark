//! Merchant service: credits merchants and voids a credit again.

use crate::sim::*;

/// What the merchant service knows about one payment.
#[derive(Debug, Clone, PartialEq, Eq, Hash)]
enum Record {
    Credited { merchant: String, amount: i64 },
    Voided,
}

#[derive(Debug, Clone, PartialEq, Eq, Hash)]
pub struct Merchant {
    balances: Balances,
    records: Records<Record>,
}

impl Merchant {
    pub fn new(balances: Balances) -> Self {
        Merchant {
            balances,
            records: Records::new(),
        }
    }

    fn credit(&mut self, payment: &Payment) -> Kind {
        match self.records.get(&payment.id) {
            None => {
                *self.balances.entry(payment.merchant.clone()).or_default() += payment.amount;
                let credit = Record::Credited {
                    merchant: payment.merchant.clone(),
                    amount: payment.amount,
                };
                self.records.insert(payment.id.clone(), credit);
                Kind::Credited
            }
            Some(Record::Credited { .. }) => Kind::Credited,
            Some(Record::Voided) => Kind::CreditRejected,
        }
    }

    fn void(&mut self, payment: &Payment) -> Kind {
        match self.records.get(&payment.id) {
            Some(Record::Voided) => return Kind::Voided,
            Some(Record::Credited { merchant, amount }) => {
                *self.balances.entry(merchant.clone()).or_default() -= *amount;
            }
            None => {}
        }
        // Recorded even without a credit, so that a late Credit is refused.
        self.records.insert(payment.id.clone(), Record::Voided);
        Kind::Voided
    }
}

impl Service for Merchant {
    fn on_message(&mut self, message: &Message, ctx: &mut Context) {
        let payment = &message.payment;
        let reply = match message.kind {
            Kind::Credit => self.credit(payment),
            Kind::Void => self.void(payment),
            _ => return,
        };
        ctx.send(reply, payment);
    }
}

impl Ledger for Merchant {
    fn balances(&self) -> &Balances {
        &self.balances
    }

    fn position(&self, payment: &str) -> Position {
        match self.records.get(payment) {
            Some(Record::Credited { .. }) => Position::Transferred,
            Some(Record::Voided) | None => Position::Nothing,
        }
    }
}
