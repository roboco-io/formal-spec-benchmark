//! Property checks over account balances.

use std::collections::{BTreeMap, BTreeSet};

use crate::Request;

pub type Balances = BTreeMap<String, i64>;

/// P1: no balance is negative.
pub fn p1_holds(balances: &Balances) -> bool {
    balances.values().all(|&b| b >= 0)
}

/// The end-of-run properties that are broken. A changed sum (P2) cannot match
/// any set of transfers, so it breaks P3 too.
pub fn final_violations(initial: &Balances, end: &Balances, requests: &[Request]) -> Vec<&'static str> {
    let mut broken = Vec::new();
    if initial.values().sum::<i64>() != end.values().sum::<i64>() {
        broken.push("P2");
    }
    let mut seen = BTreeSet::new();
    let distinct: Vec<&Request> = requests.iter().filter(|r| seen.insert(&r.key)).collect();
    let explained = (0..1u32 << distinct.len()).any(|set| {
        let mut balances = initial.clone();
        for (i, r) in distinct.iter().enumerate() {
            if set & (1 << i) != 0 {
                *balances.get_mut(&r.from).expect("known account") -= r.amount;
                *balances.get_mut(&r.to).expect("known account") += r.amount;
            }
        }
        balances == *end
    });
    if !explained {
        broken.push("P3");
    }
    broken
}
