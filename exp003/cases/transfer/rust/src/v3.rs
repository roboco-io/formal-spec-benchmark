//! Money transfer between two accounts, applied once per idempotency key.

use crate::store::{Expect, Op, Store};
use crate::{Outcome, Request};

/// Handles one transfer request.
pub fn transfer(store: &dyn Store, req: &Request) -> Outcome {
    let idem = format!("idem:{}", req.key);
    let source = format!("acct:{}", req.from);
    let dest = format!("acct:{}", req.to);
    let mut to = loop {
        if store.get(&idem).is_some() {
            return Outcome::Applied;
        }
        let Some(from) = store.get(&source) else {
            return Outcome::Rejected;
        };
        if from.value < req.amount {
            return Outcome::Rejected;
        }
        let Some(to) = store.get(&dest) else {
            return Outcome::Rejected;
        };
        let committed = store.commit(&[
            Op::Put {
                key: source.clone(),
                value: from.value - req.amount,
                expect: Expect::Version(from.version),
            },
            Op::Put {
                key: idem.clone(),
                value: 1,
                expect: Expect::Absent,
            },
        ]);
        if committed.is_ok() {
            break to;
        }
    };
    loop {
        let committed = store.commit(&[Op::Put {
            key: dest.clone(),
            value: to.value + req.amount,
            expect: Expect::Version(to.version),
        }]);
        if committed.is_ok() {
            return Outcome::Applied;
        }
        to = store.get(&dest).expect("accounts are never removed");
    }
}
