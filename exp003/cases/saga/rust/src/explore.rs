//! Breadth-first search over schedule steps. A state is checked by draining a copy of it,
//! so the first violation that the search meets has a shortest schedule.

use std::collections::hash_map::DefaultHasher;
use std::collections::{BTreeMap, BTreeSet, HashSet};
use std::hash::{Hash, Hasher};

use crate::{check, with_variant, Coordinator, Engine, Initial, Job, Ledger, Payment, Role, Schedule, Step, Target};

/// The bounds that the ground truth uses, as (payments, depth). The state count grows by a
/// factor of 4 to 8 per step, mostly through duplicated messages.
pub const BOUNDS: [(usize, usize); 2] = [(1, 10), (2, 8)];

#[derive(Debug, Clone, PartialEq, Eq, serde::Serialize, serde::Deserialize)]
pub struct Witness {
    pub properties: Vec<String>,
    pub steps: Vec<Step>,
}

#[derive(Debug, Clone, serde::Serialize)]
pub struct Exploration {
    pub states: usize,
    /// The first, and therefore a shortest, violation.
    pub violation: Option<Witness>,
    /// The search stopped at the state cap.
    #[serde(skip)]
    pub capped: bool,
    /// Every property broken in some visited state.
    #[serde(skip)]
    pub broken: BTreeSet<&'static str>,
}

/// One payer with 60, one merchant and `payments` payments of 40, without steps.
pub fn scenario(payments: usize) -> Schedule {
    Schedule {
        initial: Initial {
            wallets: [("alice".into(), 60)].into(),
            merchants: [("shop".into(), 0)].into(),
        },
        payments: (1..=payments)
            .map(|i| Payment {
                id: format!("p{i}"),
                payer: "alice".into(),
                merchant: "shop".into(),
                amount: 40,
            })
            .collect(),
        steps: Vec::new(),
    }
}

/// Explores all schedules of up to `depth` steps. With `stop_at_first`, returns at the
/// first violation.
pub fn explore(variant: &str, payments: usize, depth: usize, stop_at_first: bool) -> Result<Exploration, String> {
    let scenario = scenario(payments);
    let search = Search {
        depth,
        stop_at_first,
        cap: usize::MAX,
    };
    with_variant(variant, &scenario.initial, &scenario.payments, search)
}

/// One search as a `Job`. `cap` bounds the number of states.
pub struct Search {
    pub depth: usize,
    pub stop_at_first: bool,
    pub cap: usize,
}

/// Every step that applies to the engine, in a fixed order.
pub fn steps<O: Coordinator, W: Ledger, M: Ledger>(engine: &Engine<O, W, M>) -> Vec<Step> {
    let mut steps: Vec<Step> = engine
        .payments()
        .iter()
        .filter(|p| !engine.is_started(&p.id))
        .map(|p| Step::Start(p.id.clone()))
        .collect();
    let mut targets: Vec<Target> = Vec::new();
    for m in engine.in_flight() {
        let target = Target {
            to: m.kind.receiver(),
            kind: m.kind,
            payment: m.payment.id.clone(),
        };
        if !targets.contains(&target) {
            targets.push(target);
        }
    }
    for target in targets {
        steps.push(Step::Deliver(target.clone()));
        steps.push(Step::Duplicate(target.clone()));
        steps.push(Step::Drop(target));
    }
    steps.extend(engine.armed_timers().iter().cloned().map(Step::Timeout));
    steps.extend([Role::Orchestrator, Role::Wallet, Role::Merchant].map(Step::Crash));
    steps
}

fn fingerprint(state: &impl Hash) -> u64 {
    let mut hasher = DefaultHasher::new();
    state.hash(&mut hasher);
    hasher.finish()
}

impl Job for Search {
    type Out = Exploration;

    fn run<O, W, M>(self, root: Engine<O, W, M>) -> Exploration
    where
        O: Coordinator + Clone + Hash,
        W: Ledger + Clone + Hash,
        M: Ledger + Clone + Hash,
    {
        let initial_total = check::total(&root);
        let mut visited = HashSet::from([fingerprint(&root)]);
        // How each state was first reached: the previous entry and the step. 0 is the root.
        let mut trail: Vec<(usize, Option<Step>)> = vec![(0, None)];
        let mut frontier = vec![(root, 0)];
        let mut found = Exploration {
            states: 1,
            violation: None,
            capped: false,
            broken: BTreeSet::new(),
        };

        for level in 1..=self.depth {
            let mut next = Vec::new();
            for (engine, at) in frontier {
                for step in steps(&engine) {
                    let mut child = engine.clone();
                    child.apply(&step);
                    if !visited.insert(fingerprint(&child)) {
                        continue;
                    }
                    found.states += 1;
                    let mut broken = BTreeSet::new();
                    if !check::s4_holds(&child) {
                        broken.insert("S4");
                    }
                    check::drain(&mut child.clone(), initial_total, &mut broken);
                    if !broken.is_empty() && found.violation.is_none() {
                        let mut path = vec![step.clone()];
                        let mut i = at;
                        while let (previous, Some(step)) = &trail[i] {
                            path.push(step.clone());
                            i = *previous;
                        }
                        path.reverse();
                        let properties = broken.iter().map(|p| p.to_string()).collect();
                        found.violation = Some(Witness {
                            properties,
                            steps: path,
                        });
                        if self.stop_at_first {
                            found.broken = broken;
                            return found;
                        }
                    }
                    found.broken.extend(broken);
                    if found.states >= self.cap {
                        found.capped = true;
                        return found;
                    }
                    if level < self.depth {
                        trail.push((at, Some(step)));
                        next.push((child, trail.len() - 1));
                    }
                }
            }
            frontier = next;
        }
        found
    }
}

/// The ground truth of one variant.
#[derive(Debug, Clone, serde::Serialize)]
pub struct Truth {
    pub correct: bool,
    /// Every property broken within the bounds.
    pub broken: Vec<String>,
    pub witness_length: Option<usize>,
    /// The shortest witness over all bounds, with the schedule that it applies to.
    pub witness: Option<Schedule>,
    pub witness_properties: Vec<String>,
    pub searches: Vec<SearchRecord>,
}

#[derive(Debug, Clone, serde::Serialize)]
pub struct SearchRecord {
    pub payments: usize,
    pub depth: usize,
    pub states: usize,
}

/// Explores every variant over all of `BOUNDS`.
pub fn truth() -> BTreeMap<String, Truth> {
    crate::VARIANTS
        .iter()
        .map(|&variant| {
            let mut broken = BTreeSet::new();
            let mut best: Option<(Schedule, Vec<String>)> = None;
            let mut searches = Vec::new();
            for (payments, depth) in BOUNDS {
                let found = explore(variant, payments, depth, false).expect("known variant");
                searches.push(SearchRecord {
                    payments,
                    depth,
                    states: found.states,
                });
                broken.extend(found.broken);
                if let Some(w) = found.violation {
                    if best.as_ref().is_none_or(|(s, _)| w.steps.len() < s.steps.len()) {
                        best = Some((
                            Schedule {
                                steps: w.steps,
                                ..scenario(payments)
                            },
                            w.properties,
                        ));
                    }
                }
            }
            let (witness, witness_properties) = best.map(|(s, p)| (Some(s), p)).unwrap_or_default();
            let truth = Truth {
                correct: broken.is_empty(),
                broken: broken.into_iter().map(String::from).collect(),
                witness_length: witness.as_ref().map(|s| s.steps.len()),
                witness,
                witness_properties,
                searches,
            };
            (variant.to_string(), truth)
        })
        .collect()
}
