//! Money transfer between two accounts, applied once per idempotency key.

use crate::store::{Expect, Op, Store};
use crate::{Outcome, Request};

/// Handles one transfer request.
pub fn transfer(store: &dyn Store, req: &Request) -> Outcome {
    let idem = format!("idem:{}", req.key);
    let source = format!("acct:{}", req.from);
    let dest = format!("acct:{}", req.to);
    loop {
        if store.get(&idem).is_some() {
            return Outcome::Applied;
        }
        let Some(from) = store.get(&source) else {
            return Outcome::Rejected;
        };
        if from.value < req.amount {
            return Outcome::Rejected;
        }
        if store.get(&dest).is_none() {
            return Outcome::Rejected;
        }
        let committed = store.commit(&[
            Op::Add {
                key: source.clone(),
                delta: -req.amount,
            },
            Op::Add {
                key: dest.clone(),
                delta: req.amount,
            },
            Op::Put {
                key: idem.clone(),
                value: 1,
                expect: Expect::Absent,
            },
        ]);
        if committed.is_ok() {
            return Outcome::Applied;
        }
    }
}
