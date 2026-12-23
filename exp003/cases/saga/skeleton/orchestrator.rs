//! Payment orchestrator: drives each payment.

use crate::sim::*;

#[derive(Debug, Clone, Default, PartialEq, Eq, Hash)]
pub struct Orchestrator {}

impl Coordinator for Orchestrator {
    fn on_start(&mut self, _payment: &Payment, _ctx: &mut Context) {}

    fn state(&self, _payment: &str) -> Option<String> {
        None
    }
}

impl Service for Orchestrator {
    fn on_message(&mut self, _message: &Message, _ctx: &mut Context) {}

    fn on_timer(&mut self, _payment: &str, _ctx: &mut Context) {}

    fn on_restart(&mut self, _ctx: &mut Context) {}
}
