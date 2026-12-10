# Marico AI-Powered General Trade Telecalling: Submission Pack (Deliverables B to E)

**Draft v1 · 9 December 2026**

This pack explains the architecture, business logic, expected impact and roadmap behind the working prototype (Deliverable A). Every figure is labelled with how much evidence supports it:

- **Measured**: produced by the prototype's tests, replays or recorded calls (source: `Marico_Validation_Status.md`, `Marico_Scenario_Replay.json`).
- **Workbook**: read directly from `Marico_Synthetic_Data.xlsx`.
- **Published**: vendor or regulator documentation, linked.
- **[Assumption]**: a planning placeholder chosen by us, to be replaced with pilot data or quotes.

### Where the prototype stands today

| Area | Status |
|---|---|
| Scripted scenarios | **Measured**: 26/26 pass (19 workbook scenarios, 6 brief variations, 1 Tamil checkout) |
| Automated tests | **Measured**: 100 Python tests and 5 JavaScript playback tests pass, including transcript-driven checkout with the four newly supported locales |
| Live microphone orders | **Measured**: Hindi R003 confirmed ₹1,760; Hindi-to-English R064 confirmed and acknowledged ₹3,964. Tamil R031 reached the substitute offer but ended without an order after a misheard "yes" |
| Voice latency | **Measured, below target**: median reply start 1.7 to 4.4 s against a 1.2 s goal; streaming playback added since, not yet re-measured |
| Still open | ₹6,536 R064 reference basket by microphone, Tamil ₹352 checkout by microphone, 24-call benchmark |

---

## B. Product and technology architecture

### Design principle: the model listens, the server decides

The language model only interprets what the retailer said into a strict, typed structure (intent, product words, pack, quantity, edit type, language, callback time). Every decision that touches money or stock is made by deterministic server code: SKU matching, stock checks, prices, cart edits, the read-back text and the order write. This is what lets the agent be conversational without ever inventing a price, a pack or a quantity.

```mermaid
flowchart LR
    R["Retailer (browser call simulator today, phone line in production)"] <-->|"PCM audio over WebSocket"| G["Media gateway"]
    G <--> STT["Speech-to-text: Sarvam Saaras v4"]
    G <--> TTS["Text-to-speech: Sarvam Bulbul v4 Flash"]
    STT --> O["Conversation orchestrator (state machine)"]
    O <--> L["Turn interpreter (LLM, schema-constrained)"]
    O <--> D["Domain services: retailer context, catalogue, recommendations, cart, stock"]
    D <--> DB[("Database: calls, carts, orders, stock ledger, follow-ups, audit")]
    DB --> OB["Order outbox worker"]
    OB <--> DIST["Distributor order system (simulated receiver)"]
    DB --> OPS["Operator desk: queue, transcript, cart, decision trace, order JSON"]
```

### Stack, as built

| Component | Prototype choice | Why |
|---|---|---|
| Voice interface | Browser call desk with ring, answer and hang-up; 16 kHz PCM over a WebSocket; barge-in stops playback immediately | The brief allows simulated calls. A thin transport boundary means a carrier media stream (for example Exotel AgentStream) can replace the browser later |
| Speech-to-text | Sarvam Saaras v4, streaming, code-mixed transcripts, product and pack term hints | Built for Indian languages and Hinglish; supports the 10 workbook languages except where noted below |
| Text-to-speech | Sarvam Bulbul v4 Flash, streamed frame by frame | Low first-audio delay in Indic voices. Assamese synthesis is a gap (Azure Speech is the candidate) |
| Language model | OpenAI `gpt-5.4-mini` by default with structured outputs; Gemini 3.8 Flash and Sarvam chat as configurable fallbacks | Selected on critical-field accuracy first, then latency. One provider interface, so the model is swappable |
| Conversation logic | Python state machine: verify identity, check it is a good time, discuss needs, read back, await confirmation, capture | Each step has explicit rules, so behaviour is testable and auditable |
| Recommendation engine | Deterministic scoring on purchase history, cadence, distributor stock and preference hints (see C) | Explainable; every suggestion shows its inputs on the operator desk |
| Data and integration | FastAPI and SQLite (WAL, atomic transactions); workbook imported with a file hash; versioned order JSON; durable outbox with idempotent delivery to a distributor simulator | The order write, stock decrement and outbox event commit together or not at all |

The typed simulator runs the same orchestrator, cart and checkout code without any API keys, which is how all 26 scenarios are replayed.

### How an order becomes safe to send

1. **Freeze the offer.** Every cart edit bumps a revision. The read-back is generated from the frozen cart: exact SKU, pack, units, price and total.
2. **Prove it was heard.** Checkout stays locked until the browser confirms the full read-back finished playing. An interrupted or truncated read-back cannot be confirmed.
3. **Accept only a clean "yes".** Only a final transcript that began after the read-back counts. "Yes, but make it 15" is an edit, not a confirmation.
4. **Commit atomically.** Re-check price and stock, decrement stock, write the order and the outbox event in one transaction. A repeated confirmation returns the same order.
5. **Deliver reliably.** The outbox worker sends with a stable reference, reconciles lost acknowledgements, and routes rejections to a review queue. Status moves through Captured, Submitted, Acknowledged or Needs review. **Measured**: all 8 fault scenarios (delay, lost ack, worker crash, duplicate, stock and SKU rejection, retry exhaustion) behave correctly.

Sample order record sent to the distributor:

```json
{
  "schema_version": "1.0",
  "external_order_ref": "MO-example-001",
  "retailer_id": "R003", "distributor_id": "D001", "currency": "INR",
  "lines": [
    {"sku_id": "P001", "pack_size": "500 ml", "units": 15, "unit_billing_paise": 17600, "line_total_paise": 264000},
    {"sku_id": "P006", "pack_size": "1 litre", "units": 10, "unit_billing_paise": 16800, "line_total_paise": 168000}
  ],
  "order_total_paise": 432000,
  "confirmation_status": "confirmed",
  "confirmed_at": "2026-11-20T10:10:00Z"
}
```

### Scaling plan: 5 lakh outlets called in a day

**Target definition.** 500,000 distinct eligible outlets dialled per day; retries counted separately.

**Capacity model** (steady-state approximation; all rates are **[Assumption]** until replaced by observed windows):

| Driver | Base case | Retry-heavy stress case |
|---|---:|---:|
| Attempts per day | 5.0 lakh (8-hour window, 1.8x peak) | 8.49 lakh (up to 3 attempts at 55%, 45%, 35% answer) |
| Call starts per second at peak | 31 | 47 (61 with 30% headroom) |
| Concurrent live voice sessions | ~2,250 (40% answer, 180 s talk) | ~3,360 (~4,360 with headroom) |
| Concurrent dial plus voice slots (20 s ringing) | ~2,875 | ~4,300 (~5,590 with headroom) |
| LLM requests per second (8 turns per call) | ~100 | ~186 (~242 with headroom) |
| Unique reach | 40% answered | ~84% answered |

The stress case puts 40% of daily volume in the busiest two hours, informed by the workbook: 40 of 100 retailers prefer the 17:00 to 19:00 window (**Workbook**). Voice media at 2,250 sessions is roughly 36 MB/s raw one way at 8 kHz telephony quality.

**What changes from prototype to scale:**

| Layer | Prototype | At 5 lakh per day |
|---|---|---|
| Call transport | Browser WebSocket | Carrier media streams (8 kHz) via an approved, registered A2P route; carrier status merged with call events |
| Scheduling | In-process queue with score | Durable due-time queue partitioned by distributor/territory; per-carrier and per-region start limits; final DNC check at dial time; automatic slow-down when speech, model or distributor queues back up |
| Media workers | Single process | Stateless media workers, one long-lived session each, autoscaled on live sessions and event-loop lag, drained on deploy |
| Speech and model | Pay-per-call APIs | Reserved vendor quotas sized from the table above; per-language vendor routing; evaluate self-hosted STT/LLM once volumes justify it |
| Orders and stock | SQLite, workbook snapshot | Managed PostgreSQL; stock from the distributor's available-to-promise API or reservation contract; outbox per distributor |
| Operations | Operator desk | Follow-up queues owned by distributor/territory; QA sampling; per-distributor kill switch |

---

## C. Business logic

All rules below are implemented and visible in the operator desk's decision trace. Weights and thresholds are **[Assumption]** pilot starting points.

### 1. When to call a retailer

**Hard gates, checked when the job is created and again just before ringing:**
- Do-not-call flag or any recorded opt-out blocks the call (**Workbook**: 3 of 100 retailers are DNC; R001 is blocked before ringing, **Measured**).
- Only inside the retailer's preferred calling window and desk hours (10:00 to 19:00 IST).
- One campaign attempt per retailer per day, at most one retry on a later day for no-answer. A clear "no" ends the sales call. Busy retailers get a callback only if they ask for or agree to one.
- An open complaint pauses selling until it is resolved.
- Skip retailers with nothing actionable (no due SKU that the distributor has in stock).

**Priority among eligible retailers:** agreed callbacks first, then a 0 to 100 score:
- **50 points, replenishment urgency**: days since last order versus 1.5x their usual purchase cadence, averaged over their two most overdue in-stock SKUs.
- **35 points, value we can actually fulfil**: due units capped at distributor stock, valued at billing price, scaled against the 95th percentile retailer.
- **15 points, stock coverage**: share of due units the distributor can serve.

**Measured**: a fresh workbook run had 17 eligible retailers at 15:00 IST and zero at 19:00 IST; a due callback ranks first; the published score adds up.

### 2. What products to recommend

- **Start from what the retailer says.** If they name a need, serve it first.
- If they ask "what should I order?", rank previously bought SKUs that the distributor has in stock at or above MOQ, and mention the top one with one concrete fact ("last time you took 12 of the 500 ml").
- **If an item is out of stock**, offer one relevant in-stock alternative (same product, equivalent use, nearest pack, preferred brand), state its price, and wait for an explicit choice. **Measured**: R064 accepts Aloe Vera 200 ml for unavailable Parachute 200 ml; Tamil R031 accepts two 500 ml bottles for an unavailable 1 litre (₹352, acknowledged).
- **Never suggest** what the distributor cannot supply. **Workbook**: 16 of 200 distributor-SKU rows are out of stock and 43 are low.
- Unserved demand is logged on the original SKU (requested, available, accepted substitute), giving the distributor a demand-gap signal.

### 3. How much to recommend

`suggested units = round(0.6 x last order + 0.4 x monthly average x cadence days / 30)`, then:
- capped at available distributor stock (net of what is already in the cart);
- skipped if below MOQ or if the retailer says they are well stocked;
- adjusted if the retailer reports shelf stock. **Measured**: R003 says "3 Parachute 500 ml left", the agent estimates a 6-bottle refill and suggests adding 3.
- "Same as last time" repeats the exact prior quantity when stock allows.
- The agent never accepts more than available stock. If short, it offers the available amount and lets the retailer choose (**Measured**: R064 asks for 14 Saffola Oats, accepts 8).
- Colloquial quantities ("ek darjan", "aadha litre") are converted only when exact; "10 boxes" triggers a question for pieces per box rather than a guess.

### 4. When to cross-sell and upsell

- **Only after the primary need is handled**, and **at most one offer per call**. A "no" ends it.
- **Cross-sell** uses the workbook's opportunity hint only when it is consistent with the retailer's history, preferences and current stock. **Workbook**: 77 of 100 retailers carry a hint (Saffola Gold replenishment 22, Parachute 200 ml to 500 ml trade-up 23, Livon/Set Wet 19, Saffola Oats 13); 23 have none, so they get no offer.
- **Upsell** (larger pack) only when it fits the stated need and is good value. **Measured**: R041 asks for five 200 ml bottles (₹420); the agent offers two 500 ml bottles (₹352, more oil for less) and swaps only on acceptance.
- **No offers** during a complaint or when the retailer is clearly in a hurry.

### 5. When to escalate to a human

The agent stops selling and creates a typed follow-up for the right owner when:

| Trigger | Agent behaviour |
|---|---|
| Retailer asks for a person | Acknowledges, creates a human follow-up, ends politely |
| Complaint (for example, a wrong previous order) | Logs it without claiming to have found or fixed it; pauses selling |
| Discount, credit, scheme or delivery terms | States listed billing price and MRP, says terms need distributor review, creates follow-up |
| Two failed attempts to understand a field | Offers a callback or human follow-up instead of guessing |
| Distributor rejects or cannot confirm an order | Order goes to Needs review; stock reservation released once or held pending reconciliation |
| Change requested after the order was committed | Human follow-up (no silent edits to a confirmed order) |
| Wrong person answers | Ends without revealing any purchase history |
| Opt-out | Suppresses all future calls and cancels open callbacks immediately |

---

## D. Business impact assessment

### How each lever moves

| Brief dimension | How the agent moves it | Prototype evidence | Pilot metric |
|---|---|---|---|
| Calling productivity | Thousands of parallel calls, each timed to the retailer's preferred window; humans handle only exceptions | Queue ranks and gates retailers automatically | Eligible outlets attempted per staff-hour (incl. follow-up and QA time); unique reach |
| Retailer engagement | Native-language conversation, remembers their history, calls at their time, honours "call me after 5" | Seven workbook-language voice paths are configured, plus English. Callback tests check the retailer's calling window. | Meaningful conversations / connected calls; callback completion; opt-out rate |
| Order conversion | Suggests the right SKU at the right time from cadence; turns out-of-stock into an accepted substitute instead of a lost line | R064 and R031 substitute flows; quantity capped to real stock | Share of eligible outlets with a fulfilled order (primary); confirmed / connected |
| Average order value | One relevant cross-sell or value upsell per call; quantity suggestion anchored on history | R041 trade-up; R003 shelf-based top-up | Billed value per fulfilled order vs control |
| Assortment penetration | Validated cross-sell hints introduce categories new to the outlet | Hint validation against history and stock | Outlets ordering an SKU new to them in the lookback |
| Cost per order | Variable API and carrier cost replaces most of the per-call human cost | Unit cost model below | Fully loaded cost per fulfilled order |

**Workbook context**: typical order value is ₹5,946 median (₹6,336 mean) across 100 retailers buying 10 SKUs each, with purchase cycles of 4 to 33 days (median 16). Short, regular cycles are what make a cadence-timed call valuable.

**Scale illustration [Assumption]**: if a human telecaller completes around 100 dials a day, 5 lakh daily dials would need about 5,000 telecallers. The agent handles that volume with a much smaller team focused on follow-ups and QA. The real baseline must come from Marico's current telecalling data.

### Unit economics at the 5 lakh target

Per answered call: speech ₹2.67 (3 billed minutes of transcription at ₹0.49/min plus 600 characters of synthesis at ₹2 per 1,000, **Published** Sarvam rates, to re-verify), carrier ₹2.10 (₹0.70/min, **[Assumption]**), model and infrastructure ₹0.35 **[Assumption]**, human follow-up ₹0.80 **[Assumption]**. Total ₹5.92 per answered call plus ₹0.15 per attempt **[Assumption]**.

| Scenario [Assumption] | Answer rate | Confirmed / answered | Fulfilled / confirmed | Daily variable cost | Cost per fulfilled order |
|---|---:|---:|---:|---:|---:|
| Conservative | 25% | 12% | 85% | ₹8.15 lakh | ~₹64 |
| Base | 40% | 20% | 90% | ₹12.59 lakh | ~₹35 |
| Upside | 55% | 25% | 95% | ₹17.03 lakh | ~₹26 |

At the base case, ~₹35 per fulfilled order is under 1% of a ₹5,946 median order. These are variable costs only; a fully loaded comparison adds fixed contracts, QA, taxes and distributor support. The workbook contains no conversion, margin or carrier data, so these ratios are planning inputs, not findings.

### How we would prove it: pilot design

- Randomise eligible retailers between the agent and the current telecalling process, stratified by distributor, language and purchase cadence (or cluster by distributor if teams cannot run both arms independently).
- Same window, hours and outlet pool in both arms; no retailer touched by both.
- Measure fulfilled orders (not just confirmed), including cancellations and returns.
- Size the sample from the baseline conversion and the smallest lift worth deploying for.
- **Success** = higher incremental contribution per eligible outlet than the control, after costs, with exact order accuracy on audited calls and no consent failures.

---

## E. Future roadmap: prototype to production

### Staged rollout

| Stage | Volume | Go/no-go gate |
|---|---|---|
| 0. Prototype (now) | Synthetic data, browser calls | 26/26 scenarios ✅; R064 ₹6,536 and Tamil ₹352 by microphone; 24-call benchmark with ≥23 exact outcomes and zero hard-rule violations; latency at median ≤1.2 s and p95 ≤2.3 s |
| 1. Operations pilot | 1 distributor, ~100 to 500 consenting outlets, 1 to 2 languages | Exact order accuracy on audited calls; distributor stock and order integration live; follow-up ownership working; baseline measured |
| 2. Regional rollout | 5,000 to 25,000 outlets/day, several distributors and languages | Order reconciliation, no double submissions, staff workload sustainable, native-listener sign-off per language |
| 3. Scale trial | 50,000 to 1 lakh outlets/day | Approved peak load test, carrier status reconciliation, cost and rate-limit recovery at measured mix |
| 4. National | 5 lakh outlets/day | Validated vendor quotas, commercial value vs control, per-distributor stop control |

### What production needs

**Integrations**
- Distributor DMS: live available-to-promise stock, order acceptance API with idempotent references, delivery and fulfilment feedback.
- Marico retailer master, pricing and schemes as the source of truth instead of the workbook.
- Carrier: registered A2P voice route, media streaming, live transfer to a human where staffed.

**Compliance and trust**
- TRAI rules for automated calls, recipient preferences and DNC registry sync; purpose-specific consent; disclosure that the caller is an AI assistant. ([TRAI regulations](https://trai.gov.in/node/3199), [preference registration](https://www.trai.gov.in/preference-registration))
- DPDP-aligned data handling: minimum data, no raw recordings by default, access control, audit and retention policy.

**Quality**
- Per-language sign-off with native listeners (greeting, brand names, numbers, prices, correction, confirmation). Assamese needs a synthesis vendor.
- Latency engineering to reach the 1.2 s median: streaming synthesis (built, not yet measured live), regional hosting, model choice per language.
- Continuous QA sampling and a regression suite fed by real misunderstanding cases.

**Learning loop**
- Tune quantity weights, scoring weights and cross-sell rules against real reorder and fulfilment outcomes.
- Use logged demand gaps to improve distributor stocking.
- Evaluate self-hosted speech and models once volumes and measured costs justify it.

**Operating model**
- Named owners for complaints, callbacks and order exceptions per distributor/territory, with queue-age targets.
- Distributor relationship: the agent extends the distributor's reach rather than bypassing it.

---

## Assumptions register

| Assumption | Value used | Replace with |
|---|---|---|
| Daily calling window | 8 hours, 1.8x peak | Observed hourly eligible windows |
| Answer rate | 40% base (25 to 55% range) | Pilot data |
| Connected talk time | 180 s (144 s stress case) | Pilot call logs |
| Model turns per call | 8 | Prototype and pilot logs |
| Carrier cost | ₹0.70 per connected minute | Carrier quote |
| Per-attempt cost | ₹0.15 | Carrier quote |
| Model and infra cost | ₹0.35 per connected call | Usage logs |
| Human follow-up cost | ₹0.80 per connection | Ops costing |
| Confirm and fulfil rates | 20% and 90% base | Pilot data |
| Human telecaller output | ~100 dials per day | Marico baseline |
| Scoring weights 50/35/15, quantity weights 0.6/0.4, retry policy | As stated in C | Tuned on pilot outcomes |
| Sarvam speech rates | ₹0.49/min STT, ₹2 per 1,000 chars TTS | Re-check [Sarvam pricing](https://docs.sarvam.ai/api/getting-started/pricing) before submission |
