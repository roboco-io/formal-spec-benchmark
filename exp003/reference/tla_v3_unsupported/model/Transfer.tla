------------------------------ MODULE Transfer ------------------------------
(* Too coarse on purpose: steps 4 and 5 of design/v3.md are merged into one commit. *)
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

ReadDest(r) ==    \* step 3
    /\ pc[r] = "dst"
    /\ seenB' = [seenB EXCEPT ![r] = balB]
    /\ seenVerB' = [seenVerB EXCEPT ![r] = verB]
    /\ Goto(r, "debit")
    /\ UNCHANGED <<balA, balB, verA, verB, used, seenA, seenVerA>>

Transfer(r) ==    \* debit and credit as ONE atomic commit (not what the design does)
    /\ pc[r] = "debit"
    /\ IF verA = seenVerA[r] /\ verB = seenVerB[r] /\ Keys[r] \notin used
       THEN /\ balA' = seenA[r] - Amount
            /\ balB' = seenB[r] + Amount
            /\ verA' = verA + 1
            /\ verB' = verB + 1
            /\ used' = used \cup {Keys[r]}
            /\ Goto(r, "done")
       ELSE /\ Goto(r, "idem")
            /\ UNCHANGED <<balA, balB, verA, verB, used>>
    /\ UNCHANGED <<seenA, seenVerA, seenB, seenVerB>>

Crash(r) ==
    /\ pc[r] \notin {"done", "crashed"}
    /\ Goto(r, "crashed")
    /\ UNCHANGED <<balA, balB, verA, verB, used, seenA, seenVerA, seenB, seenVerB>>

Next == \E r \in Requests :
    ReadIdem(r) \/ ReadSource(r) \/ ReadDest(r) \/ Transfer(r) \/ Crash(r)

Spec == Init /\ [][Next]_vars

(* P2: once every request has finished or crashed, the sum is the initial sum. *)
Conservation == (\A r \in Requests : pc[r] \in {"done", "crashed"}) => balA + balB = 100

=============================================================================
