# Decision Log — E014 / ECE-036
## Smart TV and Appliance Extended-Warranty Pricing and Claim Engine

This log records the principal implementation decisions documented for the ECE-036 engine.

| ID | Decision | Reason |
|---|---|---|
| D-01 | Use Python and the standard library for the engine. | Keeps execution lightweight and reproducible without third-party package installation. |
| D-02 | Use CSV files as the input and report format, driven by `commands.txt`. | Matches the supplied sample-data workflow and preserves an auditable, ordered processing sequence. |
| D-03 | Use `Decimal` for monetary values and round to two decimal places using `ROUND_HALF_UP`. | Avoids binary floating-point inaccuracies in premiums, GST, deductibles, depreciation values, and refunds. |
| D-04 | Maintain separate plan rates for TV, AC, and FRIDGE, with 1-, 2-, and 3-year options. | Pricing is category- and duration-dependent under BR-01. |
| D-05 | Apply a STANDARD purchase band through 30 days; apply a 1.5× loaded rate from day 31 through the 11-month boundary; reject later sales. | Implements the defined eligibility window consistently, including its boundary cases. |
| D-06 | Start extended coverage the day after the 12-month manufacturer warranty ends. | Prevents overlap with the manufacturer warranty and makes coverage dates explicit. |
| D-07 | Define policy years as 12-month periods anchored to the coverage start date, not calendar years. | Claim-count and annual payout limits must reset on policy anniversaries. |
| D-08 | Allow at most three admitted claims per policy year and apply a ₹500 deductible to the second and later admitted claims. | Enforces the annual claim-frequency and customer-contribution rules. |
| D-09 | Reject PHYSICAL_DAMAGE, LIQUID, and CONSUMABLE fault types as excluded. | Applies the exclusions defined in BR-05 before settlement. |
| D-10 | Depreciate product value by 10% for each completed year; choose replacement only when repair estimate is strictly greater than 60% of depreciated value. | Makes repair-versus-replacement decisions consistent and preserves the exact-threshold case as a repair. |
| D-11 | Cap annual payouts at the remaining product price. | Prevents total admitted payouts in a policy year from exceeding the configured product-price limit. |
| D-12 | Calculate cancellation refund from premium before GST, prorated by remaining months, less a 10% administration charge; deny refund after an admitted claim. | Implements the cancellation formula and claim-admission restriction in BR-07. |
| D-13 | Clamp calendar-month arithmetic to the last valid day of the target month. | Handles month-end and leap-year dates deterministically (for example, 31 January to February). |
| D-14 | Generate separate policy register, claims report, and cancellation report CSV files. | Keeps policy status, claim decisions, and cancellation calculations independently reviewable. |
| D-15 | Validate boundary conditions and planted sample-data scenarios with `unittest`. | Makes the business rules repeatable and helps prevent regressions when the engine changes. |

## Rule traceability

- **BR-01:** Category/term pricing and 18% GST.
- **BR-02:** STANDARD, LOADED_1_5X, and NOT_SOLD purchase eligibility.
- **BR-03:** Extended coverage dates and out-of-cover rejection.
- **BR-04:** Three admitted claims per policy year, annual payout cap, and deductible.
- **BR-05:** Excluded fault types.
- **BR-06:** Depreciated value and repair/replacement threshold.
- **BR-07:** Cancellation refund and admitted-claim restriction.
- **BR-08:** Anniversary-based policy-year calculation.

## Verification note

The project report records 38 passing unit tests. The repository test command is:

```bash
python3 -m unittest -v test_engine
```

Run it from the project root, where `engine.py`, `test_engine.py`, and the sample CSV files plus `commands.txt` are available. The scenario tests require the original sample data files alongside the test module.
