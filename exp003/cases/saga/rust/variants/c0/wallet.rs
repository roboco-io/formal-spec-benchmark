//! Wallet service: holds payer balances and reserves, captures or cancels holds.

use crate::sim::*;

/// What the wallet knows about one payment.
#[derive(Debug, Clone, PartialEq, Eq, Hash)]
enum Record {
    Held { payer: String, amount: i64 },
    Rejected,
    Cancelled,
    Captured,
}

#[derive(Debug, Clone, PartialEq, Eq, Hash)]
pub struct Wallet {
    available: Balances,
    records: Records<Record>,
}

impl Wallet {
    pub fn new(available: Balances) -> Self {
        Wallet {
            available,
            records: Records::new(),
        }
    }

    fn reserve(&mut self, payment: &Payment) -> Kind {
        match self.records.get(&payment.id) {
            Some(Record::Held { .. } | Record::Captured) => Kind::Reserved,
            Some(Record::Rejected | Record::Cancelled) => Kind::ReserveRejected,
            None => match self.available.get_mut(&payment.payer) {
                Some(balance) if *balance >= payment.amount => {
                    *balance -= payment.amount;
                    let hold = Record::Held {
                        payer: payment.payer.clone(),
                        amount: payment.amount,
                    };
                    self.records.insert(payment.id.clone(), hold);
                    Kind::Reserved
                }
                _ => {
                    self.records.insert(payment.id.clone(), Record::Rejected);
                    Kind::ReserveRejected
                }
            },
        }
    }

    /// Returns `None` when there is nothing to capture.
    fn capture(&mut self, payment: &Payment) -> Option<Kind> {
        match self.records.get(&payment.id) {
            Some(Record::Held { .. }) => {
                self.records.insert(payment.id.clone(), Record::Captured);
                Some(Kind::Captured)
            }
            Some(Record::Captured) => Some(Kind::Captured),
            Some(Record::Rejected | Record::Cancelled) | None => None,
        }
    }

    fn cancel(&mut self, payment: &Payment) -> Kind {
        match self.records.get(&payment.id) {
            Some(Record::Held { payer, amount }) => {
                *self.available.entry(payer.clone()).or_default() += *amount;
                self.records.insert(payment.id.clone(), Record::Cancelled);
                Kind::Cancelled
            }
            None => {
                // Remember the cancellation, so that a late Reserve takes no money.
                self.records.insert(payment.id.clone(), Record::Cancelled);
                Kind::Cancelled
            }
            Some(Record::Rejected | Record::Cancelled) => Kind::Cancelled,
            Some(Record::Captured) => Kind::CancelRejected,
        }
    }
}

impl Service for Wallet {
    fn on_message(&mut self, message: &Message, ctx: &mut Context) {
        let payment = &message.payment;
        let reply = match message.kind {
            Kind::Reserve => Some(self.reserve(payment)),
            Kind::Capture => self.capture(payment),
            Kind::Cancel => Some(self.cancel(payment)),
            _ => None,
        };
        if let Some(reply) = reply {
            ctx.send(reply, payment);
        }
    }
}

impl Ledger for Wallet {
    fn balances(&self) -> &Balances {
        &self.available
    }

    fn holds(&self) -> Balances {
        let mut holds = Balances::new();
        for record in self.records.values() {
            if let Record::Held { payer, amount } = record {
                *holds.entry(payer.clone()).or_default() += amount;
            }
        }
        holds
    }

    fn position(&self, payment: &str) -> Position {
        match self.records.get(payment) {
            Some(Record::Held { .. }) => Position::Held,
            Some(Record::Captured) => Position::Transferred,
            Some(Record::Rejected | Record::Cancelled) | None => Position::Nothing,
        }
    }
}
