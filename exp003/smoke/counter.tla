---- MODULE counter ----
EXTENDS Naturals
VARIABLE x
Init == x = 0
Next == \/ x < 3 /\ x' = x + 1
        \/ UNCHANGED x
Spec == Init /\ [][Next]_x
Safe == x < 3
====
