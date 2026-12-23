//! Runs the three services over a network that the caller controls.

use std::collections::BTreeSet;

use crate::sim::{Context, Coordinator, Kind, Ledger, Message, Payment, Role};

/// The message that a `deliver`, `duplicate` or `drop` step selects.
#[derive(Debug, Clone, PartialEq, Eq, serde::Serialize, serde::Deserialize)]
pub struct Target {
    pub to: Role,
    #[serde(rename = "type")]
    pub kind: Kind,
    pub payment: String,
}

/// One action.
#[derive(Debug, Clone, PartialEq, Eq, serde::Serialize, serde::Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Step {
    Start(String),
    Deliver(Target),
    Duplicate(Target),
    Drop(Target),
    Timeout(String),
    Crash(Role),
}

/// The three services, the messages in flight and the armed timers.
#[derive(Debug, Clone, Hash)]
pub struct Engine<O, W, M> {
    orchestrator: O,
    wallet: W,
    merchant: M,
    payments: Vec<Payment>,
    started: BTreeSet<String>,
    /// In the order in which the messages were sent.
    network: Vec<Message>,
    timers: BTreeSet<String>,
}

impl<O: Coordinator, W: Ledger, M: Ledger> Engine<O, W, M> {
    pub fn new(orchestrator: O, wallet: W, merchant: M, payments: Vec<Payment>) -> Self {
        Engine {
            orchestrator,
            wallet,
            merchant,
            payments,
            started: BTreeSet::new(),
            network: Vec::new(),
            timers: BTreeSet::new(),
        }
    }

    /// Performs one step. Returns false, and changes nothing, if the step does not apply.
    pub fn apply(&mut self, step: &Step) -> bool {
        match step {
            Step::Start(id) => {
                let Some(payment) = self.payments.iter().find(|p| p.id == *id).cloned() else {
                    return false;
                };
                if !self.started.insert(id.clone()) {
                    return false;
                }
                self.orchestrator.on_start(
                    &payment,
                    &mut Context {
                        outbox: &mut self.network,
                        timers: &mut self.timers,
                    },
                );
                true
            }
            Step::Deliver(target) => match self.find(target) {
                Some(i) => {
                    let message = self.network.remove(i);
                    self.handle(&message);
                    true
                }
                None => false,
            },
            Step::Duplicate(target) => match self.find(target) {
                Some(i) => {
                    let message = self.network[i].clone();
                    self.handle(&message);
                    true
                }
                None => false,
            },
            Step::Drop(target) => self.find(target).map(|i| self.network.remove(i)).is_some(),
            Step::Timeout(id) => {
                if !self.timers.remove(id) {
                    return false;
                }
                self.orchestrator.on_timer(
                    id,
                    &mut Context {
                        outbox: &mut self.network,
                        timers: &mut self.timers,
                    },
                );
                true
            }
            Step::Crash(role) => {
                if *role == Role::Orchestrator {
                    self.timers.clear();
                }
                let ctx = &mut Context {
                    outbox: &mut self.network,
                    timers: &mut self.timers,
                };
                match role {
                    Role::Orchestrator => self.orchestrator.on_restart(ctx),
                    Role::Wallet => self.wallet.on_restart(ctx),
                    Role::Merchant => self.merchant.on_restart(ctx),
                }
                true
            }
        }
    }

    /// The index of the oldest message that the target selects.
    fn find(&self, target: &Target) -> Option<usize> {
        self.network
            .iter()
            .position(|m| m.kind == target.kind && m.kind.receiver() == target.to && m.payment.id == target.payment)
    }

    fn handle(&mut self, message: &Message) {
        let ctx = &mut Context {
            outbox: &mut self.network,
            timers: &mut self.timers,
        };
        match message.kind.receiver() {
            Role::Orchestrator => self.orchestrator.on_message(message, ctx),
            Role::Wallet => self.wallet.on_message(message, ctx),
            Role::Merchant => self.merchant.on_message(message, ctx),
        }
    }

    /// Delivers the oldest message or, with none in flight, fires the armed timer of the
    /// first payment. Returns false if there is nothing to do.
    pub fn advance(&mut self) -> bool {
        if !self.network.is_empty() {
            let message = self.network.remove(0);
            self.handle(&message);
            return true;
        }
        let next = self
            .payments
            .iter()
            .find(|p| self.timers.contains(&p.id))
            .map(|p| p.id.clone());
        match next {
            Some(id) => self.apply(&Step::Timeout(id)),
            None => false,
        }
    }

    /// No message is in flight and no timer is armed.
    pub fn is_quiet(&self) -> bool {
        self.network.is_empty() && self.timers.is_empty()
    }

    /// Advances until quiet, at most `limit` times. Returns whether it is quiet.
    pub fn run_until_quiet(&mut self, limit: usize) -> bool {
        for _ in 0..limit {
            if !self.advance() {
                break;
            }
        }
        self.is_quiet()
    }

    pub fn orchestrator(&self) -> &O {
        &self.orchestrator
    }

    pub fn wallet(&self) -> &W {
        &self.wallet
    }

    pub fn merchant(&self) -> &M {
        &self.merchant
    }

    pub fn payments(&self) -> &[Payment] {
        &self.payments
    }

    pub fn is_started(&self, payment: &str) -> bool {
        self.started.contains(payment)
    }

    pub fn in_flight(&self) -> &[Message] {
        &self.network
    }

    pub fn armed_timers(&self) -> &BTreeSet<String> {
        &self.timers
    }
}
