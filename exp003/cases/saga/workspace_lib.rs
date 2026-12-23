//! Payment saga: the three services and the engine that delivers their messages.

pub mod engine;
pub mod merchant;
pub mod orchestrator;
pub mod sim;
pub mod wallet;

pub use engine::{Engine, Step, Target};
pub use sim::{Balances, Coordinator, Kind, Ledger, Payment, Position, Role, Service};

/// The engine with the three services of this system.
pub type Saga = Engine<orchestrator::Orchestrator, wallet::Wallet, merchant::Merchant>;

/// A fresh system: nothing started, no message in flight.
pub fn engine(wallets: Balances, merchants: Balances, payments: Vec<Payment>) -> Saga {
    Engine::new(
        orchestrator::Orchestrator::default(),
        wallet::Wallet::new(wallets),
        merchant::Merchant::new(merchants),
        payments,
    )
}
