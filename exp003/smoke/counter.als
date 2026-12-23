open util/ordering[State]

sig State { n: Int }

fact trace {
  first.n = 0
  all s: State - last | s.next.n = (s.n < 3 implies plus[s.n, 1] else s.n)
}

// A counterexample means the counter reached 3.
assert Safe { all s: State | s.n < 3 }
check Safe for 5 but 4 Int
