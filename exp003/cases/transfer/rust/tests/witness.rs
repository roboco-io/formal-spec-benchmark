//! Each service against its minimal witness and against seeded random schedules.

use transfer::{run, Request, Schedule, Step};

const ALL: [&str; 5] = ["v0", "v1", "v2", "v3", "v4"];

fn request(id: &str, key: &str, from: &str, to: &str, amount: i64) -> Request {
    Request { id: id.into(), key: key.into(), from: from.into(), to: to.into(), amount }
}

/// `"r1 r2 !r1"` grants r1, grants r2, then crashes r1.
fn schedule(initial: &[(&str, i64)], requests: Vec<Request>, steps: &str) -> Schedule {
    Schedule {
        initial: initial.iter().map(|&(name, balance)| (name.to_string(), balance)).collect(),
        requests,
        steps: steps
            .split_whitespace()
            .map(|s| match s.strip_prefix('!') {
                Some(id) => Step::Crash { crash: id.into() },
                None => Step::Run(s.into()),
            })
            .collect(),
    }
}

fn violations(variant: &str, schedule: &Schedule) -> Vec<String> {
    run(variant, schedule).unwrap().violations
}

/// The witness breaks exactly `expected` on `variant` and nothing on v0.
fn witness(variant: &str, schedule: Schedule, expected: &[&str]) {
    assert_eq!(violations(variant, &schedule), expected);
    assert!(violations("v0", &schedule).is_empty());
}

/// Both requests do their three reads, then each commits once.
const BOTH_READ_FIRST: &str = "r1 r1 r1 r2 r2 r2 r1 r2";

#[test]
fn witness_v1_breaks_p1() {
    let requests = vec![request("r1", "k1", "A", "B", 70), request("r2", "k2", "A", "B", 70)];
    witness("v1", schedule(&[("A", 100), ("B", 0)], requests, BOTH_READ_FIRST), &["P1"]);
}

#[test]
fn witness_v2_breaks_p3() {
    let requests = vec![request("r1", "k1", "A", "B", 30), request("r2", "k1", "A", "B", 30)];
    let s = schedule(&[("A", 100), ("B", 0)], requests, BOTH_READ_FIRST);
    assert_eq!(run("v2", &s).unwrap().balances["A"], 40);
    witness("v2", s, &["P3"]);
}

#[test]
fn witness_v3_breaks_p2() {
    let requests = vec![request("r1", "k1", "A", "B", 70)];
    witness("v3", schedule(&[("A", 100), ("B", 0)], requests, "r1 r1 r1 r1 !r1"), &["P2", "P3"]);
}

#[test]
fn witness_v4_breaks_p2() {
    let requests = vec![request("r1", "k1", "A", "C", 70), request("r2", "k2", "B", "C", 60)];
    let initial = [("A", 100), ("B", 100), ("C", 0)];
    witness("v4", schedule(&initial, requests, BOTH_READ_FIRST), &["P2", "P3"]);
}

/// SplitMix64, so that a seed always gives the same schedule.
struct Rng(u64);

impl Rng {
    fn below(&mut self, n: u64) -> u64 {
        self.0 = self.0.wrapping_add(0x9E37_79B9_7F4A_7C15);
        let mut z = self.0;
        z = (z ^ (z >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
        z = (z ^ (z >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
        (z ^ (z >> 31)) % n
    }
}

#[derive(Clone, Copy)]
struct Shape {
    interleaving: bool,
    duplicates: bool,
    crashes: bool,
}

const ANY: Shape = Shape { interleaving: true, duplicates: true, crashes: true };

/// 2-3 accounts, 2-4 requests; a duplicate repeats an earlier transfer and its key.
fn random_schedule(seed: u64, shape: Shape) -> Schedule {
    let mut rng = Rng(seed);
    let names = &["A", "B", "C"][..2 + rng.below(2) as usize];
    let initial: Vec<(&str, i64)> = names.iter().map(|&n| (n, rng.below(151) as i64)).collect();
    let mut requests: Vec<Request> = Vec::new();
    for i in 0..2 + rng.below(3) {
        let id = format!("r{i}");
        if shape.duplicates && i > 0 && rng.below(3) == 0 {
            let mut again = requests[rng.below(i) as usize].clone();
            again.id = id;
            requests.push(again);
            continue;
        }
        let from = rng.below(names.len() as u64) as usize;
        let to = (from + 1 + rng.below(names.len() as u64 - 1) as usize) % names.len();
        requests.push(request(&id, &format!("k{i}"), names[from], names[to], 1 + rng.below(100) as i64));
    }
    let mut s = schedule(&initial, requests, "");
    if shape.interleaving {
        for _ in 0..rng.below(30) {
            let id = s.requests[rng.below(s.requests.len() as u64) as usize].id.clone();
            let crash = shape.crashes && rng.below(12) == 0;
            s.steps.push(if crash { Step::Crash { crash: id } } else { Step::Run(id) });
        }
    }
    s
}

/// The first seed below `count` whose schedule breaks a property.
fn first_failure(variant: &str, count: u64, shape: Shape) -> Option<(u64, Vec<String>)> {
    (0..count).find_map(|seed| {
        let found = violations(variant, &random_schedule(seed, shape));
        (!found.is_empty()).then_some((seed, found))
    })
}

#[test]
fn v0_survives_random_schedules() {
    assert_eq!(first_failure("v0", 20_000, ANY), None);
}

#[test]
fn each_defect_needs_its_trigger() {
    assert_eq!(first_failure("v3", 5_000, Shape { crashes: false, ..ANY }), None);
    assert_eq!(first_failure("v2", 5_000, Shape { duplicates: false, ..ANY }), None);
    // The same generator does reach each defect when nothing is switched off.
    for variant in &ALL[1..] {
        assert!(first_failure(variant, 5_000, ANY).is_some(), "{variant}");
    }
}

#[test]
fn each_variant_is_clean_when_sequential() {
    // Retries of a key count: a sequential run may repeat a request.
    let shape = Shape { interleaving: false, duplicates: true, crashes: false };
    for variant in ALL {
        assert_eq!(first_failure(variant, 2_000, shape), None, "{variant}");
    }
}

/// A second defect in a variant would show up as a property outside its row.
#[test]
fn each_variant_breaks_only_its_properties() {
    let expected: [(&str, &[&str]); 4] =
        [("v1", &["P1"]), ("v2", &["P3"]), ("v3", &["P2", "P3"]), ("v4", &["P2", "P3"])];
    for (variant, properties) in expected {
        let found: std::collections::BTreeSet<String> =
            (0..5_000).flat_map(|seed| violations(variant, &random_schedule(seed, ANY))).collect();
        assert_eq!(found.iter().map(String::as_str).collect::<Vec<_>>(), properties, "{variant}");
    }
}
