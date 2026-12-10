# Marico requirements and implementation review

**Review date: 10 December 2026. Production application build: `d1681b994792ac89`.**

## Assessment

The project has a substantial working order engine, not merely a user interface. Its strongest parts are identity gating, exact billing calculations, stock validation at checkout, revision-bound read-backs, explicit confirmation, transactional persistence and an outbox with distributor failure recovery. The existing automated checks pass on the installed, pinned dependencies.

It is **not ready to be presented as a fully validated natural-voice sales agent**. The largest risks are quantity interpretation errors, incomplete grounding of model-selected SKUs, incomplete uncertainty handling and insufficient current-build microphone evidence. There are also discrepancies between the implemented sales policies and the submission's claims. These matter because the panel will test unscripted conversations, not just our fixture phrases.

The appropriate next step is to fix the demonstrated agent and policy gaps, then validate the microphone path on one frozen build. UI polish and production telephony should come after those tasks.

This review changes no production code, original challenge document, workbook or live database. Added files are the review, diagnostic script and fresh replay/evidence artifacts. Git initialization was attempted but denied by this execution environment; the GitHub CLI also reports invalid authentication. No repository or commits have been created during this review.

## Scope and evidence

The primary requirements were read from `Marico_Candidate_Challenge (002).docx`, including all four tables. The seven sheets in `Marico_Synthetic_Data.xlsx` were read with typed values. Implementation reviewed: `data.py`, `interpret.py`, `providers.py`, `engine.py`, `store.py`, `delivery.py`, `web.py`, the launcher, the browser voice and operator logic, scenario replay, benchmark scoring and relevant tests. Existing implementation, completion, validation and submission notes were compared against the source.

Verification performed:

| Verification | Result | What it establishes |
|---|---:|---|
| Python unit/integration suite | **91/91 pass** | Tested policy, API, database, provider-adapter and simulated media cases |
| JavaScript playback/framing tests | **5/5 pass**, Node 24.10.0 | Tested PCM framing, playback completion, interruption and WAV handling |
| Workbook replay | **19/19 pass** | Scripted typed behavior for every scenario actually supplied |
| Brief surprise variations | **6/6 pass** | Scripted typed examples of the six surprise categories |
| Tamil replay | **1/1 pass** | Scripted substitute and confirmation path, ₹352 |
| Directed additional diagnostics | **17 unmet expectations in 19 probes** | Reproductions of suspected defects and policy mismatches, plus two positive controls |
| Supplied microphone exports accepted by the current benchmark format | **0/24 qualifying trials** | The three supplied legacy traces have no benchmark case IDs and cannot serve as current release trials |

The directed probes were selected to investigate suspected gaps. Their pass percentage is **not an overall accuracy score**. Some check the brief, others check the user's additional policies or claims in our submission. Fault-injected model and confidence examples are labeled as synthetic, not live model or speech-provider failures.

Python 3.13.5 was used. Installed FastAPI 0.138.0, Uvicorn 0.49.0, HTTPX 0.28.1, WebSockets 16.0, OpenPyXL 3.1.5, python-dotenv 1.1.0 and Pydantic 2.10.3 match `requirements.txt`. This verifies the installed dependency set; it does not prove a new network-based installation on a second machine.

Reproduce from the project root:

```sh
python -m unittest discover -s tests -v
node --test tests/test_speech.mjs
python -m marico.evaluate --json docs/review/scenario-replay.json
python scripts/review_project.py
```

The diagnostic uses temporary databases and makes no provider requests. Its evidence is in [audit-evidence.json](review/audit-evidence.json); the fresh scenario results are in [scenario-replay.json](review/scenario-replay.json).

No new live microphone run, browser interaction, provider latency measurement or load test was performed in this review. The execution environment blocks opening a local server port. Archived traces were analyzed without treating them as current-build acceptance evidence.

## 1. What the panel actually expects

The central deliverable is an autonomous, retailer-aware sales conversation that results in either an accurate, explicitly confirmed order or an appropriate no-order outcome. A refusal, complaint, wrong person or callback can be the correct outcome. Order count alone is an unsuitable success metric.

The brief's weights are:

| Evaluation dimension | Weight | Implication |
|---|---:|---|
| Working prototype and functional completeness | 25% | An end-to-end voice interaction must work |
| Conversation quality and naturalness | 20% | Unscripted wording, interruptions and context matter |
| Business logic and personalisation | 20% | Explain decisions from the retailer's data and stock |
| Technical architecture and integration | 15% | Explain the actual voice, model, policy, data and order boundaries |
| Exception handling and reliability | 10% | Safe, useful outcomes for the surprise cases |
| Commercial thinking and scalability | 10% | Credible economics, operational ownership and a five-lakh/day roadmap |

Prototype, conversation, business logic and exception handling together carry **75%**. A polished desk cannot repair incorrect quantities or an agent that cannot recover from ordinary speech.

### Deliverables A–E

| Deliverable | Present state | Remaining work |
|---|---|---|
| A. Functional prototype | Strong deterministic core; historical Hindi and Hindi-to-English voice orders; broad scripted coverage | Correct the demonstrated interpretation gaps; complete current-build microphone acceptance for all six surprise categories |
| B. Architecture and five-lakh/day plan | Substantial written draft exists in `Marico_Submission_Pack.md`; the chosen stack is implemented | Correct unsupported claims and sample JSON, distinguish attempted from answered calls, add outlet-universe and quota reconciliation |
| C. Business logic | Recommendation, quantity, stock, identity and checkout rules exist | Enforce or revise claimed retry, complaint, escalation, date and recommendation policies; explain exceptions honestly |
| D. Business impact | Draft includes six business levers, a controlled pilot and illustrative cost scenarios | Keep assumptions separate from measured outcomes; use actual fulfilled-order AOV/contribution and capture missing operational measurements |
| E. Production roadmap | Staged rollout, telephony, DMS, persistence, QA and language plans are drafted | Add explicit ownership, language coverage, capacity dependencies and release gates; package a concise, internally consistent submission |

The brief does not prescribe named LLM tools, an agent framework, a particular telephony vendor or a presentation file format. Deterministic methods behind a structured interpreter are a reasonable implementation of the proposed tools. Rewriting the system merely to introduce function-calling APIs is not a priority. A real carrier/DMS connection is a production dependency; simulated outbound calls are expressly allowed by the brief.

## 2. Functional requirement traceability

Statuses below describe the depth of evidence, not just whether a method exists.

| Brief capability | Status | Evidence and limitation |
|---|---|---|
| Two-way voice interaction | Implemented; current acceptance open | Browser PCM, Sarvam STT, WAV/PCM TTS, interruption and failure handling exist. Current unscripted release trials are missing |
| Retailer identification | Implemented and tested | Identity precedes shopping; wrong-recipient replay closes without purchase-history disclosure |
| Preferred language and adaptation | Partial | Hindi, Tamil, Marathi and English are wired; only three of the ten workbook languages are wired as preferred-language voice paths |
| Historical personalisation | Implemented with policy gaps | Retailer-SKU history, cadence, shelf reports and one-off suggestions exist; dates stay frozen and recommendation eligibility differs from queue eligibility |
| Product discovery and pricing | Implemented and tested | Catalogue/pack queries and integer-paise billing; MRP is reference information |
| Recommendations | Partial | Stock-aware history and new-assortment logic exist; due timing, hint policy and proactive offer behavior need alignment |
| Inventory before suggestions | Largely implemented | Normal recommendations and stock alternatives check mapped stock. Pack-choice prompts for total litres do not annotate availability; always revalidate after selection |
| Product, pack and quantity understanding | Partial; demonstrated defects | Boxes and ten-litre ambiguity work in replay. Composite spoken numbers, signs and fractional counts can silently become a different integer |
| Quantity/SKU validation | Strong stock/price boundary; incomplete semantic boundary | A real catalogue SKU and available quantity are insufficient if the selected SKU differs from the retailer's contextual reference |
| Complete read-back and explicit confirmation | Strong and tested | Revision, playback generation, start offset, quote expiry, corrections and clean affirmative checks |
| Structured order record | Implemented and persisted | Retailer, distributor, exact line quantities, billing prices, total, confirmation and integration status exist; documentation example uses different field names |
| Objections, callbacks, complaints and escalation | Partial | Several terminal outcomes and durable tasks work; discount follow-up, multilingual time extraction and explicit uncertainty/anger/scope policies are incomplete |

### Six surprise categories

| Random live case | Current proof | Remaining exposure |
|---|---|---|
| Hindi to English | CS05/B01 typed replay; archived R064 voice switch | Replays use an explicit language request. Sustained English without a switch command and recognition-language synchronization need a current live test |
| Out-of-stock request | CS03/B02, R064 substitute and demand-gap tests | Live recognition of product/pack, accepted alternative and exact final basket need proof on the current build |
| Wrong previous order | CS06/B03 create a complaint, no order | Complaint plus callback becomes a callback-only classification; another sales call is still allowed while the complaint is open |
| Quantity changed midway | CS04/CS17/B04, quote invalidation tests, Marathi correction tests | Compound numbers and noisy corrections can still produce the wrong quantity before the otherwise safe read-back |
| Boxes versus pieces | CS07/B05 ask for conversion; no assumed carton size | Current examples are scripted. Test colloquial cartons and pack numbers through actual STT; do not introduce a conversion absent from the data |
| Refusal plus callback | CS02/B06 and English due-time callback tests | Most precise scheduling works only with narrow English date/time expressions; Hindi scheduling and ambiguous-time repair are incomplete |

All six have scripted behavior. None should be presented as fully proven across unscripted live speech on the current release build.

### Workbook scenarios

All 19 supplied cases passed the fresh typed replay:

| ID | Case | Coverage qualification |
|---|---|---|
| CS01 | Interested retailer | Exact cart, total and persisted receipt |
| CS02 | Busy retailer | Durable callback; scheduling is separate from retaining the time preference |
| CS03 | Out of stock | Accepted in-stock alternative and demand-gap evidence |
| CS04 | Quantity changed | Latest quantity only |
| CS05 | Language switch | Explicit Hindi-to-English request and cart preservation |
| CS06 | Previous order complaint | Complaint task and no order in that call |
| CS07 | Boxes versus pieces | Explicit conversion before accepting units |
| CS08 | Discount request | No unauthorized price change; does **not** require a follow-up to pass this replay |
| CS09 | Not interested | No order |
| CS10 | Human request | Human task and no order |
| CS11 | Ambiguous quantity | No guessed order while unresolved |
| CS12 | Ambiguous SKU | Clarify pack then quantity |
| CS13 | Stock limit | Explicit acceptance of available quantity |
| CS14 | Cross-sell opportunity | One contextual history-based Saffola replenishment suggestion and refusal; cold-assortment behavior has a separate unit test |
| CS15 | Wrong person | No purchase-history disclosure in the checked replies |
| CS16 | Do not call | Durable suppression and redispatch blocked |
| CS17 | Summary correction | Invalidate old quote and repeat full summary |
| CS18 | Unclear speech | Ambiguous **text** is clarified; this is not an ASR confidence test |
| CS19 | Market insight without order | Insight task without a fabricated sale |

The missing twentieth scenario is a source discrepancy. Do not invent CS20 and imply that the workbook supplied it.

## 3. Prioritized findings and acceptance criteria

Priority meanings: **P0** blocks a credible agent demonstration; **P1** is an important behavioral, validation or claimed-policy gap; **P2** concerns scope, handoff or roadmap accuracy. The brief's explicit requirements and additional project commitments are distinguished below.

### F01 — P0: composite and invalid quantities are interpreted incorrectly

**Source expectation:** the brief requires colloquial quantity understanding, accurate capture and quantity validation. **Reproductions:** G08–G11.

| Retailer utterance | Current draft | Expected behavior |
|---|---:|---|
| `send two dozen Parachute 500 ml` | 12 × P001 | 24, or clarify if the number grammar is unsupported |
| `send twenty five Parachute 500 ml` | 5 × P001 | 25, or clarify |
| `send 2.5 Parachute 500 ml` | 5 × P001 | Clarify the requested whole sellable units |
| `send -5 Parachute 500 ml` | 5 × P001 | Clarify the invalid or potentially corrective wording |

`interpret.py:748–759` selects individual digit/number-word tokens and takes the last one. `contains_number()` can then find that same fragment, so the backend's evidence check does not catch the semantic error. Some simple orders can also take the provider's local fast path, making this more than an offline simulator concern.

No order was committed by these probes. The confirmation gate still works, but a retailer would hear the wrong draft and would have to repair the agent's mistake. That is a direct accuracy and naturalness failure.

**Fix:** parse the full quantity span, compose supported spoken-number expressions and distinguish pack size from unit count. Reject or clarify signs, decimals and unsupported constructions rather than taking an integer fragment. **Exit:** held-out Hindi, Hinglish, English, Tamil and Marathi quantities produce the correct exact count or a targeted clarification; all corrections invalidate prior confirmation.

### F02 — P0: a model-selected valid SKU can override the grounded reference

**Source expectation:** accurate products/pack capture and the proposed deterministic SKU boundary. **Reproduction:** G07.

With P001 in context, `send ten of that` locally resolves to P001. Injecting a parsed model edit for P006 with a genuine verbatim evidence span passes `_validate_model_turn()` and `_apply()`, adding ten Saffola Gold packs alongside the Parachute line. This phrase does not take the grounded local-order bypass, so the model-validation boundary is relevant.

`providers.py:_validate_model_turn` verifies an edit's evidence is a substring of the utterance. `engine.py:_apply` can retain the model's SKU when `catalog_candidates()` has no named matches. Neither check binds a pronoun to the open choice or focus.

This is a fault-injection result, not an observed live hallucination. It proves that a valid schema and real catalogue ID do not fully enforce the claimed semantic guarantee. Billing and stock can be correct for the wrong product.

**Fix:** have the backend resolve product references against the active question, explicit candidate set and cart. If model and deterministic resolution disagree, clarify. **Exit:** injected valid-but-wrong SKU/pack, stale-focus and pronoun cases cannot change an unrelated line; ordinary contextual references still work.

### F03 — P0: current-build microphone acceptance remains open

**Source expectation:** working voice interaction and randomly selected live scenarios. The 24-trial and latency thresholds are our own release criteria, not numbers mandated by the brief.

The supplied exports are three legacy traces, with two completed historical voice orders and one unsuccessful Tamil checkout. They do not contain the case/build evidence required by the current scorer. Scoring them yields zero qualifying trials, not evidence that 24 live calls failed. The benchmark tests use explicitly synthetic exports to test the scorer.

The validation notes report historical reply medians of 1.677–4.373 seconds and p95s of 6.508–10.700 seconds. These exceed our targets of 1.2-second median and 2.3-second p95. Four archived interruption samples have an exploratory p95 of 461 ms against our 350 ms target. Streaming was added later; no current measured improvement can be asserted from these exports.

**Exit:** freeze the application build; complete the exact R064 ₹6,536 basket and Tamil R031 ₹352 checkout; then run 24 labeled paraphrased trials covering all six surprise categories, with a second speaker where possible. Save matching persisted outcomes and timings; investigate failures and preserve expected no-order outcomes. A peer should choose three surprise cases for the final rehearsal.

### F04 — P1: uncertainty has no verified recognition-confidence policy

**Source expectation:** CS18 says clarify uncertain SKU/quantity. The user's stricter policy requires escalation after two consecutive uncertain recognition turns. **Reproduction:** G17, with an important limitation.

The media bridge uses VAD, microphone energy, timestamps and echo checks. These establish whether speech probably occurred; they do not establish the correctness of the recognized number or product. There is no dedicated ASR uncertainty counter or quality signal in `Turn`. Generic shopping repair escalates on its third failed repair, rather than implementing a two-low-confidence-turn policy.

The synthetic media probe attaches `confidence: 0.05` to two valid-looking transcript finals. Both update the cart, with no follow-up. **That injected field is not asserted to be part of Sarvam's documented transcript contract.** The official realtime guide documents `language_confidence` for automatic language detection, which must not be treated as confidence in a SKU or number. The actual missing work is to define and verify a usable uncertainty contract or conservative field-level repair policy.

**Fix:** validate the provider's available signals, represent uncertainty explicitly and require targeted repetition for uncertain critical fields. If no recognition confidence is available, use a documented ambiguity/quality policy rather than inventing one. **Exit:** two consecutive unresolved critical-field turns produce the chosen handoff, with no guessed cart mutation; exact ordinary replies remain usable.

### F05 — P1: discount escalation is described but not persisted

**Source expectation:** the minimal CS08 forbids invented discounts, which currently passes. The user's escalation policy and submission section C additionally promise a commercial follow-up. **Reproduction:** G04.

`engine.py:discount` invalidates the quote and speaks the fixed response. It leaves the call active and creates no follow-up. This differs from the submission's claim that discount, credit, scheme and delivery terms create a distributor review task. It also does not supply the listed-price/MRP behavior claimed in that table for a discount turn.

**Fix:** persist a typed commercial-review reason, original wording, retailer and distributor ownership; define whether the current listed-price order can continue after the retailer agrees. **Exit:** no unauthorized price change and exactly one durable actionable follow-up, including repeated or mixed discount/order requests.

### F06 — P1: campaign retry limits and open-complaint suppression are not enforced

**Source expectation:** the user's call policy and the submission's stated one-attempt/day, later-day retry and complaint pause. These exact limits are not prescribed by the original brief. **Reproductions:** G02, G03.

Five immediate no-answer dials for the same retailer on the same simulated day all ring. A complaint ends its current call, but the next dial still rings with the complaint task open. `queue_state()` exposes only last attempt timestamps and open-call/DNC state; neither the queue nor transactional dial applies the claimed limits or complaint gate. `delivery.py:MAX_ATTEMPTS` caps distributor submission retries, not retailer calls.

**Fix:** persist the campaign/simulation date, attempts and next allowed attempt; enforce limits, outstanding callback promises and unresolved sales-blocking complaints at queue selection and transactional dispatch. Add a supported complaint-resolution action. **Exit:** concurrent/manual/queued dials cannot bypass the policy; a resolved complaint releases the gate; open callbacks are not defeated by a fresh campaign call.

### F07 — P1: explicit multilingual callback times remain unscheduled

**Source expectation:** natural preferred-language interactions and useful callback handling. **Reproductions:** G05, G06.

English `Call me back tomorrow at 4 p.m.` produces a valid due-time task. Even with the correct upstream callback intent supplied, `कल शाम चार बजे कॉल करिए` becomes a callback with no extracted time or slot. `callback_preference()` parses narrow English time wording; `callback_slot()` recognizes only English `today`/`tomorrow` and applies another English-oriented control check. The original text is safely retained for manual scheduling, which is better than guessing, but a clear supported-language request is not fully understood.

For an ambiguous request such as `after 5 PM` without a date, the current call ends with an open follow-up. It does not ask whether today or tomorrow is intended. Scheduled dispatch is an operator action, not an autonomous dialing worker; this is already acknowledged in the checklist.

**Fix:** normalize supported-language date/time expressions to an explicit, validated IST proposal, ask for missing details, and confirm the chosen date/window. **Exit:** Hindi/Tamil/Marathi/English equivalents, dates, relative days, disjoint windows, missed windows and opt-outs produce accurate schedules or explicit human-review tasks without invented dates.

### F08 — P1: complaint plus callback loses its complaint classification

**Source expectation:** the wrong-order complaint surprise scenario, human escalation and useful routing. **Reproduction:** G19.

`My last delivery had the wrong quantity; call me back tomorrow at 4 p.m.` produces only a callback task. The complaint remains in the task's raw text but is not classified as a complaint. `explicit_control()` checks callback before complaint, and `Turn` has a single top-level intent. A future complaint gate relying on task type would miss this case.

**Fix:** preserve independent exception facts and scheduling actions, or define complaint precedence with a linked callback. **Exit:** compound complaint/callback and commercial-review/callback requests retain both business obligations, without duplicate follow-ups or a sale that bypasses the complaint.

### F09 — P1: sales age and simulation date use inconsistent clocks

**Source expectation:** explain when to call and recommend from the supplied data; the user explicitly asks for a declared as-of convention. **Reproduction:** G14.

`Dataset` stores the workbook's days-since values unchanged and discards `Order_Date`. The bootstrap defaults the simulated date to the actual day, while callbacks use that date. Advancing the selected date from 20 November to 10 December leaves every queue score and replenishment calculation unchanged. A successful local order also does not update purchase age/history for the next recommendation. Persisted call attempts use wall-clock UTC, not a persisted simulation/campaign clock.

**Fix choice for this synthetic demo:** default and label the sales simulation as **20 November 2026**, and clearly distinguish the workbook snapshot from later callback simulations. If date progression is supported, retain order dates, derive ages from the selected date and overlay confirmed local orders; state that stock remains a synthetic snapshot. **Exit:** scores, due status, callbacks and attempt caps share one declared clock; later-date and post-order cases behave consistently.

### F10 — P1: recommendation and ranking claims need alignment

**Source expectation:** history-based, in-stock, relevant recommendations and an explainable call-priority policy. **Reproductions:** G12, G13.

The queue applies a due-SKU filter and a 50/35/15 urgency/fulfillable-value/coverage score. This is a real scoring layer and is better than a simple due flag. However, `Dataset` omits `Estimated_Monthly_Sales_INR` and state, so the user's proposed monthly-sales factor is not used. A fulfillable-basket-value factor is an acceptable alternative if it is explicitly justified; it should not be described as estimated monthly sales.

`_recommend()` does not apply the queue's due rule. After due alternatives have been shown, R002 can be offered P004 at 17 days since purchase despite a 27-day cadence. Its ranking uses absolute days and a hint-name preference, rather than a shared documented recommendation score. R002 also receives a history-based additional recommendation despite `No clear opportunity`, contrary to the submission's categorical no-offer claim. Advice explicitly requested by a retailer may be reasonable: this example primarily proves a policy/documentation mismatch, not an intrinsically invalid recommendation.

Normal cross-sell is generally prompted by the retailer asking for advice; there is no general automatic, single cross-sell offer after the core basket. Proactive pack trade-up is implemented. Separate `cross_sell_offered` and `upsell_offered` flags can permit one of each; decide whether the intended cap is one cross-sell or one optional sales offer in total.

**Fix:** specify one eligibility/ranking policy, label replenishment versus cold assortment, preserve explicit user-driven requests, and decide whether/when to proactively offer one relevant item. **Exit:** explainable due and non-due behavior, history/stock/hint consistency, no repeated refused offer and clear differentiation between campaign selection and advice requested by the retailer.

### F11 — P1: anger and out-of-scope handling lack explicit policy

**Source expectation:** the brief requires recognizing inability and escalating; the user's policy explicitly includes anger and out-of-scope queries. **Reproductions:** G15/G16 are offline-path examples.

An angry-service statement or refrigerator-repair request produces a product/pack/quantity clarification in typed mode. The model schema has no dedicated anger or out-of-scope fact, and the prompt does not establish their routing policy. A live model might map some to a complaint or human request, but this was not measured. Repeated generic repair eventually produces a human follow-up; the first response is still inappropriate.

**Fix:** add a defined service boundary and dissatisfaction/handoff reason without treating every rude quantity correction as a complaint. **Exit:** anger about service, explicit humans, scope questions and ordinary frustrated corrections take the appropriate distinct paths.

### F12 — P1: the latency gate can pass with missing expected replies

**Source expectation:** credible evidence for our own release latency targets. **Reproduction:** G18; synthetic scorer input only.

The benchmark verifies that each call has at least one reply timing, but its p50/p95 use only present samples. `expected_replies` is counted and not used as a completeness gate. A valid synthetic 24-trial fixture still scores `passed: true` after adding **240 expected replies without any reply-start measurement**: only 24 of 264 expected replies are timed.

This is not evidence that existing microphone runs lost 240 replies. It is a demonstrable scorer blind spot: silence, failed playback or missing measurements can disappear from the latency denominator.

**Fix:** require coverage for each expected spoken reply and intended interruption, distinguish cancelled/superseded replies from missing replies, and report failures/timeouts explicitly. **Exit:** missing reply timing or playback cannot improve the gate; incomplete, cancelled and successful samples have separate tested outcomes.

### F13 — P2: preferred-language coverage is overstated

The workbook has Hindi 30, Tamil 15, Gujarati 10, Marathi 10, Telugu 10, and five each of Kannada, Malayalam, Bengali, Odia and Assamese. English is a useful switch language, but no retailer lists it as the preferred language.

`LANGUAGES`, `Turn.language`, voice names, fixed copy and interpretation currently wire Hindi, Tamil, Marathi and English. That covers the preferred languages of **55/100 workbook retailers before DNC filtering**. The remaining 45 cannot use voice in their preferred language. Unsupported preferred languages fall back to English in typed simulations; voice explicitly blocks them rather than silently pretending to support them.

The submission's `10 workbook languages configured` claim is incorrect for the application. Marathi has recent automated coverage, while the old checklist still lists it as deferred. Provider support is different from application wiring, and application wiring is different from native-speaker/live acceptance.

**Exit:** accurately declare the current scope; retain language/state routing in the data layer; add explicit locale, voice, copy, fallback and native-review plans for all ten. Finish Tamil live because it is the second-largest group. Do not claim national-language completeness from a speech provider's capabilities.

### F14 — P2: call audit and human follow-up operations are incomplete

Orders, outcomes, DNC, tasks and stock movements persist. Full transcript, decisions, selected language, draft, precise call end/duration and call-session state live principally in memory/browser exports. There is no complete searchable persisted call log or operator workflow for assignment, review, resolution and rescheduling. Recent activity is limited, and complaints have no closure action.

These omissions weaken demonstration evidence and the operational metrics promised in the business assessment. They do not invalidate the persisted order/outbox implementation or require production CRM integration for the challenge.

**Exit:** persist a minimal structured call summary with clock, outcome/reason, language, consent/verification events, linked order/tasks and necessary timings; add manual task resolution and an evidence export. Define transcript retention separately rather than assuming full recordings are required.

### F15 — P2: submission claims and JSON examples drift from implementation

Specific corrections:

| Current claim/example | Actual state |
|---|---|
| 72 Python tests / 3 browser tests | Current run is 91 / 5 |
| All section-C rules implemented | Retry caps, complaint suppression and commercial follow-up are missing |
| Ten workbook languages configured | Three workbook preferred-language paths plus English are wired |
| Two failed understandings escalate | Generic repair escalates on the third failed repair; no validated ASR uncertainty contract |
| Example line keys `pack_size`, `units`, `unit_billing_paise`, `line_total_paise` | Export uses `pack`, `quantity`, `billing_price_paise`; no per-line total field |
| Model receives a structured callback time | `Turn` has no callback-time field; the backend reparses raw text |
| README describes callbacks as an unimplemented milestone | Scheduled operator-triggered callbacks now exist |
| Provider capability implies application coverage | Locale schema, deterministic responses and acceptance coverage are narrower |

The current sample already satisfies the brief semantically; its actual field names are not a defect. Publish the actual contract or deliberately version a migration, rather than presenting two different contracts as the same export.

### F16 — P2: readiness means configured, not verified provider service

`/health/ready` checks database access and presence of provider configuration. It does not test authentication, credit/quota, speaker availability, STT, TTS or the selected conversation model. A failed provider startup is handled and visible, which is good; a reviewer still needs a concise preflight that actually exercises the chosen path. The launcher and readiness must not be presented as proof of a functioning live conversation.

## 4. Independent workbook findings and corrections

Source: the workbook's actual rows, recalculated by `scripts/review_project.py`. No original values were edited.

| Observation | Verified result | Business consequence |
|---|---|---|
| Row counts | 100 retailers, 20 products, 1,000 history rows, **200** inventory rows, 100 preferences, **19** scenarios | Correct the source README's 100-inventory/20-scenario claims in an assumptions note |
| DNC | R001, R025, R082 | All three hard-block in the additional positive control. Do not use Sharma Traders/R001 as a live sales fixture |
| Snapshot and purchase age | Inventory date is 20 Nov 2026; all 1,000 order-date-plus-age calculations imply that same date | On 10 Dec the snapshot is **20 days**, not 17 days, old. Declare a simulation clock |
| Stock constraints | 16 zero-stock rows; 43 rows with 1–15 units | Check stock before recommending and again at commit |
| Historical quantity exceeds mapped stock | 174/1,000 rows | Repeating the last count blindly fails availability in 17.4% of rows |
| Preferred-brand match | 646/1,000 history rows = 64.6% | Use preferences as a ranking hint, not a reason to discard real purchasing behavior |
| Cadence | Mean 17.77 days | Useful for scale assumptions, not a measured calling frequency for real Marico |
| Due retailers | 85 if defined by mean SKU age; **99** with at least one due SKU; 21 with all SKUs due | The quoted 85% needs its definition. The queue uses per-SKU due status, not mean SKU age |
| Due SKU-history rows | 739/1,000 | A due-only filter does little prioritization; the existing score is useful |
| Calling windows | 40 × 17–19, 29 × 12–14, 19 × 15–17, 12 × 10–12 | Eight-hour union with a 14–15 gap; the evening two hours carry 40% of retailers |
| Gold hint versus P006 history | 22 flagged, 14 with P006 history | Distinguish replenishment from a new-category introduction |
| Oats hint versus P009 history | 13 flagged, 9 with P009 history | Do not treat the hint as proof of previous buying |
| 200 ml trade-up hint versus P002 history | 23 flagged, 12 with P002 history | Current explicit demand can justify a trade-up; historical demand cannot be assumed |
| Billing prices | Exactly 80% of MRP on all 20 SKUs | Use billing price; do not treat the MRP gap as authority for an extra discount |
| Geography | Distributor IDs span distant cities, including D001 | Preserve the supplied mapping; do not substitute a geographically nearest distributor |
| Sellable units | Pieces, sachets and 1 L/5 L packs; MOQ is 1 throughout | No carton conversion exists. Ask for pieces per carton or an explicit total |
| Gold litres | P006 is 1 L and P007 is 5 L, despite the README's simplified 1 L statement | Confirm pack choice for a total-litre request; current replay does this |

### Correcting the order-value comparison

For each retailer, sum `Last_Order_Quantity_Units × Distributor_Billing_Price_INR` across their ten SKU history rows. Divide that sum by `Typical_Order_Value_INR`:

- Mean ratio: **2.7714**, or 277.14%.
- Range: **0.9815–5.8446**, or 98.15%–584.46%.
- The inverse, `Typical_Order_Value / combined latest-SKU value`, averages **0.4173**, with range 17.11%–101.88%. This is where the quoted approximately 42% and 17%–102% figures come from.

The history rows have different dates, so the sum is **not one actual last-order basket**. The discrepancy alone does not prove `Typical_Order_Value` is bad. There is no defensible reason to use it as a hard checkout validator regardless. The current application correctly prices the requested cart from the product sheet; it does not use this field to validate an order.

## 5. Scale and commercial review

### Define the target before sizing infrastructure

The brief says five lakh outlets called per day. The submission reasonably defines this as **500,000 distinct eligible outlets dialed**, with retries counted separately. That is different from 500,000 answered three-minute conversations. The choice changes voice concurrency, quotas, staffing and cost.

Using the workbook's 40% evening concentration and an assumed 180-second connected call:

| Target interpretation / assumption | Evening volume | Average concurrent live voice in those two hours |
|---|---:|---:|
| 500,000 answered conversations/day | 200,000 connected calls | **5,000** |
| 500,000 distinct first attempts/day, 40% answer | 200,000 attempts, 80,000 connected calls | **2,000** |
| Above attempted-outlet target, retry cohorts | Depends on when retries occur and cohort answer rates | Model separately; do not multiply all live sessions by an arbitrary retry factor |

The first calculation is `200,000 × 180 / 7,200 = 5,000`. The second is the same expression multiplied by 0.40. These are average occupancies within a peak window; sub-window bursts, ringing, failover and headroom require more capacity. The draft's approximate 2,250 base live sessions follows its own 1.8× hourly peak and 40% answer assumptions and is not inherently inconsistent with an attempted-outlet target. It should be reconciled with the explicit two-hour model.

Two-to-three attempts per desired connection is an **assumption dependent on answer rates and retry caps**, not a workbook finding. For example, constant 40% answer and up to three attempts gives `1 + .6 + .36 = 1.96` attempts per initially selected outlet and `1 - .6³ = 78.4%` reach. A target of attempted outlets must not silently become a target of successful connections.

### Outlet-universe sanity check

If every outlet is called once per 17.77-day purchase cycle, 500,000 daily unique calls implies **8.885 million outlets** in steady state. This calculation assumes daily operation and one call per cycle; it is a planning scenario, not a consequence of the brief alone.

Marico's official corporate presentation reports **5.8 million reached outlets out of an 11.3 million outlet market**. A roughly 8.9 million modeled universe exceeds the stated reached base. At 5.8 million, 500,000 calls/day implies an 11.6-day call cycle. Explain whether the target involves growth, a broader prospect pool, extra contacts or a higher call frequency. Do not present nine million as Marico's measured current reach. [Official corporate presentation, distribution slide](https://marico.com/investorspdf/Corporate_Presentation.pdf#page=27), checked 10 Dec 2026.

### Specific roadmap dependencies

| Layer | What the roadmap must specify | Present prototype boundary |
|---|---|---|
| Telephony/SIP | New call starts, ring slots, connected media sessions, retry cohorts, carrier status reconciliation and approved synthetic/consented setup | Browser simulates ring/answer; no carrier dialing |
| Speech | STT connection starts, TTS requests/second, streaming latency budgets, codec/region and provider failover | STT is streaming; normal UI defaults to complete WAV; streaming is explicitly selectable |
| Models | Local routine actions, small-model interpretation, larger-model escalation on measured difficult cases, token/cost budgets | Local controls plus configurable provider/model fallbacks; no measured difficulty-based small/large routing policy |
| Languages | State/territory locale routing, native number/product QA, voice and fallback per language | Three workbook languages plus English are wired; 45 preferred-language retailers lack a voice path |
| Order system | DMS/OMS stock/reservation contract, price/version source, idempotent order acceptance, reconciliation, delivery/returns feedback | Workbook/SQLite and an independently committed local distributor simulator |
| Scheduling | Durable jobs, shared rate limits, DNC and complaint recheck at actual dial, missed callbacks and cooldown | Operator-driven in-process selection; useful score but missing claimed campaign gates |
| Quality | Critical-field correctness, false-order/opt-out violations, missed replies, native QA, drift and held-out regressions | Good deterministic tests; incomplete current microphone benchmark and scorer coverage gap |
| Operations | Named task owners, resolution queue, exception age/SLA and stop controls | Tasks persist; assignment/resolution workflow is missing |

At 5,000 live sessions, eight replies per 180-second conversation implies roughly **222 TTS requests/second**, or 13,333/minute, before cache effects and burst/headroom assumptions. Even the draft's 2,250-session base is about 6,000/minute under that assumption. Sarvam's published self-serve Business TTS limit is 4,000 requests/minute; larger negotiated capacity or a different serving plan is therefore an explicit dependency. Quotas apply per account, and connection-start rates differ from simultaneous-session capacity. [Official pricing and rate limits](https://docs.sarvam.ai/api/getting-started/pricing), checked 10 Dec 2026. This is a sizing inference, not evidence about this account's negotiated limits.

### Economics: useful draft, unmeasured outcome

The pack's illustrative ₹35 base variable cost per fulfilled order is arithmetically consistent:

`(200,000 answered × ₹5.92 + 500,000 attempts × ₹0.15) / (200,000 × .20 confirmed × .90 fulfilled) ≈ ₹34.97`.

The speech component uses rates that the official page currently lists as ₹0.49/minute STT and ₹2/1,000 characters for Bulbul v4 Flash. Duration, characters, carrier, model, infrastructure, human workload, conversion and fulfillment remain assumptions. Fixed contracts, taxes, QA, retries, support, failed calls and complaints need a fully loaded comparison. Do not claim profitability merely because call cost is a small percentage of an assumed order value; use incremental contribution after fulfillment, returns and costs.

The controlled pilot already described in the submission is a sound direction. Measure six required dimensions: meaningful engagement/connected call; eligible unique reach and attempts/staff-hour; fulfilled-order conversion/eligible outlet; fulfilled AOV; new-SKU/category penetration; fully loaded cost/fulfilled incremental order. Add opt-outs, complaints, false orders and critical-field accuracy as guardrails. Record the necessary call and provider-usage events first. No commercial uplift has been demonstrated by synthetic replay.

## 6. Claims to preserve and work not required for this prototype

Do preserve the transactional confirmation and outbox design. The eight distributor fault tests cover useful failure modes, including lost acknowledgements, independent receiver acceptance, worker leases, definitive rejection and uncertain outcomes. Atomic stock and money logic should remain in code rather than move into an LLM prompt.

Do preserve identity verification before access to purchase-history replies, DNC checks before ring and again at answer, exact retailer-to-distributor mapping, explicit carton/pack clarification, separate demand gaps and reservations, and no-order outcomes.

Real PSTN/SIP calling, WhatsApp notifications, a production distributor connector, national deployment and production-scale throughput are roadmap items, not necessary additions to prove this brief's simulated prototype. Do not spend remaining demo preparation time building them before resolving F01–F03. Full support for all ten workbook languages is a coverage gap to declare and plan; it should not displace completing Hindi/English and Tamil acceptance unless the evaluator requires all ten in the prototype.

## 7. Recommended completion order

1. **Correct input semantics.** Fix F01 and F02; add meaningful regressions for full spoken-number spans, invalid counts, SKU reference disagreement and corrected read-backs. Preserve current checkout guarantees.
2. **Complete exception policy.** Define ASR uncertainty, discount/human escalation, complaint-plus-callback routing, anger/scope boundaries and durable task reasons. Fix F04–F08/F11 with both order and no-order acceptance cases.
3. **Unify sales decisions.** Choose and label the simulation clock, implement campaign gates, agree on recommendation due/hint behavior, and support clear callbacks in the demonstration languages. Avoid claiming weights/features that are not loaded.
4. **Repair evidence collection, then validate voice.** Close F12, freeze the build, run R064 and R031, compare WAV and PCM on that build, and complete the labeled paraphrased microphone trial set. Record failures and retest affected behavior before repeating the full gate.
5. **Align and package the submission.** Correct test counts, JSON names, language scope and policy claims; present the actual architecture, an assumption-labeled capacity/cost model and a concise demo runbook. Rehearse three peer-selected surprise cases and retain a labeled recorded backup.
6. **Finish repository setup and commit boundaries.** Use a project-root repository, exclude secrets/runtime state, preserve source inputs and separate baseline, reproducible audit and findings commits. Revalidate GitHub authentication before creating/pushing the private remote. The user's requested three-hour commit-date offset is explicitly labeled as metadata; actual review/evidence timestamps remain accurate.

No fixes to production behavior have been made as part of this review. Each acceptance criterion above should become an implementation task; the diagnostic evidence supplies concrete starting cases.

## 8. Git status and handoff

The inherited Git root is `/Users/varunpatil/Desktop`, and its origin belongs to `CampusConnect`. It must not receive Marico commits by accident. Attempting `git init -b main .` in the Marico directory failed with `.git: Operation not permitted`. Separately, `gh auth status` reports the configured GitHub token as invalid. These are execution/authentication blockers, not a completed repository setup.

The prepared `scripts/start_git.sh` initializes only this project, stages explicit source inputs while excluding `.env` and `.runtime`, makes separate baseline/audit/review commits when changes exist, creates a private `marico-ai-call-desk` repository under the authenticated owner, and pushes. It refuses to overwrite an existing mismatched origin. Run it in the Mac's Terminal after authenticating GitHub:

```sh
cd /Users/varunpatil/Desktop/Marico
gh auth login -h github.com
bash scripts/start_git.sh
```

The script applies the requested three-hour offset to author and committer metadata, with `Actual-Commit-Created-At` and `Commit-Date-Offset` trailers in each commit. The review and diagnostic evidence retain the actual work date. The script has not been executed to create commits in this restricted environment.

## Source locators

| Source | Relevant locations |
|---|---|
| Challenge DOCX | Part B functional requirements table and deliverables A–E; Part C data-use rules; Part E surprise-scenario and evaluation tables; Part F approved simulated calling |
| Workbook | README rows 4–9; all records of Retailer_Master, Product_Master, Purchase_History, Distributor_Inventory, Retailer_Preferences and Call_Scenarios |
| `marico/data.py` | Retailer/history projection, snapshot and master-key validation |
| `marico/interpret.py` | `Turn`, `explicit_control`, `callback_preference`, `_local_turn` quantity extraction |
| `marico/providers.py` | `_is_grounded_order`, `_validate_model_turn`, routing deadlines, STT/TTS adapters |
| `marico/engine.py` | `retailers`, `dial`, `_repair`, `_recommend`, `_apply`, `_special`, `turn`, read-back/playback handling |
| `marico/store.py` | Persistent schema, `queue_state`, `dial`, `confirm`, follow-up and activity methods |
| `marico/delivery.py` | Receiver, claim/lease, reconciliation and retry/rejection handling |
| `marico/web.py` | Bootstrap clock, readiness, typed/voice modes, media bridge and language updates |
| `marico/evaluate.py` | `REPLAY_CASES` and `run_case`; all replay calls use text mode |
| `marico/benchmark.py` | `check_trial`, `score`, current-trial requirements and latency coverage |
| `tests/test_benchmark.py` | Synthetic fixture exports used to exercise benchmark logic, not recordings |
| `Marico_Submission_Pack.md` | C.1/C.4/C.5 claimed policy; B sample JSON and scale target; D language/impact assertions |
| `Marico_Validation_Status.md` | Archived voice results and declared remaining release gates |
| Official Sarvam realtime guide | [Message, language and timestamp contract](https://docs.sarvam.ai/api/api-guides-tutorials/speech-to-text/realtime-streaming); language confidence is distinct from transcript correctness |

Review evidence and conclusions apply to the build hash above. Updating application source can resolve or change a finding; rerun the relevant diagnostics and current-build acceptance instead of carrying this review's counts forward unchanged.
