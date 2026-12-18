# Payment Reliability Lab

A provider can capture a payment even when the checkout never receives the confirmation. I wanted a way to test what happens next: can the system recover the booking without charging twice, confirming it twice, or leaving operations to guess what happened?

## What I tested

In the testing environment, I used synthetic payment events to replay failures that are hard to catch on a normal checkout run:

- The provider saves the capture, but the response never comes back. Retrying with the same key doesn’t create a second capture.
- The same event arrives again, or an older update arrives late. Neither creates another booking or reverses a confirmed one.
- A payment update is missing or the amount doesn’t match. Reconciliation flags the case for review, and an operator can replay the verified event.

## What the tests showed

All **13 local tests** passed, including a run with 24 concurrent deliveries of a duplicate event. In the [sample incident](incident-001.json), two reconciliation findings were cleared by replaying the verified events without creating duplicate bookings. No real payments were processed.

## Try it locally

1. Download and unzip the [full project](payment-reliability-lab-source.zip).
2. Follow the included README to run the tests and replay the incident.
3. To review the code on GitHub, start with the [payment engine](payment-engine.py).

## Where I’d start with a payments team

Before switching providers or releasing a new checkout, I’d run these scenarios against one checkout flow in the provider’s testing environment. I’d track duplicate charges or bookings, reconciliation exceptions, and how long it takes operations to clear them. The goal is to find failures before customers or settlement teams have to deal with them. [Read the pilot plan](BUSINESS_VALUE.md).
