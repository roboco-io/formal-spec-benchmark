---- MODULE Account ----
EXTENDS Naturals
CONSTANT Bug, Full
VARIABLES count, identified, change, activity
vars == <<count, identified, change, activity>>
Init == /\ count \in 1..2
        /\ identified \in BOOLEAN
        /\ change \in BOOLEAN
        /\ activity \in BOOLEAN
Next == UNCHANGED vars
Status == IF Bug = 2 /\ ~identified THEN 2
          ELSE IF count > (IF Bug = 1 THEN 0 ELSE 1) THEN 1
          ELSE IF ~identified THEN 2
          ELSE IF change /\ activity /\ Bug # 3 THEN 3
          ELSE 0
Eligible == count = 1 /\ identified /\ ~(change /\ activity)
Safe == Status = 0 => Eligible
Correct == /\ (Status = 1) <=> (count = 2)
           /\ (Status = 2) <=> (count = 1 /\ ~identified)
           /\ (Status = 3) <=> (count = 1 /\ identified /\ change /\ activity)
           /\ (Status = 0) <=> Eligible
Check == IF Full THEN Correct ELSE Safe
====
