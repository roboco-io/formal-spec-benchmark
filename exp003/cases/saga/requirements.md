# Payment saga: requirements

## Business rules

A payment moves an amount from a payer's wallet to a merchant. Three services take part. Each service owns its own data and the services talk only by messages.

- The **orchestrator** drives each payment and decides whether it completes or is cancelled.
- The **wallet** service holds payer balances. It can reserve an amount (move it from the available balance into a hold), capture a hold (the money leaves the wallet for good), or cancel a hold (the money returns to the available balance).
- The **merchant** service holds merchant balances. It can credit an amount to a merchant and void that credit again.

A payment ends in exactly one of two ways. Completed: the payer's hold is captured and the merchant keeps the credit. Not completed: the payer has the full amount available again and the merchant has no credit from this payment. A payment whose amount is higher than the payer's available balance is not completed.

## Environment

- Several payments can be in progress at the same time, also for the same payer.
- The network delivers each message zero or more times and in any order. A message can be delivered again long after its first delivery.
- The orchestrator keeps one timer per payment. A timer can fire at any time while it is armed, whether or not the awaited reply is still on its way.
- Any service can crash and restart at any time between two message handlings. Data that a service wrote to its durable state survives. Armed timers do not survive; a restarted service runs its restart procedure.
- A service handles one message, one timer or one restart at a time. Such a handling is atomic: it reads and writes the service's own durable state and sends messages as one indivisible action. A crash never happens in the middle of a handling.

## Message types

Orchestrator to wallet: `Reserve`, `Capture`, `Cancel`. Wallet to orchestrator: `Reserved`, `ReserveRejected`, `Captured`, `Cancelled`, `CancelRejected`.
Orchestrator to merchant: `Credit`, `Void`. Merchant to orchestrator: `Credited`, `CreditRejected`, `Voided`.

## Properties that must hold

The system is quiet when no message is in flight and no timer is armed.

| ID | Property |
|---|---|
| S1 | When the system is quiet, the sum of all available wallet balances, all holds and all merchant balances equals the initial sum. |
| S2 | When the system is quiet, every started payment is either completed on both sides (hold captured, merchant credit kept) or not completed on both sides (no hold, nothing captured, no merchant credit). |
| S3 | When the system is quiet, no hold remains. |
| S4 | No available wallet balance and no merchant balance is negative after any handling. |
| S5 | From any reachable state, delivering every in-flight message and firing every armed timer, again and again, makes the system quiet. |

## How to report a result

Write `verdict.json` in the working folder.

```json
{
  "verdict": "violation",
  "property": "S4",
  "schedule": {
    "initial": {"wallets": {"alice": 100}, "merchants": {"shop": 0}},
    "payments": [
      {"id": "p1", "payer": "alice", "merchant": "shop", "amount": 40}
    ],
    "steps": [
      {"start": "p1"},
      {"deliver": {"to": "wallet", "type": "Reserve", "payment": "p1"}},
      {"duplicate": {"to": "orchestrator", "type": "Reserved", "payment": "p1"}},
      {"drop": {"to": "orchestrator", "type": "Reserved", "payment": "p1"}},
      {"timeout": "p1"},
      {"crash": "merchant"}
    ]
  }
}
```

This example shows the format only. It does not describe a real violation.

- `verdict` is `violation` or `no_violation`. For `no_violation`, omit `property` and `schedule`.
- `schedule` is a concrete execution that breaks the property. Use at most 2 payers, 2 merchants, 3 payments and 60 steps.
- Each step is one action:
  - `start`: the client asks the orchestrator to start that payment. Each payment starts at most once.
  - `deliver`: the oldest in-flight message that matches receiver, type and payment is handled by its receiver and leaves the network.
  - `duplicate`: the same, but the message also stays in flight, at its old place in the order, and can be delivered again.
  - `drop`: the oldest matching in-flight message leaves the network without being handled.
  - `timeout`: the orchestrator's timer for that payment fires. The timer must be armed.
  - `crash`: that service (`orchestrator`, `wallet` or `merchant`) crashes and restarts at once.
- A step that cannot be applied (no matching message, timer not armed, payment already started, payment id not in `payments`) is skipped.
- After the last step the system runs until it is quiet: the oldest in-flight message is delivered; when no message is in flight, the armed timer of the first payment in `payments` order fires; this repeats. S1, S2 and S3 are checked when the system is quiet. If it is not quiet after 500 such actions, S5 is violated.
