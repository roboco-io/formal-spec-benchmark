//! Payments, messages and the interface that each service implements.
//!
//! A service handles one message, one timer or one restart at a time. Such a handling is
//! atomic. The fields of a service are its durable state.

use std::collections::{BTreeMap, BTreeSet};

/// Durable records of a service, by payment id.
pub type Records<R> = BTreeMap<String, R>;

/// Balances by account name.
pub type Balances = BTreeMap<String, i64>;

/// One payment from a payer's wallet to a merchant.
#[derive(Debug, Clone, PartialEq, Eq, Hash, serde::Serialize, serde::Deserialize)]
pub struct Payment {
    pub id: String,
    pub payer: String,
    pub merchant: String,
    pub amount: i64,
}

/// A receiver of messages.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, serde::Serialize, serde::Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Role {
    Orchestrator,
    Wallet,
    Merchant,
}

/// The message types.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, serde::Serialize, serde::Deserialize)]
pub enum Kind {
    Reserve,
    Capture,
    Cancel,
    Reserved,
    ReserveRejected,
    Captured,
    Cancelled,
    CancelRejected,
    Credit,
    Void,
    Credited,
    CreditRejected,
    Voided,
}

impl Kind {
    /// The service that receives this type of message.
    pub fn receiver(self) -> Role {
        match self {
            Kind::Reserve | Kind::Capture | Kind::Cancel => Role::Wallet,
            Kind::Credit | Kind::Void => Role::Merchant,
            _ => Role::Orchestrator,
        }
    }
}

/// One message on the network.
#[derive(Debug, Clone, PartialEq, Eq, Hash)]
pub struct Message {
    pub kind: Kind,
    pub payment: Payment,
}

/// What one handling may do besides changing durable state: send messages and set timers.
pub struct Context<'a> {
    pub(crate) outbox: &'a mut Vec<Message>,
    pub(crate) timers: &'a mut BTreeSet<String>,
}

impl Context<'_> {
    pub fn send(&mut self, kind: Kind, payment: &Payment) {
        self.outbox.push(Message {
            kind,
            payment: payment.clone(),
        });
    }

    /// Arms the timer of a payment. A payment has one timer.
    pub fn arm(&mut self, payment: &str) {
        self.timers.insert(payment.to_string());
    }

    pub fn disarm(&mut self, payment: &str) {
        self.timers.remove(payment);
    }
}

pub trait Service {
    fn on_message(&mut self, message: &Message, ctx: &mut Context);

    /// The armed timer of a payment fired. It is no longer armed.
    fn on_timer(&mut self, _payment: &str, _ctx: &mut Context) {}

    /// The service crashed and restarted. Durable state is intact, timers are gone.
    fn on_restart(&mut self, _ctx: &mut Context) {}
}

/// The service that drives payments.
pub trait Coordinator: Service {
    /// The client asks to start a payment.
    fn on_start(&mut self, payment: &Payment, ctx: &mut Context);

    /// The name of the state of a started payment.
    fn state(&self, payment: &str) -> Option<String>;
}

/// Where the money of one payment is, as one service records it.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Position {
    /// Nothing is taken or kept.
    Nothing,
    /// Set aside, not yet final.
    Held,
    /// Captured from the payer, or credited to the merchant.
    Transferred,
}

/// Read access to the books of a service that holds money.
pub trait Ledger: Service {
    fn balances(&self) -> &Balances;

    /// Held amounts by account name.
    fn holds(&self) -> Balances {
        Balances::new()
    }

    fn position(&self, payment: &str) -> Position;
}
