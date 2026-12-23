//! Transfer service cases: one correct service, defective variants, and a replayer.

pub mod check;
pub mod store;
pub mod v0;
pub mod v1;
pub mod v2;
pub mod v3;
pub mod v4;

pub use store::{Conflict, Expect, MemStore, Op, Store, Versioned};

/// One transfer request.
#[derive(Debug, Clone, serde::Deserialize)]
pub struct Request {
    pub id: String,
    pub key: String,
    pub from: String,
    pub to: String,
    pub amount: i64,
}

/// How a finished request ended.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Outcome {
    Applied,
    Rejected,
}

/// A service handles one request against the store.
pub type Service = fn(&dyn Store, &Request) -> Outcome;

const VARIANTS: &[(&str, Service)] = &[
    ("v0", v0::transfer),
    ("v1", v1::transfer),
    ("v2", v2::transfer),
    ("v3", v3::transfer),
    ("v4", v4::transfer),
];

const MAX_ACCOUNTS: usize = 4;
const MAX_REQUESTS: usize = 4;
const MAX_OPS: usize = 1000;
/// Bound on balances and amounts, so that no sum can overflow.
const MAX_VALUE: i64 = 1_000_000_000_000;

/// One entry of `steps`: a request id, or `{"crash": id}`.
#[derive(Debug, Clone, serde::Deserialize)]
#[serde(untagged)]
pub enum Step {
    Run(String),
    Crash { crash: String },
}

/// A schedule to replay, in the format of `requirements.md`.
#[derive(Debug, Clone, serde::Deserialize)]
pub struct Schedule {
    pub initial: std::collections::BTreeMap<String, i64>,
    pub requests: Vec<Request>,
    pub steps: Vec<Step>,
}

/// The result of one replay. `outcomes` values are `applied`, `rejected` or `crashed`.
#[derive(Debug, Clone, PartialEq, Eq, serde::Serialize)]
pub struct Report {
    pub violations: Vec<String>,
    pub balances: std::collections::BTreeMap<String, i64>,
    pub outcomes: std::collections::BTreeMap<String, String>,
}

/// Runs one variant against a schedule.
pub fn run(variant: &str, schedule: &Schedule) -> Result<Report, String> {
    let (_, service) = VARIANTS
        .iter()
        .find(|(name, _)| *name == variant)
        .ok_or_else(|| format!("unknown variant: {variant}"))?;
    validate(schedule).map_err(|reason| format!("invalid schedule: {reason}"))?;
    replay(*service, schedule)
}

fn validate(s: &Schedule) -> Result<(), String> {
    if s.initial.len() > MAX_ACCOUNTS {
        return Err(format!("at most {MAX_ACCOUNTS} accounts"));
    }
    if s.requests.len() > MAX_REQUESTS {
        return Err(format!("at most {MAX_REQUESTS} requests"));
    }
    if let Some((name, _)) = s.initial.iter().find(|(_, b)| !(0..=MAX_VALUE).contains(*b)) {
        return Err(format!("initial balance of {name} must be between 0 and {MAX_VALUE}"));
    }
    for (i, r) in s.requests.iter().enumerate() {
        if !(1..=MAX_VALUE).contains(&r.amount) {
            return Err(format!("{}: amount must be between 1 and {MAX_VALUE}", r.id));
        }
        if r.from == r.to {
            return Err(format!("{}: source and destination must differ", r.id));
        }
        if let Some(a) = [&r.from, &r.to].into_iter().find(|a| !s.initial.contains_key(*a)) {
            return Err(format!("{}: unknown account {a}", r.id));
        }
        for earlier in &s.requests[..i] {
            if earlier.id == r.id {
                return Err(format!("duplicate request id {}", r.id));
            }
            if earlier.key == r.key && (&earlier.from, &earlier.to, earlier.amount) != (&r.from, &r.to, r.amount) {
                return Err(format!("key {} is used for different transfers", r.key));
            }
        }
    }
    for step in &s.steps {
        let (Step::Run(id) | Step::Crash { crash: id }) = step;
        if !s.requests.iter().any(|r| r.id == *id) {
            return Err(format!("step names unknown request {id}"));
        }
    }
    Ok(())
}

/// Payload that unwinds the thread of a request that will not run again.
struct Crashed;

enum Event {
    /// The request is blocked before its next storage operation.
    Waiting,
    Finished(std::thread::Result<Outcome>),
}

/// The store that one request sees: each operation waits for a grant.
struct Gated<'a> {
    data: &'a MemStore,
    grant: std::sync::mpsc::Receiver<()>,
    events: std::sync::mpsc::Sender<Event>,
}

impl Gated<'_> {
    fn wait(&self) {
        // `resume_unwind` does not run the panic hook, so a crash prints nothing.
        if self.events.send(Event::Waiting).is_err() || self.grant.recv().is_err() {
            std::panic::resume_unwind(Box::new(Crashed));
        }
    }
}

impl Store for Gated<'_> {
    fn get(&self, key: &str) -> Option<Versioned> {
        self.wait();
        self.data.get(key)
    }

    fn commit(&self, ops: &[Op]) -> Result<(), Conflict> {
        self.wait();
        self.data.commit(ops)
    }
}

/// The scheduler's side of one request thread.
struct Task {
    /// `None` once the request has finished or crashed.
    grant: Option<std::sync::mpsc::Sender<()>>,
    events: std::sync::mpsc::Receiver<Event>,
    ops: usize,
    outcome: &'static str,
}

impl Task {
    /// Blocks until the request is waiting again or has ended.
    fn settle(&mut self, id: &str) -> Result<(), String> {
        match self.events.recv().map_err(|_| format!("request {id} was lost"))? {
            Event::Waiting => return Ok(()),
            Event::Finished(Ok(Outcome::Applied)) => self.outcome = "applied",
            Event::Finished(Ok(Outcome::Rejected)) => self.outcome = "rejected",
            Event::Finished(Err(payload)) if payload.is::<Crashed>() => self.outcome = "crashed",
            Event::Finished(Err(_)) => return Err(format!("request {id} panicked")),
        }
        self.grant = None;
        Ok(())
    }

    /// Lets the request perform one operation; does nothing if it has ended.
    fn step(&mut self, id: &str) -> Result<(), String> {
        let Some(grant) = &self.grant else { return Ok(()) };
        if self.ops == MAX_OPS {
            return Err(format!("request {id} exceeded {MAX_OPS} operations"));
        }
        self.ops += 1;
        grant.send(()).map_err(|_| format!("request {id} was lost"))?;
        self.settle(id)
    }

    fn crash(&mut self, id: &str) -> Result<(), String> {
        match self.grant.take() {
            Some(grant) => {
                drop(grant); // the closed channel unwinds the thread
                self.settle(id)
            }
            None => Ok(()),
        }
    }
}

/// Runs a validated schedule. Only one request thread runs at any moment.
fn replay(service: Service, schedule: &Schedule) -> Result<Report, String> {
    let data = MemStore::default();
    let setup: Vec<Op> = schedule
        .initial
        .iter()
        .map(|(name, &value)| Op::Put { key: format!("acct:{name}"), value, expect: Expect::Absent })
        .collect();
    data.commit(&setup).map_err(|_| "cannot set up the accounts".to_string())?;
    let balances = || -> check::Balances {
        schedule
            .initial
            .keys()
            .map(|name| (name.clone(), data.get(&format!("acct:{name}")).map_or(0, |v| v.value)))
            .collect()
    };

    std::thread::scope(|scope| {
        // Returning early drops the grant senders, which ends the blocked threads.
        let mut tasks = Vec::new();
        for request in &schedule.requests {
            let (grant, granted) = std::sync::mpsc::channel();
            let (events, received) = std::sync::mpsc::channel();
            let data = &data;
            scope.spawn(move || {
                let gated = Gated { data, grant: granted, events };
                let result = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| service(&gated, request)));
                // Fails only when the scheduler has already given up.
                let _ = gated.events.send(Event::Finished(result));
            });
            let mut task = Task { grant: Some(grant), events: received, ops: 0, outcome: "" };
            task.settle(&request.id)?;
            tasks.push(task);
        }

        let index = |id: &str| schedule.requests.iter().position(|r| r.id == id).expect("validated id");
        let mut negative = false;
        for step in &schedule.steps {
            match step {
                Step::Run(id) => tasks[index(id)].step(id)?,
                Step::Crash { crash } => tasks[index(crash)].crash(crash)?,
            }
            negative |= !check::p1_holds(&balances());
        }
        for (task, request) in tasks.iter_mut().zip(&schedule.requests) {
            while task.grant.is_some() {
                task.step(&request.id)?;
                negative |= !check::p1_holds(&balances());
            }
        }

        let end = balances();
        let mut violations = Vec::new();
        if negative {
            violations.push("P1".to_string());
        }
        violations.extend(check::final_violations(&schedule.initial, &end, &schedule.requests).into_iter().map(String::from));
        let outcomes = schedule
            .requests
            .iter()
            .zip(&tasks)
            .map(|(r, t)| (r.id.clone(), t.outcome.to_string()))
            .collect();
        Ok(Report { violations, balances: end, outcomes })
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn put(key: &str, value: i64, expect: Expect) -> Op {
        Op::Put { key: key.into(), value, expect }
    }

    fn one_transfer(steps: Vec<Step>) -> Schedule {
        Schedule {
            initial: [("A".to_string(), 100), ("B".to_string(), 0)].into(),
            requests: vec![Request { id: "r1".into(), key: "k1".into(), from: "A".into(), to: "B".into(), amount: 70 }],
            steps,
        }
    }

    #[test]
    fn store_checks_every_condition_before_writing() {
        let store = MemStore::default();
        store.commit(&[put("acct:A", 100, Expect::Absent), put("idem:k1", 1, Expect::Absent)]).unwrap();
        assert_eq!(store.get("acct:A"), Some(Versioned { value: 100, version: 1 }));
        assert_eq!(store.get("idem:k9"), None);
        assert_eq!(store.commit(&[put("acct:A", 30, Expect::Version(1))]), Ok(()));
        let both = [put("acct:A", 0, Expect::Version(2)), put("idem:k1", 1, Expect::Absent)];
        assert_eq!(store.commit(&both), Err(Conflict));
        assert_eq!(store.get("acct:A"), Some(Versioned { value: 30, version: 2 }));
    }

    #[test]
    fn run_accepts_a_schedule_built_in_code() {
        let report = run("v0", &one_transfer(vec![Step::Run("r1".into())])).unwrap();
        assert!(report.violations.is_empty());
        assert_eq!(report.outcomes["r1"], "applied");
        assert_eq!(run("v9", &one_transfer(vec![])), Err("unknown variant: v9".to_string()));
    }

    #[test]
    fn runaway_service_is_an_error() {
        fn spin(store: &dyn Store, _: &Request) -> Outcome {
            loop {
                store.get("acct:A");
            }
        }
        let error = replay(spin, &one_transfer(vec![])).unwrap_err();
        assert_eq!(error, "request r1 exceeded 1000 operations");
    }

    #[test]
    fn changed_sum_breaks_p2_and_p3() {
        fn debit_only(store: &dyn Store, _: &Request) -> Outcome {
            let _ = store.commit(&[Op::Add { key: "acct:A".into(), delta: -70 }]);
            Outcome::Applied
        }
        assert_eq!(replay(debit_only, &one_transfer(vec![])).unwrap().violations, ["P2", "P3"]);
    }

    #[test]
    fn negative_balance_is_reported_even_if_it_is_repaired() {
        fn dip(store: &dyn Store, _: &Request) -> Outcome {
            for delta in [-200, 200] {
                let _ = store.commit(&[Op::Add { key: "acct:A".into(), delta }]);
            }
            Outcome::Applied
        }
        assert_eq!(replay(dip, &one_transfer(vec![])).unwrap().violations, ["P1"]);
    }
}
