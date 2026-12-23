//! Payment orchestrator: reserves the amount, credits the merchant, then captures the hold.

use crate::sim::*;

/// Progress of one payment. `Done`, `Failed`, `Cancelled` and `Inconsistent` are final.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum State {
    Reserving,
    Crediting,
    Capturing,
    Voiding,
    Cancelling,
    Done,
    Failed,
    Cancelled,
    /// The payment needs manual repair.
    Inconsistent,
}

impl State {
    /// The command whose reply this state waits for. Final states have none.
    fn command(self) -> Option<Kind> {
        match self {
            State::Reserving => Some(Kind::Reserve),
            State::Crediting => Some(Kind::Credit),
            State::Capturing => Some(Kind::Capture),
            State::Voiding => Some(Kind::Void),
            State::Cancelling => Some(Kind::Cancel),
            State::Done | State::Failed | State::Cancelled | State::Inconsistent => None,
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Hash)]
struct Entry {
    payment: Payment,
    state: State,
}

#[derive(Debug, Clone, Default, PartialEq, Eq, Hash)]
pub struct Orchestrator {
    payments: Records<Entry>,
}

impl Orchestrator {
    /// Records the new state, then sends its command and arms the timer.
    fn advance(&mut self, payment: &Payment, state: State, ctx: &mut Context) {
        self.payments.insert(
            payment.id.clone(),
            Entry {
                payment: payment.clone(),
                state,
            },
        );
        match state.command() {
            Some(command) => {
                ctx.send(command, payment);
                ctx.arm(&payment.id);
            }
            None => ctx.disarm(&payment.id),
        }
    }
}

impl Coordinator for Orchestrator {
    fn on_start(&mut self, payment: &Payment, ctx: &mut Context) {
        if !self.payments.contains_key(&payment.id) {
            self.advance(payment, State::Reserving, ctx);
        }
    }

    fn state(&self, payment: &str) -> Option<String> {
        self.payments.get(payment).map(|entry| format!("{:?}", entry.state))
    }
}

impl Service for Orchestrator {
    fn on_message(&mut self, message: &Message, ctx: &mut Context) {
        let Some(entry) = self.payments.get(&message.payment.id) else {
            return;
        };
        let next = match (entry.state, message.kind) {
            (State::Reserving, Kind::Reserved) => State::Crediting,
            (State::Reserving, Kind::ReserveRejected) => State::Failed,
            (State::Crediting, Kind::Credited) => State::Capturing,
            (State::Crediting, Kind::CreditRejected) => State::Cancelling,
            (State::Capturing, Kind::Captured) => State::Done,
            (State::Voiding, Kind::Voided) => State::Cancelling,
            (State::Cancelling, Kind::Cancelled) => State::Cancelled,
            (State::Cancelling, Kind::CancelRejected) => State::Inconsistent,
            // A late or repeated reply.
            _ => return,
        };
        let payment = entry.payment.clone();
        self.advance(&payment, next, ctx);
    }

    fn on_timer(&mut self, payment: &str, ctx: &mut Context) {
        let Some(entry) = self.payments.get(payment) else {
            return;
        };
        let next = match entry.state {
            State::Reserving => State::Cancelling,
            State::Crediting => State::Voiding,
            // These steps are retried until the reply arrives.
            State::Capturing | State::Voiding | State::Cancelling => entry.state,
            State::Done | State::Failed | State::Cancelled | State::Inconsistent => return,
        };
        let payment = entry.payment.clone();
        self.advance(&payment, next, ctx);
    }

    fn on_restart(&mut self, ctx: &mut Context) {
        let open: Vec<Entry> = self
            .payments
            .values()
            .filter(|e| e.state.command().is_some())
            .cloned()
            .collect();
        for entry in open {
            let next = match entry.state {
                State::Reserving => State::Cancelling,
                State::Crediting | State::Capturing => State::Voiding,
                state => state,
            };
            self.advance(&entry.payment, next, ctx);
        }
    }
}
