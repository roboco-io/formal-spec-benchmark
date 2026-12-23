//! Versioned key-value store.

use std::collections::BTreeMap;
use std::sync::Mutex;

/// A stored value with its version.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Versioned {
    pub value: i64,
    pub version: u64,
}

/// The condition that one write in a commit carries.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Expect {
    Any,
    Absent,
    Version(u64),
}

/// One write in a commit. `Add` to an absent key starts from zero.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Op {
    Put { key: String, value: i64, expect: Expect },
    Add { key: String, delta: i64 },
}

/// A condition failed, so the commit changed nothing.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Conflict;

/// The two storage operations. Each call is atomic.
pub trait Store {
    /// Returns the current value of `key`.
    fn get(&self, key: &str) -> Option<Versioned>;

    /// Applies all of `ops` atomically or reports a conflict.
    fn commit(&self, ops: &[Op]) -> Result<(), Conflict>;
}

/// An in-memory store that can be shared between threads.
#[derive(Debug, Default)]
pub struct MemStore {
    data: Mutex<BTreeMap<String, Versioned>>,
}

impl Store for MemStore {
    fn get(&self, key: &str) -> Option<Versioned> {
        self.data.lock().unwrap().get(key).copied()
    }

    fn commit(&self, ops: &[Op]) -> Result<(), Conflict> {
        let mut data = self.data.lock().unwrap();
        let holds = ops.iter().all(|op| match op {
            Op::Put { key, expect, .. } => match expect {
                Expect::Any => true,
                Expect::Absent => !data.contains_key(key),
                Expect::Version(v) => data.get(key).is_some_and(|c| c.version == *v),
            },
            Op::Add { .. } => true,
        });
        if !holds {
            return Err(Conflict);
        }
        for op in ops {
            let (Op::Put { key, .. } | Op::Add { key, .. }) = op;
            let entry = data.entry(key.clone()).or_insert(Versioned { value: 0, version: 0 });
            match op {
                Op::Put { value, .. } => entry.value = *value,
                Op::Add { delta, .. } => entry.value += delta,
            }
            entry.version += 1;
        }
        Ok(())
    }
}
