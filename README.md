# Payment Reliability Lab

Replay payment and booking failures in a mock environment. Verify an event can be delivered repeatedly without duplicating fulfillment, then reconcile provider and booking records.

## Evidence

13 local tests passed. The seeded incident moved from two reconciliation findings to zero without duplicate bookings. No real payments or customer data.

- [Download the complete runnable source, tests, and reproduction instructions](payment-reliability-lab-source.zip). Unzip it and open the included README to run the project.
- [Inspect core source](payment-engine.py) directly on GitHub. This file is a preview; use the bundle for the full tree and dependencies.
- [Inspect the verification evidence](incident-001.json).
- [Business case and smallest paid pilot](BUSINESS_VALUE.md).

Independent, AI-assisted portfolio project. No private employer code, customer data, or invented production claim. No public service is deployed.
