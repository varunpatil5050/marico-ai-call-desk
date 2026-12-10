# Marico prototype completion checklist

**8 December 2026 · Status against the hiring brief and revised implementation plan**

The core simulator can complete a real microphone conversation and submit a confirmed order to the simulated distributor. The final voice acceptance, submission package and peer rehearsal remain open. The current source passes **72 Python tests**, including **eight distributor fault tests**, **three JavaScript playback tests** and **26/26 scripted scenarios**. Three archived microphone traces exist across different builds. The current runtime database still shows the R031 retest as ringing and has no saved R031 order.

**Checked** means the item has implementation, evidence or a planning artifact at the level stated. **Partial** identifies the specific remaining work. **Open** requires a deliverable or run. **Deferred** means the agreed simulator scope leaves the item for a later phase.

## 1. Milestones

| Milestone | Status | Evidence or exit criterion still open |
|---|---|---|
| 1 · Live voice spike | Complete | Browser PCM transport selected. R003 microphone checkout, a one-word interruption and a timing trace are archived. This establishes the voice path. Performance tuning continues under milestone 5. |
| 2 · Safe checkout | Complete | R001 blocked and the exact R003 ₹4,320 order acknowledged in isolated typed simulation. Real R003 microphone orders also saved. Automated tests cover interrupted and stale read-back, duplicate confirmation, concurrent stock competition and atomic rollback. |
| 3 · R064 sales demo | Partial | Live Hindi to English produced an acknowledged ₹3,964 order for the basket actually requested. The exact ₹6,536 reference basket and its two demand gaps pass replay and still need a complete microphone run together. |
| 4 · Tamil and exceptions | Partial | All 19 workbook cases, six brief cases and the Tamil checkout pass replay. The earlier Tamil microphone run identified the shop and offered the alternative, then ended without an order. A clean post-fix Tamil read-back and confirmation remain open. |
| 5 · Evidence and resilience | Partial | Distributor recovery and separate evidence tables exist. The 24-call benchmark, its hard-rule checks and the latency targets remain open. The browser was left on the earlier build to preserve the queued Tamil call. |
| 6 · Submission package | Partial | Prototype archive, setup guide, sample JSON and planning material exist. Fresh installation, reviewer handoff, concise submission materials and recorded fallback are open. |
| 7 · Rehearsal | Open | Timed core and extended runs with a peer, three surprise scenarios and a live-to-backup switch. |

## 2. Data and operating controls

- [x] Import the supplied Excel workbook by named sheets and columns. Verified 100 retailers, 20 SKUs, 1,000 purchase-history records, 200 inventory records, 100 preferences and 19 populated scenario rows. The workbook snapshot is 20 November 2026.
- [x] Read retailer, catalogue, history, inventory and preference data by ID. Validate unique IDs and relationships, calling-window shape, DNC values, positive prices and MOQ, and nonnegative stock.
- [x] Use each retailer’s mapped distributor and integer paise based on distributor billing price. Keep reference MRP distinct. Block a malformed inventory matrix at import.
- [x] Record workbook hash, counts and stock snapshot date. Seed an isolated balance from the workbook and keep mutable demo stock and persisted movements separate from source data. Readiness returns the source revision.
- [ ] **Partial:** Publish a full import report with revision, source provenance, stock-status inconsistencies, history date range, timestamp and workbook README discrepancies. Automatic multi-revision stock activation and reconciliation are future work.
- [x] Simulate IST calling windows. Protect one active call per retailer. Block R001 and subsequent calls to opted-out retailers. Cancel open callbacks on opt-out.
- [x] Compute a ranked retailer list using replenishment urgency, achievable basket value and stock coverage. Show the selected retailer’s priority, mapped distributor, language and stated calling window.
- [x] Show eligibility at the simulated date and time, priority components and reasons. Offer due callbacks first and break replenishment score ties by least recently attempted retailer.
- [ ] **Open:** Add a durable campaign scheduler with due-time queues, job idempotency, pre-dispatch checks, pacing, cooldowns and no-answer retries if demonstrating autonomous campaign dispatch. Today the operator triggers the simulated call.
- [x] Ring, answer, end and record call outcome. Provide a simulated-time control and an isolated database reset path.
- [x] Close a ringing call after 45 seconds and persist **No answer** without browser polling. Reject late answers and release the retailer’s slot.

## 3. Conversation and sales decisions

- [x] Identify the intended shop or representative, check availability, handle a wrong recipient and withhold purchase context before verification.
- [x] Use a schema-constrained model for context, intent and natural-language references. Keep stock, discounts, cart edits and checkout under backend control. Display model or local decision source in the trace.
- [x] Support a credential-free typed simulator and a separate AI text rehearsal. They use the same domain and checkout services as microphone calls.
- [x] Check the catalogue for products, packs, billing price, MRP and mapped distributor stock. Clarify ambiguous product aliases, pack sizes and quantities.
- [x] Interpret quantities and exact unit conversions. For example, ask which Gold pack fulfills 10 litres and require a piece count or agreed conversion for cartons. Reject invalid quantities and apply MOQ and stock limits.
- [x] Support multi-line orders, set versus add, quantity corrections, line removal, cart preview and a fresh review after changes. A clearly specified SKU can repeat its prior quantity subject to current stock. The workbook has SKU history and lacks complete previous baskets.
- [x] Recommend relevant in-stock products using purchase history and recency. Distinguish a previously bought item from a suggested assortment addition. Limit cross-sell prompts and preserve the cart if the retailer declines.
- [x] Share the weighted refill estimate between call ranking and spoken recommendations. Deduct retailer-reported shelf and draft units and cap by distributor availability. Show the inputs in the decision trace. Typed checks cover exact and ambiguous shelf reports.
- [x] Offer an in-stock larger pack for a matching trade-up hint or a retailer request when it preserves the exact volume or weight at the same or lower billing total. Require acceptance before replacing the draft and preserve the original on decline, stock loss or read-back request. Typed checks cover R041’s ₹420 to ₹352 trade-up.
- [x] Offer an in-stock alternative or a stock-capped quantity. Apply it after the retailer’s selection. Preserve the original requested SKU, requested units, available units, substitute SKU and accepted quantities without inflating repeated checks.
- [x] Handle declines, callback requests, complaints, human requests, discount questions and competitor mentions. Persist callback, complaint, human and market-signal tasks. Price responses use the catalogue and do not promise unapproved promotions or delivery dates.
- [x] Schedule an operator-triggered callback when the request explicitly says today or tomorrow and includes a usable time. Intersect the requested slot, retailer window and operating hours. Read the resulting slot back, show when it is due, suppress it on opt-out, and atomically link the first dispatch to one call.
- [ ] **Open:** Clarify ambiguous requests conversationally, support more date and language formats, and add automatic dispatch if expanding beyond the operator-triggered simulator.
- [ ] **Partial:** Human escalation creates a persisted follow-up. Assignment, service targets, issue closure, campaign suppression while a complaint is open and a post-confirmation correction workflow are open. A staffed live transfer is deferred.
- [ ] **Open:** Verify conversation quality with held-out speech, multiple accents, interruptions, colloquial numbers, mixed-language negation and unclear speech. Score the specific pack, quantity, intent and outcome separately.

## 4. Voice and language

- [x] Real microphone and speaker, a browser AudioWorklet and PCM WebSocket. Sarvam Saaras v4 provides streaming recognition. Bulbul v4 Flash supplies incremental PCM with WAV fallback. Structured turns can use OpenAI with provider fallbacks.
- [x] Start voice recognition from preferred language for supported retailers. Support Hindi/Hinglish, English and Tamil paths, with interim/final transcripts and an operator recognition-language control.
- [x] Record Hindi/Hinglish microphone order completion for R003 and a Hindi-to-English switch that kept the cart for R064. The archived R064 receipt totals ₹3,964 for the basket requested in that call.
- [x] Implement interruption, stale-audio suppression, echo filtering and silence/activity checks. Capture browser estimates for reply start, audio fetch, processing, playback completion and interruption. A one-word interruption is present in saved evidence.
- [x] Handle microphone or provider startup failure and dropped media sessions with a visible error or safe end state. Keep typed fallback distinct. The code includes synthesis retry, bounded requests, connection reuse and an exact-text audio cache.
- [ ] **Partial:** Add a single reviewer preflight that actually exercises microphone, speaker, recognition, synthesis and the selected model. `/health/ready` checks the database and whether voice is configured.
- [ ] **Open:** Complete R064 live with exactly 15 × P001, 10 × P005, 10 × P006 and 8 × P009 for **₹6,536**. Record Hindi-to-English switching, the six-unit P009 shortfall and the ten-unit original P002 request with its accepted substitute.
- [ ] **Open:** Complete R031 live on the corrected build. Confirm two Parachute 500 ml bottles for **₹352**, save the receipt and timing trace, and check natural Tamil pronunciation and affirmation.
- [ ] **Open:** Run a fixed labelled provider comparison for intent, SKU, pack, quantity and negation. Record which model was selected and why. The provider-routing code and tests exist.
- [x] Deliver incremental playback, require complete synthesis and speaker playout for the checkout marker, and record first versus complete audio fetch. Mocked-provider and JavaScript playback tests pass.
- [ ] **Open:** Verify incremental playback with a live provider and compare it with full-WAV fetch on one build. Existing reply medians are **1.677–4.373 s** and p95s **6.508–10.700 s** across three sessions. The exploratory interruption p95 is **461 ms** across four events. The plan targets **≤1.2 s median**, **≤2.3 s p95** and **≤350 ms interruption p95**.
- [ ] **Deferred:** Live coverage and native review for the eight other workbook languages, Gujarati, Marathi, Telugu, Kannada, Malayalam, Bengali, Odia and Assamese. Assamese synthesis is unverified. Define the locale routing and follow-up path before making rollout claims.

## 5. Checkout, distributor and operator desk

- [x] Produce a complete, expiring read-back with SKU, pack, quantity and total derived from a revision-bound quote.
- [x] Require playback completion for the exact generation and a final affirmative that began after completion. Block early and stale replies, amendments, negation and unresolved cart choices. Request a revised read-back on checkout changes.
- [x] Revalidate price and stock in an atomic SQLite write. Save order lines, stock movements and outbox together. Protect concurrent last-stock sales, rollback and duplicate events.
- [x] Store synthetic order JSON with version, retailer, distributor, items, quantities, billing total, confirmation and integration status. Save orders and receipts across restart. Export the persisted order from the operator UI.
- [x] Deliver through a durable outbox and local simulated receiver. Support stable references, lookup, leases, bounded retries and separate captured, submitted, acknowledged and needs-review states.
- [x] Cover delayed or lost acknowledgement, worker crash after receiver acceptance, payload conflict, definitive stock and SKU rejection, and retry exhaustion.
- [x] Release stock once for definite rejection. Retain the reservation and create a review task when delivery remains uncertain. Prove the worker and activity API expose rejection on an isolated application instance.
- [x] Show fixture shortcuts, selected retailer and score, transcript, current cart, decision trace, stock gaps, recent follow-ups, delivery status and downloads. Serve the loopback app and report readiness and liveness separately.
- [ ] **Partial:** Add searchable persisted call outcomes, filters, a separate evaluator role view and a review-task resolution workflow if keeping these in the final planned scope. The current desk uses one shared page and recent activity.
- [ ] **Partial:** Align the example order contract in the brief-facing architecture with the actual export field names and simulator response. Verify a downloaded order against the published schema on the release build.
- [ ] **Deferred:** Real carrier calls, Exotel provisioning, outbound WhatsApp, live human transfer, real distributor integration, authoritative available-to-promise inventory and API authentication for an external deployment. The brief permits simulated outbound calls.

## 6. Verification checklist

Each workbook case below passed typed replay. The six panel scenarios still need a peer-driven microphone rehearsal.

| Case | Demonstrated in replay |
|---|---|
| CS01 | Interested retailer and valid order |
| CS02 | Busy retailer and callback |
| CS03 | Out of stock and alternative |
| CS04 | Quantity changed midway |
| CS05 | Language switch and cart continuity |
| CS06 | Previous order complaint |
| CS07 | Boxes versus pieces |
| CS08 | Discount request |
| CS09 | Not interested |
| CS10 | Human escalation |
| CS11 | Ambiguous quantity |
| CS12 | Ambiguous product or pack |
| CS13 | Quantity exceeds available stock |
| CS14 | Cross-sell and refusal |
| CS15 | Wrong retailer |
| CS16 | Opt-out and future suppression |
| CS17 | Corrected read-back |
| CS18 | Unclear speech |
| CS19 | Competitor promotion and market signal |
| B01 | Switch from Hindi to English |
| B02 | Request an out-of-stock product |
| B03 | Report an incorrect previous order |
| B04 | Change an order quantity midway |
| B05 | Request ten boxes instead of ten pieces |
| B06 | Refuse an order and agree to a callback |
| TA01 | Tamil equivalent packs and a ₹352 acknowledgement |

- [x] Rerun `make test`, `make test-browser` and `make eval` on current source. Keep replay, microphone and distributor fault evidence separate.
- [x] Verify older data survives the schema upgrade on a copy. Previous run preserved three orders, three receipts and 200 inventory rows.
- [x] Run tests from a clean extraction using installed dependencies. Archive contains source, workbook, dependency manifest, setup guide, environment template and launcher.
- [ ] **Open:** Run a clean install with new dependencies on a second reviewer setup or fresh environment. Verify mic permission, launch without keys in typed mode, launch with provider access in voice mode, and an acknowledged export after restart.
- [x] Build the isolated 24-call microphone runner and scorer. Verify the score on synthetic exports and the exact R064 reservation in the database through the evidence API.
- [ ] **Open:** Run the 24-call microphone benchmark on one build, with two speakers if available. Target **at least 23 exact outcomes** and **zero false orders, stock violations or missed explicit opt-outs**. Record cases with no orders as intentional expected outcomes.
- [ ] **Open:** On that same build, record poor-audio conditions, pre- and post-commit disconnects, rejected or missing stock at confirmation, opt-out against a pending callback, and recovery to a clean subsequent browser call. Automated coverage exists for several of these cases. Record any gaps explicitly.
- [ ] **Open:** Add a small held-out audio and phrase set and measure response start, interruption and critical-field accuracy per call. Document the network, hardware, build and sample sizes.
- [ ] **Open:** Save a clean import trace, confirmed order, corrected order and no-order outcome with matching trace IDs and sanitized evidence. Existing exports and traces cover individual runs.

## 7. Marico submission and rehearsal

| Required submission | Status | Remaining work |
|---|---|---|
| A · Working prototype | Implemented, live sign-off open | Finalize voice acceptance, verify fresh install and package a release a reviewer can launch. |
| B · Product and technology architecture | Drafted in the plan | Deliver the architecture for the stack actually built, with component flow, audio/checkout sequence, persistence, simulator contract, capacity estimates and measured-versus-assumed figures. |
| C · Business logic | Core policies implemented and explained in the plan | Produce a concise reviewer explanation with call timing, ranking, spoken recommendations, quantity, cross-sell/upsell, stock decisions and escalation. Identify implemented policy and planned extensions. |
| D · Business impact assessment | Pilot design, metric definitions and cost scenarios drafted | Present engagement, staff productivity, conversion, fulfilled AOV, assortment and cost per fulfilled order. Publish assumptions and sensitivity alongside prototype evidence. Retailer uplift and margins require a real pilot. |
| E · Future roadmap | Stages, dependencies and capacity model drafted | Package the operating and technology roadmap from one distributor to 5 lakh distinct eligible outlets dialled per day. Include retries, peak concurrency, provider capacity, language QA and reconciliation. |

- [x] Document the 5-lakh-per-day baseline and retry-heavy envelope. The plan separates unique outlets, attempts, connections, stock/OMS integration and capacity assumptions.
- [x] Draft a controlled business pilot and a variable-cost model using fulfilled orders as the denominator. The ₹35 base estimate is illustrative.
- [ ] **Open:** Run a modest simulator load test with an appropriate traffic model, then record throughput and failure assumptions. Provider quotas and production-scale capacity require separate validation.
- [ ] **Open:** Assemble one concise architecture and business pack, add a short engineering log of decisions and AI-assisted verification, and update README sections that still describe earlier build scope.
- [ ] **Open:** Record a labelled backup of a successful voice run with its matched order and trace. Prepare the typed simulator as a separate diagnostic fallback.
- [ ] **Open:** Rehearse the six-minute run and extended run, let a peer choose three surprise cases, verify sound/network/reset, then freeze the release.
- [ ] **Deferred:** Production approvals, pilot execution, vendor capacity contracts, operational outcome data and expansion across distributors, territories and languages. These belong in the roadmap.

## Completion order

1. Close R064 and R031 live on the release candidate. Save the receipts and traces as the baseline for tuning.
2. Fix voice issues found by the two calls, run the 24-call bench and record the acceptance result.
3. Finalize the architecture, business logic, pilot economics and scale materials while voice testing is underway. Verify the release ZIP in a clean environment.
4. Record the backup, rehearse the live and fallback paths with a peer, then freeze the submission.

## Evidence

- `Marico_Implementation_Plan.md` contains the agreed build sequence, acceptance criteria and 5-lakh-outlet model.
- `Marico_Validation_Status.md` contains the replay results, three archived microphone measurements and fault injection table.
- `Marico_Scenario_Replay.json` contains the 26 per-scenario results and workbook hash.
- `Marico_R003_Checkout.json` contains the isolated ₹4,320 checkout and simulated acknowledgement.
- `Marico_Prototype_Starter.zip` contains the current packaged build. The live browser session was left on the previous build for the queued Tamil retest.
