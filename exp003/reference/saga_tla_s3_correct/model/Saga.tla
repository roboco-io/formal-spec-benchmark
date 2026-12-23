---- MODULE Saga ----
\* The saga protocol as variant s3 runs it, for one payment of 40 out of a balance of 60.
\* The network is a set of message types: each delivery either consumes the message or
\* leaves it in flight (redelivery). The timer is armed exactly in the non-final states.
EXTENDS Naturals

VARIABLES orch,      \* orchestrator state of the payment
          wallet,    \* wallet record
          merchant,  \* merchant record
          msgs       \* message types in flight

vars == <<orch, wallet, merchant, msgs>>

Amount == 40
Final == {"Done", "Failed", "Cancelled", "Inconsistent"}
Open == {"Reserving", "Crediting", "Capturing", "Voiding", "Cancelling"}

Command == [Reserving |-> "Reserve", Crediting |-> "Credit", Capturing |-> "Capture",
            Voiding |-> "Void", Cancelling |-> "Cancel"]

Init == orch = "none" /\ wallet = "none" /\ merchant = "none" /\ msgs = {}

Start ==
    /\ orch = "none"
    /\ orch' = "Reserving"
    /\ msgs' = msgs \cup {"Reserve"}
    /\ UNCHANGED <<wallet, merchant>>

\* A state change of the orchestrator, followed by the command of the new state.
Advance(next, rest) ==
    /\ orch' = next
    /\ msgs' = IF next \in Open THEN rest \cup {Command[next]} ELSE rest

\* <<required state, reply, new state>>
Replies == {<<"Reserving", "Reserved", "Crediting">>,
            <<"Reserving", "ReserveRejected", "Failed">>,
            <<"Crediting", "Credited", "Capturing">>,
            <<"Crediting", "CreditRejected", "Cancelling">>,
            <<"Capturing", "Captured", "Done">>,
            <<"Voiding", "Voided", "Cancelling">>,
            <<"Cancelling", "Cancelled", "Cancelled">>,
            <<"Cancelling", "CancelRejected", "Inconsistent">>}

ReplyTypes == {r[2] : r \in Replies}

OrchestratorReceives(m, rest) ==
    /\ m \in ReplyTypes
    /\ IF \E r \in Replies : r[1] = orch /\ r[2] = m
       THEN Advance((CHOOSE r \in Replies : r[1] = orch /\ r[2] = m)[3], rest)
       ELSE orch' = orch /\ msgs' = rest
    /\ UNCHANGED <<wallet, merchant>>

Answer(record, reply, rest) ==
    /\ wallet' = record
    /\ msgs' = rest \cup reply
    /\ UNCHANGED <<orch, merchant>>

WalletReceives(m, rest) ==
    \/ /\ m = "Reserve"
       /\ CASE wallet = "none" -> Answer("Held", {"Reserved"}, rest)
            [] wallet \in {"Held", "Captured"} -> Answer(wallet, {"Reserved"}, rest)
            [] OTHER -> Answer(wallet, {"ReserveRejected"}, rest)
    \/ /\ m = "Capture"
       /\ IF wallet \in {"Held", "Captured"}
          THEN Answer("Captured", {"Captured"}, rest)
          ELSE Answer(wallet, {}, rest)
    \/ /\ m = "Cancel"
       /\ IF wallet = "Captured"
          THEN Answer(wallet, {"CancelRejected"}, rest)
          ELSE Answer("Cancelled", {"Cancelled"}, rest)

Books(record, reply, rest) ==
    /\ merchant' = record
    /\ msgs' = rest \cup {reply}
    /\ UNCHANGED <<orch, wallet>>

MerchantReceives(m, rest) ==
    \/ /\ m = "Credit"
       /\ IF merchant = "Voided"
          THEN Books(merchant, "CreditRejected", rest)
          ELSE Books("Credited", "Credited", rest)
    \/ /\ m = "Void"
       /\ Books("Voided", "Voided", rest)

Receive(m, rest) ==
    \/ OrchestratorReceives(m, rest)
    \/ WalletReceives(m, rest)
    \/ MerchantReceives(m, rest)

Deliver == \E m \in msgs : Receive(m, msgs \ {m})
Redeliver == \E m \in msgs : Receive(m, msgs)
Lose == \E m \in msgs : msgs' = msgs \ {m} /\ UNCHANGED <<orch, wallet, merchant>>

Timeout ==
    /\ orch \in Open
    /\ Advance(CASE orch = "Reserving" -> "Cancelling"
                 [] orch = "Crediting" -> "Voiding"
                 [] OTHER -> orch, msgs)
    /\ UNCHANGED <<wallet, merchant>>

\* Restart of the orchestrator. In s3, Capturing is rolled back like Crediting.
Crash ==
    /\ orch \in Open
    /\ Advance(CASE orch = "Reserving" -> "Cancelling"
                 [] orch \in {"Crediting", "Capturing"} -> "Voiding"
                 [] OTHER -> orch, msgs)
    /\ UNCHANGED <<wallet, merchant>>

Next == Start \/ Deliver \/ Redeliver \/ Lose \/ Timeout \/ Crash

Spec == Init /\ [][Next]_vars

\* No message in flight and no armed timer.
Quiet == msgs = {} /\ orch \notin Open

Held == IF wallet = "Held" THEN Amount ELSE 0
Available == IF wallet \in {"Held", "Captured"} THEN 60 - Amount ELSE 60
MerchantBalance == IF merchant = "Credited" THEN Amount ELSE 0

S1 == Quiet => Available + Held + MerchantBalance = 60
S2 == Quiet => ((wallet = "Captured") <=> (merchant = "Credited")) /\ wallet # "Held"
S3 == Quiet => wallet # "Held"
====
