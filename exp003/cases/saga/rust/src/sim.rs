//! Payments, messages and the interface that each service implements.
//!
//! A service handles one message, one timer or one restart at a time. Such a handling is
//! atomic.
//!
//! A service type is `Clone` and `Hash`, and its fields are its whole durable state: two
//! values with equal fields behave the same. Keep nothing outside them (no statics, thread
//! locals or shared cells) and use no clock and no randomness.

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
    /// Puts one message on the network. Its receiver is `kind.receiver()`.
    pub fn send(&mut self, kind: Kind, payment: &Payment) {
        self.outbox.push(Message {
            kind,
            payment: payment.clone(),
        });
    }

    /// Arms the timer of a payment. A payment has one timer, so arming an armed timer changes
    /// nothing. A timer that fires is passed to the orchestrator's `on_timer`; a crash of the
    /// orchestrator disarms all timers.
    pub fn arm(&mut self, payment: &str) {
        self.timers.insert(payment.to_string());
    }

    /// Disarms the timer of a payment. It changes nothing if the timer is not armed.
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

    /// `Some` for every payment whose `on_start` has been handled, finished or not, and `None`
    /// for any other payment. The string is a name of the payment's current state.
    fn state(&self, payment: &str) -> Option<String>;
}

/// Where the money of one payment is, on the side of one service. Each service answers for
/// its own books only.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Position {
    /// The service has none of this payment's money. Wallet: no hold and nothing captured.
    /// Merchant: no credit from this payment is part of the balance.
    Nothing,
    /// Wallet only: the amount is in a hold, neither available nor captured.
    Held,
    /// Wallet: the amount is captured. Merchant: the amount is credited and part of the balance.
    Transferred,
}

/// Read access to the books of a service that holds money. The three answers describe the
/// same books and agree with each other.
pub trait Ledger: Service {
    /// Wallet: the available balance of each payer, without held and captured amounts.
    /// Merchant: the balance of each merchant. Every account given to `new` is listed.
    fn balances(&self) -> &Balances;

    /// Wallet: the sum of the amounts that are in a hold now, by payer; a payer without a hold
    /// may be left out. Merchant: empty.
    fn holds(&self) -> Balances {
        Balances::new()
    }

    /// The position of one payment, by payment id. `Nothing` for an unknown payment.
    fn position(&self, payment: &str) -> Position;
}
