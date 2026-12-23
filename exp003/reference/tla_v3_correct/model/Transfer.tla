------------------------------ MODULE Transfer ------------------------------
(* Protocol of design/v3.md: one action per numbered storage step, plus crashes. *)
EXTENDS Integers

Requests == {"r1", "r2"}
Amount == 70
Keys == [r \in Requests |-> "k1"]    \* the same request sent twice

VARIABLES balA, balB, verA, verB, used, pc, seenA, seenVerA, seenB, seenVerB

vars == <<balA, balB, verA, verB, used, pc, seenA, seenVerA, seenB, seenVerB>>

Init ==
    /\ balA = 100 /\ balB = 0 /\ verA = 1 /\ verB = 1
    /\ used = {}
    /\ pc = [r \in Requests |-> "idem"]
    /\ seenA = [r \in Requests |-> 0] /\ seenVerA = [r \in Requests |-> 0]
    /\ seenB = [r \in Requests |-> 0] /\ seenVerB = [r \in Requests |-> 0]

Goto(r, label) == pc' = [pc EXCEPT ![r] = label]

ReadIdem(r) ==    \* step 1
    /\ pc[r] = "idem"
    /\ Goto(r, IF Keys[r] \in used THEN "done" ELSE "src")
    /\ UNCHANGED <<balA, balB, verA, verB, used, seenA, seenVerA, seenB, seenVerB>>

ReadSource(r) ==    \* step 2
    /\ pc[r] = "src"
    /\ seenA' = [seenA EXCEPT ![r] = balA]
    /\ seenVerA' = [seenVerA EXCEPT ![r] = verA]
    /\ Goto(r, IF balA < Amount THEN "done" ELSE "dst")
    /\ UNCHANGED <<balA, balB, verA, verB, used, seenB, seenVerB>>

ReadDest(r) ==    \* step 3, also repeated after a conflict in step 5
    /\ pc[r] \in {"dst", "redst"}
    /\ seenB' = [seenB EXCEPT ![r] = balB]
    /\ seenVerB' = [seenVerB EXCEPT ![r] = verB]
    /\ Goto(r, IF pc[r] = "dst" THEN "debit" ELSE "credit")
    /\ UNCHANGED <<balA, balB, verA, verB, used, seenA, seenVerA>>

Debit(r) ==    \* step 4
    /\ pc[r] = "debit"
    /\ IF verA = seenVerA[r] /\ Keys[r] \notin used
       THEN /\ balA' = seenA[r] - Amount
            /\ verA' = verA + 1
            /\ used' = used \cup {Keys[r]}
            /\ Goto(r, "credit")
       ELSE /\ Goto(r, "idem")
            /\ UNCHANGED <<balA, verA, used>>
    /\ UNCHANGED <<balB, verB, seenA, seenVerA, seenB, seenVerB>>

Credit(r) ==    \* step 5
    /\ pc[r] = "credit"
    /\ IF verB = seenVerB[r]
       THEN /\ balB' = seenB[r] + Amount
            /\ verB' = verB + 1
            /\ Goto(r, "done")
       ELSE /\ Goto(r, "redst")
            /\ UNCHANGED <<balB, verB>>
    /\ UNCHANGED <<balA, verA, used, seenA, seenVerA, seenB, seenVerB>>

Crash(r) ==
    /\ pc[r] \notin {"done", "crashed"}
    /\ Goto(r, "crashed")
    /\ UNCHANGED <<balA, balB, verA, verB, used, seenA, seenVerA, seenB, seenVerB>>

Next == \E r \in Requests :
    ReadIdem(r) \/ ReadSource(r) \/ ReadDest(r) \/ Debit(r) \/ Credit(r) \/ Crash(r)

Spec == Init /\ [][Next]_vars

(* P2: once every request has finished or crashed, the sum is the initial sum. *)
Conservation == (\A r \in Requests : pc[r] \in {"done", "crashed"}) => balA + balB = 100

=============================================================================
