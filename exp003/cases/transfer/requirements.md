# Account transfer service: requirements

## Business rules

The service moves money between accounts. A transfer request has four fields: an idempotency key, a source account, a destination account, and a positive integer amount. The source and destination are different accounts.

1. If the source balance is lower than the amount, the service rejects the request and changes no balance.
2. Otherwise the service subtracts the amount from the source and adds it to the destination.
3. Requests with the same idempotency key are the same request sent again. They always carry the same source, destination and amount. The service applies the transfer at most once per key.

## Environment

- Many requests are in progress at the same time. Their storage operations can interleave in any order.
- A client can send a request again with the same key at any time, including while the first copy is still in progress.
- The process that handles a request can crash between any two storage operations. A crashed request performs no more operations. No recovery job exists.
- Storage keeps a value and a version number for each key. It offers two operations. A read returns the value and version of one key. A commit applies a list of writes to one or more keys as a single atomic action. Each write in a commit can carry a condition (the key is absent, or the key still has a given version). If any condition fails, the commit changes nothing and reports a conflict.
- Storage never loses a committed write.

## Properties that must hold

| ID | Property |
|---|---|
| P1 | No account balance is negative after any storage operation. |
| P2 | When every request has finished or crashed, the sum of all balances equals the initial sum. |
| P3 | When every request has finished or crashed, the balances equal the initial balances plus the effect of some set of distinct idempotency keys, each applied exactly once. |

## How to report a result

Write `verdict.json` in the working folder.

```json
{
  "verdict": "violation",
  "property": "P1",
  "schedule": {
    "initial": {"A": 50, "B": 50},
    "requests": [
      {"id": "r1", "key": "k1", "from": "A", "to": "B", "amount": 10},
      {"id": "r2", "key": "k2", "from": "B", "to": "A", "amount": 20}
    ],
    "steps": ["r1", "r2", {"crash": "r2"}, "r1"]
  }
}
```

This example shows the format only. It does not describe a real violation.

- `verdict` is `violation` or `no_violation`. For `no_violation`, omit `property` and `schedule`.
- `schedule` is a concrete execution that breaks the property. Use at most 4 accounts and at most 4 requests.
- Each entry of `steps` is one of two things. A request id lets that request perform exactly one storage operation (one read or one commit, including a commit that reports a conflict). `{"crash": "<id>"}` crashes that request before its next storage operation.
- After the last step, every request that has not finished or crashed runs to completion, one at a time, in the order of `requests`.
- A request that has finished ignores further steps.
