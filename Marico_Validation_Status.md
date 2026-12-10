# Marico prototype validation

The `097bab0` prototype passes 123 Python tests, including eight distributor fault tests, and six JavaScript playback tests. All 26 scripted scenarios pass. Coverage includes localized checkout and the regression for repeated pack-choice prompts across all eight supported call languages. The archived microphone traces below are from earlier builds. Final microphone validation and the release latency targets remain open.

The refreshed starter ZIP was tested from a clean extraction with all pinned dependencies already installed in Anaconda. With provider credentials absent, the in-process HTTP checks returned 200 for the desk, browser JavaScript, liveness, readiness and the 100-retailer bootstrap. The working copy's launcher detected configured voice credentials, but the execution environment denied the loopback socket and could not resolve the Sarvam API hostname. The live browser launch, fresh dependency download and microphone trials remain unverified.

## Transcript replay

| Scenario set | Result | Evidence |
|---|---:|---|
| Workbook scenarios | 19/19 | Contact gates, cart decisions, exception outcomes and persisted records |
| Brief variations | 6/6 | Low stock, language switching, complaint, cart edit, carton clarification and callback |
| Tamil checkout | 1/1 | Two Parachute 500 ml bottles accepted in place of the unavailable 1 L pack. Order acknowledged at ₹352. |

The isolated R003 checkout additionally recorded an acknowledged ₹4,320 order and confirmed that R001 was blocked before ringing. Replay uses the same policy and database services as the microphone path. `Marico_Scenario_Replay.json` contains the per-case assertions and workbook hash.

Additional sales checks verified that an exact R003 shelf report updates the replenishment suggestion and accounts for the existing draft. R041’s safe trade-up replaces five 200 ml bottles at ₹420 with two 500 ml bottles at ₹352 after acceptance. A decline, explicit request to review the old order or stock loss leaves the original draft intact. These sales checks use the typed call API.

Callback tests verify an explicit tomorrow-at-4 request, retailer-window intersection, an ambiguous or conflicting request left for review, exact slot boundaries, a persistent opt-out, and one call from two concurrent dispatch requests. The simulator’s due callback remains an operator action.

Queue checks verify that a due callback ranks first, R001 stays excluded, an open call is excluded, and the published score adds up. A fresh workbook run had 17 eligible typed calls at 15:00 IST and zero at 19:00 IST. A server timer check verifies that **No answer** persists without a browser poll, rejects a late answer and frees the retailer for a later attempt.

## Microphone evidence

| Fixture | Recorded outcome | Reply samples | Median reply start | p95 reply start | Measured interruption |
|---|---|---:|---:|---:|---:|
| R003 · Hindi | Confirmed ₹1,760 for the basket requested during the call | 7 | 4.373 s | 6.508 s | 353 ms |
| R064 · Hindi to English | Confirmed and acknowledged ₹3,964 for the basket requested during the call | 19 | 2.965 s | 10.700 s | 461 ms |
| R031 · Tamil | Identified the store and offered a substitute. The earlier run ended without an order after speech recognition misheard a short affirmative. | 11 | 1.677 s | 8.332 s | 237 ms, 252 ms |

The three archived traces came from different builds. Percentiles use nearest rank and the median uses the middle sample. Reply start measures the browser event at audio start after retailer speech ends. The plan targets a median at or below 1.2 s and p95 at or below 2.3 s. The p95 interruption target is 350 ms. The observed reply times exceed both targets and the four observed interruptions had an exploratory p95 of 461 ms.

R064 spent a median 2.190 s fetching the complete WAV and R031 spent 1.486 s. The latest build schedules PCM frames as they arrive and exports first-frame and full-fetch timing separately. The browser uses WAV when the stream fails before playback. An interrupted or truncated stream cannot authorize checkout. Tests verify the first frame arrives before a mocked provider finishes, an incomplete stream leaves checkout blocked, and cancellation prevents the browser’s playback-completion event. A direct provider smoke test from the development executor failed to connect. Live latency improvement remains unmeasured.

The 24-call runner is implemented, including fresh stock for each trial, same-build provenance, persisted outcome and checkout evidence, and pass criteria for exact outcomes and latency. The scorer is tested using synthetic exports. R064’s exact basket and inventory reservation were checked through the persisted evidence API using typed input. The older audio traces remain available for timing comparison and do not qualify as release trials.

The R064 browser reached the local WebSocket, and that server failed to resolve Sarvam before authentication. The Mac launcher opens a new isolated R064 run from Finder. Launcher preflight verified the workbook and credential configuration. Live voice from the native launch still needs verification.

## Distributor fault injection

| Test | Observed result |
|---|---|
| Delayed acknowledgement | The order is submitted and the receipt appears only after acknowledgement is reconciled. |
| Lost acknowledgement and restart | The worker finds the receiver’s acceptance by order reference without resending. |
| Worker crash after receiver acceptance | A new worker reclaims the expired lease and reconciles the accepted order. The older lease can no longer change it. |
| Duplicate reference | The receiver reuses its receipt for the same order and rejects a conflicting payload. |
| Definitive stock rejection | The worker restores reserved stock exactly once and creates one review task. |
| Definitive SKU rejection | The rejection survives a restart and a change to the simulator profile. |
| Retry exhaustion | The order goes to review and the reservation stays held pending reconciliation. |
| Service and worker integration | The application reports healthy and ready, the background worker handles a simulated rejection, and the activity API exposes the reason and order state. |

All eight tests use the local distributor simulator and isolated databases. The updated schema preserved all three orders, three receipts and 200 stock rows when applied to a copy of the previous runtime database. The Python tests, JavaScript playback tests and 26 replays also passed from a clean extraction of the updated prototype archive using installed dependencies.

Run `make test` for Python tests, `make test-browser` for JavaScript playback, `make eval` for replay, or `make faults` for the distributor suite.

## Remaining release gates

- Record the R064 reference basket at ₹6,536 by microphone, with the English switch and original-SKU demand gaps visible.
- Complete a Tamil R031 microphone checkout on the latest voice build and verify the ₹352 receipt when the retailer accepts two 500 ml bottles.
- Compare streaming and WAV on the same build with `?mode=voice` and `?mode=voice&tts=wav`. Record the difference in first audio and interruptions on identical turns.
- On one build, run 24 unscripted or paraphrased calls with two speakers if available. Record at least 23 exact outcomes and zero hard-rule violations, then verify latency and interruption against the plan’s targets.
