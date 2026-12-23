//! Ground truth of the six variants. The searches are large; `Cargo.toml` optimises tests.

use std::collections::{BTreeMap, BTreeSet};
use std::hash::Hash;
use std::sync::OnceLock;

use saga::explore::{explore, scenario, steps, truth, Truth, BOUNDS};
use saga::{check, run, with_variant, Coordinator, Engine, Job, Ledger, Schedule};

const CORRECT: [&str; 2] = ["c0", "c1"];
const DEFECTS: [&str; 4] = ["s1", "s2", "s3", "s4"];

fn computed() -> &'static BTreeMap<String, Truth> {
    static TRUTH: OnceLock<BTreeMap<String, Truth>> = OnceLock::new();
    TRUTH.get_or_init(truth)
}

#[test]
fn c0_and_c1_have_no_violation_in_bounds() {
    for variant in CORRECT {
        let t = &computed()[variant];
        assert!(
            t.correct && t.witness.is_none(),
            "{variant}: {:?} {:?}",
            t.broken,
            t.witness
        );
        assert!(t.searches.iter().all(|s| s.states > 10_000), "{variant}");
    }
}

#[test]
fn each_defect_has_a_shortest_witness() {
    for variant in DEFECTS {
        let t = &computed()[variant];
        let witness = t.witness.as_ref().unwrap_or_else(|| panic!("{variant} has no witness"));
        let shorter = witness.steps.len() - 1;
        for (payments, _) in BOUNDS {
            let found = explore(variant, payments, shorter, true).unwrap();
            assert!(found.violation.is_none(), "{variant}: {:?}", found.violation);
        }
        assert_eq!(
            run(variant, witness).unwrap().violations,
            t.witness_properties,
            "{variant}"
        );
        assert_eq!(run(variant, witness).unwrap().skipped_steps, 0, "{variant}");
        for correct in CORRECT {
            assert!(
                run(correct, witness).unwrap().violations.is_empty(),
                "{variant} on {correct}"
            );
        }
    }
}

#[test]
fn defect_files_differ_from_c0_only_in_one_service_file() {
    let read = |variant: &str, file: &str| {
        let path = format!("{}/variants/{variant}/{file}.rs", env!("CARGO_MANIFEST_DIR"));
        std::fs::read(path).unwrap()
    };
    let expected = [
        ("c1", "orchestrator"),
        ("s1", "wallet"),
        ("s2", "orchestrator"),
        ("s3", "orchestrator"),
        ("s4", "wallet"),
    ];
    for (variant, changed) in expected {
        let differing: Vec<&str> = ["orchestrator", "wallet", "merchant"]
            .into_iter()
            .filter(|file| read(variant, file) != read("c0", file))
            .collect();
        assert_eq!(differing, [changed], "{variant}");
    }
}

#[test]
fn truth_json_matches_explorer() {
    let file = std::fs::read_to_string(concat!(env!("CARGO_MANIFEST_DIR"), "/../truth.json")).unwrap();
    let file: serde_json::Value = serde_json::from_str(&file).unwrap();
    assert_eq!(file, serde_json::to_value(computed()).unwrap());
}

/// Random schedules of 60 steps with three payments, far beyond the search bounds.
struct Walks(u64);

impl Job for Walks {
    type Out = BTreeSet<&'static str>;

    fn run<O, W, M>(self, root: Engine<O, W, M>) -> Self::Out
    where
        O: Coordinator + Clone + Hash,
        W: Ledger + Clone + Hash,
        M: Ledger + Clone + Hash,
    {
        let mut seed = self.0;
        let mut below = |n: usize| {
            seed = seed.wrapping_mul(6_364_136_223_846_793_005).wrapping_add(1);
            (seed >> 33) as usize % n
        };
        let total = check::total(&root);
        let mut broken = BTreeSet::new();
        for _ in 0..20_000 {
            let mut engine = root.clone();
            for _ in 0..1 + below(60) {
                let mut choices = steps(&engine);
                let step = choices.swap_remove(below(choices.len()));
                assert!(engine.apply(&step), "{step:?}");
                if !check::s4_holds(&engine) {
                    broken.insert("S4");
                }
            }
            check::drain(&mut engine, total, &mut broken);
        }
        broken
    }
}

#[test]
fn c0_and_c1_survive_random_long_schedules() {
    let Schedule {
        mut initial, payments, ..
    } = scenario(3);
    for balance in [60, 100] {
        initial.wallets.insert("alice".into(), balance);
        for variant in CORRECT {
            let broken = with_variant(variant, &initial, &payments, Walks(balance as u64)).unwrap();
            assert!(broken.is_empty(), "{variant} with {balance}: {broken:?}");
        }
    }
}
