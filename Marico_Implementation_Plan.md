# Marico AI-Powered General Trade Telecalling

**Revised implementation specification and acceptance plan**  
8 December 2026

## 1. The product we will submit

Build an outbound voice agent that rings a synthetic retailer, speaks their preferred language, understands what the shop needs, and records an accurate distributor order after explicit spoken confirmation. A person must be able to answer the simulated call, speak freely, interrupt, change quantities, and ask questions. The operator should be able to inspect how the agent selected a recommendation, which stock it consulted, what the retailer heard, and what was saved.

The live demonstration opens with a blocked call to R001 and moves to an unscripted order for R064. An evaluator can switch languages, interrupt the read-back, or ask for a different pack and see the corrected cart, a new spoken summary, and a single matching order. Show the distributor what demand could not be served. Keep R003 as the first working integration fixture and R031 as the Tamil demonstration.

| Required deliverable | Concrete submission evidence |
|---|---|
| Working prototype | Runnable application, first-run instructions, synthetic outbound queue, two-way voice, live order supervisor, downloadable order JSON, and searchable call outcomes |
| Product and technology architecture | Component and event-flow diagrams, voice/provider choices, data model, confirmation transaction, distributor integration contract, and capacity model for 5 lakh outlets called in a day |
| Business logic | Implemented call scheduling, replenishment ranking, quantity recommendations, cross-sell and upsell policy, callback and escalation rules, with traceable examples |
| Business impact assessment | Pilot design, metric denominators, unit-economics assumptions and sensitivity, and evidence from prototype tests |
| Future roadmap | Approval and integration dependencies, staged rollout gates, load-test results for the simulator, and vendor capacity still to be verified |

The rubric gives 65% to a working prototype, conversation quality, and business logic. Protect time for voice testing and live rehearsal. Use the operator screen to make results legible in the room.

### Submission boundary

The default deployment uses browser microphone and speaker audio to simulate outbound calls, as permitted in the brief. The simulator must exercise ringing, acceptance or no answer, and call completion. The workbook’s `TEST-xxxx` identifiers never leave the simulation as telephone destinations. The distributor adapter uses a simulated endpoint with actual acceptance and rejection behaviour. Phone transport can be enabled for a separately approved, consent-based test with a real provider account and an allow-listed number. The default demo remains independent of carrier provisioning.

Use the supplied Word brief and the matching-size workbook in the project folder for the requirements below. The attachment’s Excel bytes could not be downloaded directly during the initial analysis. At import, record the input file hash and display the resulting dataset revision so each demonstration and test is reproducible.

## 2. Architecture and implementation choices

```mermaid
flowchart TD
    A["Browser call simulator / approved phone adapter"] <--> B["Live media gateway"]
    B <--> C["Streaming speech recognition and synthesis"]
    B <--> D["Conversation orchestrator"]
    D <--> E["Structured LLM turn interpretation"]
    D --> F["Retailer, catalogue and order services"]
    F <--> G["Database and audit events"]
    G --> H["Order outbox and distributor adapter"]
    G --> I["Operator view and exports"]
```

| Layer | Implementation decision |
|---|---|
| Browser and media | A single HTML/JS page served by FastAPI with ring/answer and operator views. Start with Pipecat SmallWebRTC, its browser client and the Sarvam adapter. Keep a small transport boundary around audio and playback events. Choose one live transport by the end of the day-one spike. |
| Backend | Python, FastAPI, Pydantic schemas, versioned SQL migrations, and an asynchronous media loop. Keep scheduler, domain services, storage, and providers in one deployable application. |
| Speech recognition | Sarvam Saaras v4 streaming with adaptive language detection, code-mixed final transcripts, and a curated list of product and pack terms. |
| Speech synthesis | Start with Bulbul v4 Flash, stream each validated utterance, and measure first audio and cancellation in the chosen adapter. Compare an available v3 voice only if v4 Flash struggles with the tested terms. Azure Speech is the candidate for Assamese synthesis once the core voice path is stable. |
| Turn model | Use one schema-constrained interpreter behind a provider interface. Bring up whichever primary account is available, then run a short comparison of Gemini 3.8 Flash at `LOW` and GPT-6 Luna at `none` or `low` if both are accessible. Use the same labelled corrections, negations, pack requests and language switches. Select on critical-field accuracy first, then latency. Keep one model in the demo. |
| Storage | SQLite with foreign keys, WAL, a bounded busy timeout, and explicit write transactions for the single-instance prototype. Use PostgreSQL for a multi-instance pilot with concurrent reservations and dispatch workers. |
| Integration | A versioned distributor contract, durable order outbox, and a simulated receiver with idempotency and independently queryable delivery receipts. Exotel AgentStream is the reference phone adapter. |

Verify account access, model settings, audio formats, and the browser network during the integration spike. Keep credentials in the backend. Test localhost first and an HTTPS demo URL only if needed. If Pipecat cannot provide a reliable completion event for the exact read-back in the available spike, switch to the controlled PCM WebSocket and browser playback queue. Confirm the fallback’s playback behavior before proceeding and carry only the selected live transport into the submission. Google documents `LOW` for Gemini 3.8 Flash and rejects `MINIMAL`. [Pipecat transport documentation](https://docs.pipecat.ai/client/concepts/choosing-a-transport) · [Sarvam Pipecat guide](https://docs.sarvam.ai/api/integration/pipecat-production-guide) · [Gemini 3.8 Flash](https://docs.cloud.google.com/gemini/platform/models/gemini/3-8-flash) · [OpenAI Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs)

### Suggested module layout

```text
marico-telecalling/
  api/                    HTTP routes and authenticated WebSockets
  domain/                 scheduling, SKU resolution, cart, confirmation, fulfilment
  conversation/           turn schemas, policy, localized response templates
  media/                  sessions, audio framing, playback, browser/carrier adapters
  providers/              speech and model clients, distributor adapter
  persistence/            migrations, import, repositories, outbox worker
  web/                    call simulator and operator views
  tests/                  unit, integration, audio fixtures, end-to-end and load
  docs/                   setup, architecture, pilot assumptions and measured results
```

The domain must run without network credentials. Tests can feed final transcripts or scripted provider events through the same orchestrator used by live voice. Keep the live and test entry points visibly identified, with testing controls disabled in the public demo.

## 3. Workbook import, data model and fixture setup

### Import contract

1. Import by sheet and column name with a typed reader. Trim text, normalize Unicode for matching, parse order and snapshot dates explicitly, and normalize empty fields. Store monetary fields as integer paise using decimal arithmetic. Preserve original product labels and row provenance.
2. Validate retailer, preference, SKU, synthetic contact and transaction IDs. Enforce unique retailer–SKU history and distributor–SKU inventory. Validate relationships, positive MOQ, nonnegative stock, positive billing price, supported calling windows, valid language mapping, and typed boolean DNC. Parse the numeric stock as the authority and flag conflicts with the descriptive stock status. A missing inventory row is an unknown stock state and blocks that SKU from recommendation and checkout.
3. Record source digest, sheet and row counts, date range, import timestamp, warnings, and a dataset version. Import into a fresh revision transactionally. Protect existing order and audit records. Re-importing the same hash should be harmless. If a later snapshot is activated, keep existing orders bound to their original revision and route stock discrepancies through reconciliation.
4. Initial fixture assertions are 100 retailers, 20 SKUs, 1,000 history rows, 200 inventory rows, 100 preferences and 19 scenario rows. Assert these in a fixture test and report dataset differences at import. Two README discrepancies are known. It says 100 inventory rows and 20 scenarios. On both stock and history, the synthetic reference date is 20 November 2026.
5. Configure a simulation clock in IST with selectable scenarios. Keep UTC timestamps for persisted calls and audit events, with explicit display timezone. Freeze the clock for automated tests. Reset by provisioning a new isolated sandbox or seeding a separate demo database. Preserve a successful run’s evidence.

| Data group | Key fields and invariants |
|---|---|
| Master data | `retailer(id, distributor_id, contact_id, ...)`, `preference(retailer_id, …)`, `sku(id, brand, pack, selling_unit, moq, billing_paise, mrp_paise)`, `purchase_summary(retailer_id, sku_id, …)` |
| Snapshot and demo stock | `inventory_snapshot(revision_id, distributor_id, sku_id, source_units, source_date)` plus a mutable demo balance isolated per sandbox and seeded from the source. Keep a stock movement audit. |
| Campaign and contact | `contact_policy`, `call_job`, `call_session`, `turn_event`. Preserve attempt status, call reason, scheduled times, preferred and active language, and DNC source. Disallow multiple active calls for a retailer within the same sandbox. |
| Cart and offer | `cart_line` with a unique call–SKU key, cart revision, pending clarifications, and `order_offer` with immutable exact lines, total, currency, playback ID, version, and a validity deadline. |
| Order and handoff | `sales_order`, immutable `sales_order_line`, `stock_movement`, `outbox_event`, and a distributor acknowledgement or resolution record. Use foreign keys and unique call and external reference constraints. |
| Exceptions and demand | `follow_up` for a callback or human case, `contact_suppression` for durable opt-outs, `market_signal` for the retailer’s reported insight, and `demand_gap` for an explicit request that exceeded mapped stock. Each carries a reason and the call ID. |

Use retailer IDs for all joins and enforce the retailer’s mapped distributor server-side. Store names are labels and can repeat. The workbook has no complete previous baskets, verified fulfilment outcomes, retailer inventory feed, retailer-specific tax or promotion rules, or carton conversions. Model each missing source explicitly. Show billing totals as illustrative, and avoid offering a promotion, delivery time, invoice tax total, or complaint resolution without an approved source.

## 4. Business decision rules

### Calling and callbacks

- Block workbook DNC and any recorded opt-out at job creation **and immediately before ringing**. An opt-out suppresses already queued callbacks and campaign jobs. A callback permission concerns the requested callback, subject to applicable controls, and does not override suppression. Keep different fields for preferred time, willingness to talk now, campaign calling eligibility, and order confirmation.
- For scheduled calls, apply the preferred window and campaign operating hours in IST. Use a per-retailer cooldown, a per-distributor budget, and a uniqueness constraint for active jobs. Seed the simulator with time-window and retry policies as configurable assumptions. Start with one campaign attempt per retailer per day and at most one retry on a subsequent eligible day for a no-answer or network failure. A clear decline ends the sales call. Busy retailers receive a callback only if they request or agree to one.
- An open complaint routes the retailer to a service follow-up and pauses campaign selling until the case is closed. Give each case an accountable distributor or territory owner and an internal target. Speak a callback commitment only after a usable time has been agreed. Suppress promotional offers during a complaint or an explicitly hurried call.
- A callback must store a usable date and time or a bounded interval. For “after five,” ask a short question if the day or usable overlap is unclear. Confirm the interpreted window aloud. Resolve conflicts with operating hours before scheduling. A wrong contact closes the call without disclosing history or guessing the correct number.
- Rank approved callbacks first, then campaign jobs inside their preferred windows. Use a 0–100 initial score weighted 50% by replenishment urgency, 35% by estimated value that can be fulfilled, and 15% by distributor stock coverage. Urgency is the average of the two highest eligible in-stock `clip(days_since_order / (1.5 × preferred_frequency_days), 0, 1)` values, using one if only one applies. Estimate due units using the quantity prior below before contacting the retailer. Value is the sum of stock-capped due units at billing prices, normalized against the callable retailers’ snapshot P95 value and clamped to 0–1. Stock coverage is the ratio of stock-capped due units to unconstrained due units across due SKUs. Define a due SKU as one at or above its retailer cadence. Skip campaign jobs with zero actionable in-stock due lines. Treat zero denominators as zero. Use least recently attempted and retailer ID as stable tie-breaks. Show the inputs, reasons and resulting eligible count from the actual implementation. Treat the cadence, weights, and retry thresholds as pilot assumptions.

### Replenishment, quantity and assortment

| Decision | Rule and rationale |
|---|---|
| What to recommend | Start from what the retailer says. For “what should I refill,” rank previously bought SKUs with current distributor stock at or above MOQ. Mention the highest-ranked relevant item and one concrete history fact if useful. Ask about the retailer’s shelf stock when their need is uncertain. |
| How much to suggest | Use `round_half_up(0.6 × last_units + 0.4 × monthly_average_units × cadence_days / 30)` as an initial prior. Limit a suggestion to available stock, taking existing draft quantities into account for additive changes. If the estimate is below MOQ or the retailer says they are well stocked, skip the suggestion unless the retailer initiates the purchase. If the retailer provides a shelf quantity for the exact SKU, use it to guide the conversation and record it as retailer-reported. Tune the weights against real reorder and fulfilment outcomes after the pilot. |
| “Repeat last time” | Repeat a clearly identified SKU and pack at its exact previous quantity if current stock allows. A request for the whole prior order needs a specific SKU selection because the workbook lacks basket IDs. If stock is short, present the available amount or an alternative and let the retailer choose. |
| Cross-sell | After the primary need is handled, offer at most one relevant in-stock item. Validate workbook opportunity tags against history, preference and mapped stock before using them. A previous purchase from another category is a basket cross-sell. A new SKU is an assortment trial and needs a stronger stated reason, such as a validated hint plus a preferred brand or direct retailer interest. A refusal ends the offer. |
| Upsell | Offer a larger pack only when it matches the retailer’s need or a relevant preference hint. Read comparable prices or units accurately. Wait for acceptance before changing the cart. |
| Alternatives | Rank matches by product identity, equivalent use, pack size and retailer preference. Offer one relevant option. Clearly name a different variant or pack, state its price, and wait for explicit selection. R064 may choose Aloe Vera 200 ml in place of the unavailable original. R031 may choose two 500 ml bottles when the 1 L pack is out. Record the original request even if an alternative is accepted. |
| Unknown price, discount or delivery | Read the listed billing price and reference MRP as distinct values. State that additional terms need distributor review. Create a human follow-up if requested. |

Expose recommendation explanations such as last quantity, recency, and available units in operator view. Use the same scoring service on live and test paths. The synthetic dataset supports policy testing and demonstration, with limited evidence for forecasting purchase intent or measuring uplift.

Record a demand gap only after the requested SKU, pack, and quantity are unambiguous. Store the original request, stock at check time, reason, accepted original quantity if any, and any accepted substitute as a separate SKU. Deduplicate repeated checks of the same request and retain the final disposition on call closure. For R064, show ten requested units of unavailable `P002`, its accepted `P005` alternative, and the six-unit `P009` shortfall if eight of 14 are accepted. Keep the units on the original SKU and distinguish unmet original demand from recovered demand. This is an inventory planning signal and needs fulfilment data before it can support a lost-sales estimate.

## 5. Conversation, order and confirmation

### State and transitions

```mermaid
stateDiagram-v2
    [*] --> Ringing
    Ringing --> VerifyIdentity: "Answered"
    Ringing --> Closed: "Declined / busy / no answer"
    VerifyIdentity --> ShopDiscussion: "Identity and availability established"
    VerifyIdentity --> Closed: "Wrong recipient / declines"
    ShopDiscussion --> ReadBack: "Complete valid cart"
    ReadBack --> AwaitConfirmation: "Latest audio playback completes"
    ReadBack --> ShopDiscussion: "Interrupt / edit / ambiguity"
    AwaitConfirmation --> ShopDiscussion: "Edit / uncertainty / stock changed"
    AwaitConfirmation --> Captured: "Explicit confirmation and atomic write"
    ShopDiscussion --> Closed: "Callback / escalation / decline"
    AwaitConfirmation --> Closed: "Cancel / disconnection"
    Captured --> Closed
```

Opt-out, disconnect, and human requests are handled from any active state. On answer, introduce the AI assistant and verify the outlet or authorized representative with a short exchange. Ask whether it is a good time. Before verified acknowledgement, keep history, basket suggestions, and private sales context out of responses and out of the model context. Start in the preferred language, then carry the same cart and identity across language changes.

Use one short question at a time. In Hindi, the opening can be “नमस्ते जी, मैं Marico का AI sales assistant बोल रहा हूँ। क्या Mahalaxmi Agency से बात हो रही है?” After verification, ask if they have a minute and mention one relevant fact. Validate aliases such as “aadha litre,” “chhota Parachute,” and “Saffola five-litre can” against the catalogue. Echo the specific pack or quantity when speech could mean 15 or 50, three or 30, or when a relative edit could be heard as a replacement. Speak SKU names, quantities and prices from matched server data. A word or digit present elsewhere in the context is not evidence that it belongs to the current SKU.

### Turn and command design

Use a strict `TurnInterpretation` schema with intent tags, referenced product text, pack and quantity text, edit operation, explicit confirmation signal, requested language, callback expression, and unresolved points. Include source excerpts that support critical fields. Limit the model to current call context and a small set of plausible SKUs or trusted service results. Use deterministic IDs, separate raw and normalized quantities, and validate critical spans against the final transcript. A model’s confidence rating alone does not authorize a mutation. Missing or conflicting evidence triggers a focused clarification. Test this with accent, noisy speech, and bilingual negation.

Apply deterministic precedence. Opt-out ends sales contact and persists suppression. Verified identity precedes exposure of purchase data. A human request or a clear pause/callback request interrupts selling. Changes, conditions, and negation supersede an affirmative phrase in the same turn. An utterance such as “Yes, but make it fifteen” amends the draft and starts a new read-back. “Yes, I can talk” establishes availability and leaves the order state untouched.

| Domain command | Ownership and side effect |
|---|---|
| Identify, resolve product, quote, recommend | Server derives retailer and distributor from the authenticated session. Catalogue lookup normalizes brand aliases and pack expressions, then returns exact choices or requests clarification. Read paths have no side effect on inventory. |
| Apply cart edits | Typed operations include set, add relative quantity, remove, and cancel. “Make it 15” sets 15. “Add five more” increases the existing line by five. Apply clearly supported edits, retain unresolved lines as pending, and block checkout until each is resolved or explicitly dropped. |
| Prepare read-back | Canonicalize the cart, compute total, and freeze a quote containing SKU, pack, units, unit price, line total, currency, and cart revision. Render the spoken summary from that object. The summary states full line items, the total, and a clear request to place the order. |
| Accept confirmation | Internal to the orchestrator. Check the eligible final utterance, finalized read-back playback, current revision, current call state, and duplicate-event history. Persist with the transaction below. |
| Record callback, complaint, human request, opt-out, demand signal | Persist typed records with distinct outcomes. Escalation is a real queue item in the simulator. A complaint can be captured without asserting that a phantom prior order was found or the issue resolved. |

Quantities are positive integers in selling units by commit. Parse forms such as “एक दर्जन” into 12 when their meaning is unambiguous. Use exact integer millilitres or grams for pack conversion. Clarify pack selection when “10 litres” matches both 1 L and 5 L Saffola Gold. For “two boxes,” accept a known retailer-agreed conversion after reading back the piece count, or ask for pieces directly. Fractional selling units, ambiguous “a few more,” mixed units, and large quantities require clarification when they cannot be resolved exactly. Preserve the retailer’s request when stock is short, then revise only after agreement.

### Reliable checkout

1. **Freeze the offer.** Every edit bumps `cart_revision`. Bind an offer to this revision, an immutable normalized quote, and an audio generation ID. A new semantic edit, unresolved clarification, expiry, change of language before confirmation, or interruption of the summary invalidates the active offer.
2. **Verify playback.** The selected browser transport must acknowledge completed playout of the exact read-back generation or, on an approved phone route, supply a confirmed matching carrier playback marker. A synthesis-complete, media-sent, or generic bot-stopped event alone is insufficient. If the active transport cannot supply reliable evidence, leave checkout disabled until it can. Cancel pending playback on interruption and discard late or duplicate markers for cleared generations.
3. **Verify the final utterance.** Only a turn that began after the current read-back completed is eligible to confirm it. Use the complete final transcript, not an interim “yes.” Require an affirmative directed at placing this order, without an amendment, condition, or negation. A trustworthy “no,” “wait” or equivalent can interrupt even as a single word. Apply a second language-aware check to short or high-risk utterances, and ask again if the evidence disagrees. Deduplicate finalized events.
4. **Commit atomically.** Within one SQLite `BEGIN IMMEDIATE` transaction, look up any previously committed result for the call and deduplication key. For a new commit, check the active offer, connection state, exact revision, latest billing prices, and stock. Conditionally decrement demo availability only if every requested line still fits, in stable SKU order. Insert immutable order and lines, the confirmation reference, stock movements, and an outbox event. On any failure, roll back all writes. If price or stock changed, capture the reason and require a fresh spoken read-back after the retailer chooses an updated cart. A conflicting idempotency retry returns an explicit conflict. SQLite WAL allows concurrent readers with a single writer, making this suitable for a single-instance prototype. [SQLite transactions](https://www.sqlite.org/lang_transaction.html) · [SQLite WAL](https://www.sqlite.org/wal.html)
5. **Communicate the actual outcome.** Say the order was captured only after commit. A dropped call before commit leaves no order and no stock movement. If the connection drops after commit, the existing order remains queryable and a replay returns the same order. Once commit succeeds, an immediate request to correct it becomes a human follow-up in the prototype. The backend records acknowledgement later or shows a pending/rejected handoff.

Use per-call event serialization and a database-level final check. A stall or crash near commit is handled by reading the durable result before retrying. Keep networking calls outside the order transaction.

## 6. Live audio and multilingual behavior

### Audio pipeline

1. Preflight microphone, playback, backend readiness, speech access and model access. Ask for permission through the browser’s answer interaction. Resume the browser audio context after the user gesture. Display mic activity and listening/speaking indicators.
2. Use the SmallWebRTC client for browser media, with mono speech audio fed to the recognizer at a supported sample rate. Under the PCM fallback, use an AudioWorklet, proper resampling to 16 kHz signed PCM, and a bounded browser playback queue. Pass the negotiated 8 kHz PCM through an approved phone adapter as applicable. Run speech input during playback for interruption and test echo cancellation with both a headset and speakers.
3. Use speech-start and partial events for UI and interruption. Process only final events for the cart, callback or confirmation. Start VAD tuning around 500–650 ms of ending silence and test conversational pauses, isolated numerals, hesitation, and long utterances. If tuning clips a word, increase the window. Recognize an isolated rejection or correction without a blanket minimum word count. Set finite audio queue and utterance durations. A queue overflow, invalid chunk, or dropped connection invalidates the active read-back and leaves the draft uncommitted.
4. Stream validated speech output, with one generation token per response. On genuine interruption, stop local playback immediately, clear queued output at the transport, and cancel active synthesis. Ignore audio from previous generations. A background sound or the assistant’s own echo should never complete an order.
5. Use an adaptive interim transcript for captions, final code-mixed transcript for meaning, and explicit language commands for switching. Allow whole-turn detection to change the response language after clear evidence. A brand name or borrowed word alone leaves the active language intact. Persist ordered items and open clarifications across switches.
6. Render prices, units, exact order lines and confirmation prompts from localized templates and canonical data. Use the model to interpret natural retailer speech and choose suitable response acts. Keep greeting and repair phrases varied but brief. Use native script for Indic synthesis, with curated brand and pack pronunciations. Test numbers heard by a human, not by transcribing the TTS output alone.

Saaras v4’s documented protocol provides final and partial events, 8/16 kHz linear PCM, configurable endpointing, and terminology hints. Bulbul can stream PCM at supported sample rates. Exotel’s PCM, mark and clear events map to the same media interface. [Saaras realtime protocol](https://docs.sarvam.ai/api/api-guides-tutorials/speech-to-text/realtime-streaming) · [Bulbul HTTP streaming](https://docs.sarvam.ai/api/api-guides-tutorials/text-to-speech/streaming-api/http-stream) · [Bulbul WebSocket](https://docs.sarvam.ai/api/api-guides-tutorials/text-to-speech/streaming-api/web-socket) · [Exotel media protocol](https://developer.exotel.com/docs/agentstream/websocket-protocol)

### Language acceptance

The release gate is verified Hindi/Hinglish voice, mid-call switching to Indian English, and a live Tamil call. The workbook also lists Gujarati, Marathi, Telugu, Kannada, Malayalam, Bengali, Odia, and Assamese. Configure the provider mappings and label each locale as live-verified, fixture-tested, provider-supported only, or unavailable. For each exercised language, use samples with a greeting, brand, quantity, money, a correction, and confirmation or refusal. Require native-listener sign-off before enabling a locale for a pilot. Assamese recognition has a Saaras route. Its synthesis remains a coverage gap until an Azure voice passes the same validation. In the simulator, explicitly route unsupported locales to a matching-language follow-up or let the evaluator agree to a supported language. [Bulbul language mapping](https://docs.sarvam.ai/api/api-guides-tutorials/text-to-speech/how-to/set-the-language) · [Azure Speech voice support](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/language-support?tabs=text-to-speech)

### Degradation behavior

| Failure | Expected behavior |
|---|---|
| Mic blocked or device absent | Show a setup state with device recovery. Offer a clearly labelled text mode through the shared orchestrator for diagnostics and demo recovery. Keep text evidence separate from the live voice result. |
| Speech is silent or unintelligible | Ask once for the missing field. After a second unsuccessful repair, offer a callback or a human follow-up. End safely if there is no response. |
| Speech/model provider times out | Use a pre-generated interruption message in the current language where available. Allow one bounded recovery when the call can safely continue. Protect the cart and require a new summary before confirmation. |
| TTS fails during read-back | Invalidate the offer and regenerate the whole summary if recovery succeeds. Keep the order unconfirmed if playback never completes. |
| Connection drops or audio events arrive late | End the session, cancel stale generations, record whether the order already exists, and expose a safe retry/callback outcome. |
| Stock or distributor service unavailable | Flag the current limitation, preserve safe draft context, and offer follow-up. A distributor timeout after order capture leaves the integration outcome pending until reconciled. |

## 7. Interface and distributor integration

| Interface | Contract |
|---|---|
| `GET /health/live` and `GET /health/ready` | Alive and ready are distinct. Readiness checks versions, DB, and configured capabilities. A separate operator preflight connects to providers once before a live run. |
| `GET /v1/retailers` and `POST /v1/call-jobs` | Browse synthetic fixtures and enqueue with a client idempotency key. The server independently applies contact rules and returns the recorded scheduling decision. |
| `POST /v1/calls/{id}/answer` and `POST /v1/calls/{id}/hangup` | Explicit simulator events. Issue a short-lived, single-session media token and check origin and ownership. Bind the transport to the session. |
| Selected media adapter | Pipecat uses an offer/answer signaling endpoint with call-scoped credentials. The PCM fallback uses `WS /v1/calls/{id}/media` with media and control framing. Either adapter maps to the same server events for connection, active-generation playback completion, interruption, and disconnect. Only validated, expected events may advance checkout. |
| `GET /v1/calls/{id}`, `GET /v1/orders/{id}`, and `GET /v1/follow-ups` | Operator evidence and outcome. Include demand gaps in the call detail. The UI displays server decisions and exports only persisted orders. |
| Distributor receiver | Accept a versioned order with a stable external idempotency reference. Acknowledge or return a typed error. Provide lookup by external reference to resolve uncertain writes. |

Keep the operator view to a ranked call list with visible DNC blocks, a transcript and active cart, and an outcome panel. Highlight exact cart edits and concise reason codes such as `STOCK_LIMIT`, `READBACK_INVALIDATED`, and `PENDING_DISTRIBUTOR_ACK`. Show original requested SKU and quantity, accepted substitute or reduced quantity, follow-up tasks, and persisted JSON in the outcome panel. Display the current action to resume a stalled session. Give the evaluator a separate ring/answer role view so they can speak freely.

An approved phone adapter uses a carrier call ID for correlation, an expiring call-scoped stream token and the carrier’s supported callback authentication. Merge status callbacks with media events idempotently. A carrier status of “completed” means the call ended, so derive the sales outcome from stored conversation events. Use Exotel’s direct Connect Voice AI path for answer-to-bot calls. Use Connect with Flow and its agent routing when a staffed live transfer is in scope. A test account and specific carrier route must pass media and handoff checks before they appear as live capabilities in the submission. [Exotel direct voice API](https://developer.exotel.com/docs/agentstream/connect-voice-ai) · [Exotel voice flow](https://developer.exotel.com/docs/agentstream/connect-voice-ai-flow)

### Distributor order payload

```json
{
  "schema_version": "1.0",
  "external_order_ref": "MO-example-001",
  "retailer_id": "R003",
  "distributor_id": "D001",
  "currency": "INR",
  "lines": [
    {"sku_id": "P001", "pack_size": "500 ml", "units": 15, "unit_billing_paise": 17600, "line_total_paise": 264000},
    {"sku_id": "P006", "pack_size": "1 litre", "units": 10, "unit_billing_paise": 16800, "line_total_paise": 168000}
  ],
  "order_total_paise": 432000,
  "confirmation_status": "confirmed",
  "confirmed_at": "2026-11-20T10:10:00Z"
}
```

Insert the outbox record alongside the confirmed order. A worker claims pending records and sends the same external reference on each attempt. Treat temporary errors as retryable with bounded backoff. Look up the reference after an uncertain timeout. Route permanent rejections to a resolution queue. The simulator must demonstrably handle duplicate sends, rejected SKU or stock, and delayed acknowledgement. Report `CAPTURED`, `SUBMITTED`, `ACKNOWLEDGED`, and `NEEDS_REVIEW` separately. Source-of-truth stock for a pilot must come from the distributor’s available-to-promise service or an agreed reservation contract. Reserve or allocate under that contract, reconcile accepted orders and releases, and require a human workflow for discrepancies. A locally decremented spreadsheet snapshot is appropriate for the demo inventory ledger.

## 8. Test plan and release gates

### Cover every supplied scenario

| Scenario | Required observable result |
|---|---|
| CS01 Interested retailer | Correct product, pack, quantity and total confirmed. One order row and one outbox event. |
| CS02 Busy retailer | Requested time resolved or clarified, callback persisted, no order. |
| CS03 Out-of-stock SKU | No unavailable line added. Offer a relevant checked alternative only if one exists. |
| CS04 Quantity changed | Replacing 10 with 15 produces 15, with no additive or stale-quote error. |
| CS05 Language switch | Hindi to English changes response language and preserves cart state and references. |
| CS06 Prior order complaint | Issue captured and human follow-up visible. Conversation makes no unsupported claim about the old delivery. |
| CS07 Box versus piece | Ask for a piece conversion or a direct unit count. Use no guessed case size. |
| CS08 Discount request | Billing total remains from catalogue. Unavailable discount is escalated if requested. |
| CS09 Not interested | Close politely with no order and no new sales pitch. |
| CS10 Human request | One handoff task recorded with the relevant context and no new order. |
| CS11 Ambiguous quantity | “A few more” produces a clarifying question and an unresolved field. |
| CS12 SKU ambiguity | “Small Parachute bottle” prompts a concise product or pack clarification. |
| CS13 Quantity exceeds stock | State the available quantity, obtain agreement before revising, and keep confirmed quantity within stock. |
| CS14 Cross-sell | Make one relevant suggestion and accept refusal without modifying the cart. |
| CS15 Wrong retailer | End or verify safely. No purchase-history or sales data disclosure. |
| CS16 Do not call again | Durable suppression recorded and pending callbacks cancelled. Future dispatch blocked. |
| CS17 Corrected read-back | Original offer invalidated. Repeat full updated summary and require new confirmation. |
| CS18 Unclear speech | Ask for the unclear SKU or quantity again. No inferred commit. |
| CS19 Competitor promotion | Record a clearly attributed market signal with an appropriate reason code. No order. |

Include the six brief variations even where they overlap the 19 workbook rows. Vary quantities, accents, wording, products, sequence, and language. Test “10 boxes” separately from the workbook’s “2 boxes.” Keep the workbook suite, surprise variations and fault injections labelled separately. Keep a small holdout set that was never used in the prompts and let a peer choose three live scenarios without preview.

### Failure injection and invariants

| Test | Expected outcome |
|---|---|
| Early “yes,” echo, “yes but,” one-word “no” or “wait,” “don’t confirm,” silence, partial transcript, and interruption during the last item | Zero false commits. A final event emitted after playback cannot authorize a turn that started before playback completed. Stale audio generations and wrong quote revisions are ignored. |
| Duplicate transcript/webhook confirmations, crash after DB commit, concurrent same-call retry | One order, one inventory movement per line, one outbox record, consistent replay response. |
| Two calls try to buy the last units; stock falls during summary; catalogue price changes after quote | No negative stock and no partial write. The affected shopper gets a correction option and a new read-back. |
| Multi-SKU utterance with a missing pack; remove an item; swap SKUs; reset cart; change language twice | Valid edits remain coherent, unresolved intent blocks checkout, and changed content is re-read in full. |
| Wrong recipient, external instruction inside retailer speech, or attempted ID injection | No cross-retailer lookup, no unauthorized discounts/actions, and no disclosure before verification. |
| Disconnect before and after commit; outbox worker dies after sending; lost distributor response | No earlier unconfirmed order, durable result survives when committed, and the downstream order is accepted at most once by its idempotent receiver. |
| Day boundary, overlapping windows, exact end of window, callback versus opt-out, replayed dispatch | IST windows are consistent. Do-not-call wins, and only one attempt is active per retailer. |
| Stock shortfall, accepted substitute, and repeated check of the same line | The original SKU gap remains visible, the substitute appears once in the order, original and substitute units stay distinct, and repeated checks do not inflate the gap. |

### Acceptance gates and measurement

| Gate | Target before the submission is called ready |
|---|---|
| Core domain | All 19 workbook scenarios pass through the same policy and order services as the voice flow. All hard invariants pass. Record actual denominators and failures. |
| Live voice | At least 24 unscripted or paraphrased calls with two speakers if available, including code-switching, noise, interruption and held-out cases. Aim for at least 95% exact order/event outcome on this set and zero unconfirmed orders, stock violations or missed explicit opt-outs. With 24 runs, the 95% goal requires at least 23 exact outcomes. A reproducible critical failure blocks sign-off regardless of average score. |
| Language coverage | Prove Hindi/Hinglish, English switching and Tamil in live audio. Track fixture results and known gaps for all ten workbook languages. Report live and automated speaking coverage separately. |
| Latency | Instrument end-of-speech to first **audible** response, speech-start to old audio stopped, tool time, and playback completion. Initial targets in the demo environment are p50 ≤ 1.2 s and p95 ≤ 2.3 s for reply start, and p95 ≤ 350 ms for interruption in the browser. Track sample count, network and hardware. Benchmark during the spike, then show measured results and any gaps. |
| Reproducibility | Fresh setup from the README, one command or documented launch for sim mode, stable seeded fixtures, successful mic/provider preflight, and export opens as valid JSON matching the schema. |
| End-to-end resilience | A production-style build opens in the demo browser, makes a clean call after recovering from a failed session, persists state across restart, and reruns acceptance tests against a fresh isolated sandbox. |

Measure semantic correctness at SKU, pack, quantity, intent and outcome level. A word error rate can explain speech problems, while the exact basket and false-commit rates determine whether the product is usable. Publish three result sets for deterministic scenario replay, live microphone calls and fault injection. Record separate denominators, actual results and open failures. Keep sanitized logs or reviewer-approved synthetic audio with trace IDs, expected outcome, observed state and stage timing. A replay clip is a backup if a provider is unavailable during the presentation, labelled as a recorded run.

## 9. Build sequence and ownership checklist

Use this seven-day schedule as a planning assumption for one implementer with AI assistance. Protect the live voice path and checkout gates first. Start on the workbook and domain tests while waiting for any provider access.

| Day | Build | Exit criterion |
|---|---|---|
| 1. Voice spike and fixture | Time-box Pipecat setup. Check keys, browser permissions, real audio, single-word interruption and exact-generation playback. Seed R001 and R003, get the typed turn loop and R003’s spoken basket flow running. Try one alternate model on labelled turns if keys are available. | Select the transport based on observed audio and checkout events. Demonstrate a real R003 microphone interaction and reproducible timing trace. |
| 2. End-to-end checkout | Finish R003 from ring and answer to verified order, export and simulated distributor acknowledgement. Add the transaction, stock movement, durable outbox and R001 contact block. | One saved ₹4,320 order for the expected fixture. Stale and interrupted read-backs, duplicate confirmation and concurrent last-stock tests pass. |
| 3. R064 business demo | Implement the ranked calling list, inventory-aware substitution, shortfall records, relevant recommendations, corrected cart, and Hindi-to-English switching. | R064 works by voice and shows the expected ₹6,536 basket when the evaluator accepts those exact choices. The original-SKU demand gaps are visible. |
| 4. Tamil and exceptions | Run R031 by voice. Complete carton clarification, callbacks, complaints, human tasks, demand signals, opt-outs and wrong-recipient handling. | All 19 workbook rows and six brief variations have executable replay assertions. The core three speaking paths are exercised. |
| 5. Evidence and resilience | Finish the compact operator view, run the live microphone trials, inject failures, measure timings and verify recovery and reconciliation. | Publish separate replay, voice and fault tables. Zero observed hard-rule violations on the sign-off set and all reproducible critical failures fixed. |
| 6. Submission package | Clean install, pin the selected stack, prepare architecture, business and scale materials, and record a backup run. | Another person can reproduce the setup and inspect an accepted order, a correction and a no-order result. |
| 7. Rehearsal | Freeze changes except fixes. Run a timed demo with a peer selecting surprise scenarios. Verify the demo network, mic, fallback and reset path. | The evaluator can interrupt or change a choice without code changes. Have both a six-minute core run and the extended run ready. |

**Three-day compression.** Day one covers the voice spike, R003, the complete confirmation gate, and R001. Day two covers R064, the six surprise variations, and the Tamil voice test if the provider is ready. Day three covers the full scripted replay, focused live and fault tests, setup instructions, deck, backup clip and rehearsal. Record any missed voice or locale gate and reduce the breadth of claims. Preserve stock, confirmation and idempotency tests even if presentation extras must be cut.

Provide documented commands equivalent to `make setup`, `make seed`, `make dev`, `make test`, and `make eval`. Pin dependencies, include an environment template with empty secret values, and test the production build served on the same origin. Before recording the backup run, capture a clean import report, one complete order trace, one corrected order trace and a no-order exception trace. Give each run one ID so the matching audio, state transitions, and database or JSON evidence are easy to locate.

Defer real phone provisioning, live transfer, outbound WhatsApp, the larger language rollout, and presentation extras until the core gates pass. The simulator uses a real microphone and synthesised speech, test datasets, a simulated ringing experience, and a simulated distributor receiver. Use one code path for the policy, regardless of whether a live utterance or a labelled test transcript drove it.

Track meaningful decisions in a brief engineering log. Record the hypothesis, the evidence collected, and the change made. Useful examples include switching models based on field accuracy and latency, fixing a missed negative confirmation, or tightening the interpretation of ambiguous packs. This gives a credible answer to how AI-assisted development was verified.

### Panel run-of-show

| Fixture | Purpose and verified workbook facts |
|---|---|
| **R001 Sharma Traders** | Use the workbook’s Sharma retailer to open the demo, echoing the brief’s illustrative greeting. Show the persisted do-not-call block before ringing. |
| **R003 Friends Provisions** | First integration run and short fallback demo, Hindi, D001, 15:00–17:00 IST. With 15 Parachute 500 ml and ten Saffola Gold 1 L packs accepted, the order is ₹4,320. The §7 JSON stays tied to this fixture. |
| **R064 Mahalaxmi Agency** | Main panel call, Hindi, D007, 10:00–12:00 IST. Last quantities for Parachute 500 ml, Parachute 200 ml, Saffola Gold 1 L, and Saffola Oats 500 g are 9, 9, 9, and 14. Stock in that order is 26, 0, 19, and 8. The distributor has 91 of Parachute Aloe Vera 200 ml and 70 of Gold 5 L. |
| **R031 Mohammed Kirana Store** | Tamil, D004, 12:00–14:00 IST. Parachute 1 L is out of stock and Parachute 500 ml has 110 units. Offer two 500 ml bottles when the requested volume is one litre and the retailer accepts the change. |

**First six minutes.** Show R001 blocked and the ranked eligible call list. Start R064 in the simulation’s 10:00–12:00 window. Let the evaluator interrupt, change the Parachute quantity, or switch to English. Show one substitute, one stock cap, and one pack clarification as the conversation permits. After actual confirmation, inspect the new read-back, one persisted order, simulated OMS acknowledgement and the unmet original demand.

**Expected R064 result on the reference walkthrough.** If the retailer agrees to 15 × Parachute 500 ml at ₹176, 10 × Parachute Aloe Vera 200 ml at ₹100, ten Saffola Gold 1 L packs at ₹168, and eight Saffola Oats 500 g packs at ₹152, the billing total is **₹6,536**. The original Parachute 200 ml `P002` must be absent from the order. If the retailer instead chooses two Gold 5 L packs at ₹820 each, the total is **₹6,496**, with the other lines unchanged. The evaluator’s actual choices determine the final order and whether an order exists.

**Extended run.** Let the panel choose three surprise cases. Show R031 in its 12:00–14:00 window, followed by one measured voice result, the call funnel and scale assumptions. R041, R021, and R007 remain useful for blocked Saffola stock, a different Parachute stock ceiling, and two historical Gold pack sizes. Use isolated fixtures for each repeated stock demo. If live voice is unavailable, label and switch to the recorded run or shared-engine text mode and keep the two evidence types distinct.

## 10. Roadmap to 5 lakh outlets called per day

Marico reports Project SETU as a distribution initiative to improve direct reach, service and assortment. The calling programme should preserve distributor relationships and focus outbound volume on eligible, actionable replenishment opportunities. [Marico FY26 AGM transcript](https://marico.com/investorspdf/Transcript_of_38th_AGM_August_6_%202026_25082026.pdf)

### Capacity model

Define the target as **500,000 distinct eligible outlets dialled in a day**, with retries measured separately. A dialled outlet may not answer. The eight-hour volume window is an assumption and must be replaced with observed hourly eligible windows and campaign limits.

| Driver or derived capacity | Base planning case | With 15% extra attempts |
|---|---:|---:|
| Attempts per day | 500,000 | 575,000 |
| Call starts per second, mean / at 1.8× peak | 17.4 / 31.3 | 20.0 / 35.9 |
| Connected voice sessions at peak, 40% answer rate and 180 s connected | 2,250 | 2,588 |
| Concurrent dial/voice slots at peak, including 20 s of ringing per attempt | 2,875 | 3,306 |
| LLM requests per second at peak, assuming eight model turns per connected call | ~100 | ~115 |

Concurrency is peak call starts per second multiplied by the corresponding time spent in a phase, using a steady-state approximation. Carrier billing and actual legs depend on account setup and transfer paths. Calculate real hourly peaks, burst traffic, quotas, failure headroom, speech sockets, API tokens/minute, database writes and retry pressure per vendor. At 2,250 active media sessions, 8 kHz mono 16-bit PCM is about 36 MB/s raw one way, before encoding and network overhead. Simulate the right frame cadence when load testing. Use provider-approved load tests or mocks for traffic that could exceed vendor quotas.

**Retry-heavy stress case.** For sizing only, assume up to three attempts and conditional answer rates of 55%, 45%, and 35%. Expected attempts per outlet are `1 + 0.45 + 0.45 × 0.55 = 1.6975`. Expected unique reach is `1 − 0.45 × 0.55 × 0.65 = 83.9125%`. This gives about **8.49 lakh attempts** and **4.20 lakh connections** per day. Use 40% of both volumes in the busiest two-hour window, 144 seconds connected, 20 seconds of ringing per attempt, and eight model turns per connection. The 40% is a round-number stress assumption informed by the workbook’s 39 of 97 unblocked retailers in the 17:00–19:00 window. Use observed rates and windows in a real rollout.

| Retry-heavy peak | Based on the two-hour window | With 30% planned headroom |
|---|---:|---:|
| Call starts per second | 47.2 | 61.3 |
| Concurrent voice sessions | ~3,357 | ~4,363 |
| Concurrent dial and voice slots | ~4,300 | ~5,589 |
| LLM requests per second | ~186 | ~242 |

The stress case is a capacity envelope. Daily pacing, consent, contact limits and observed service capacity determine the actual schedule. Compare voice and model vendors using measured sessions per worker, latency, throughput, failure behavior, and reserved quota before assigning GPU or server counts.

### Production shape and rollout

- **Scheduler and pacing.** Use a durable due-time queue with partitioning by distributor or territory, cap contact frequency, apply a final opt-out/eligibility check at dispatch, and use idempotent jobs. Rate-limit starts per carrier, geography and account. Keep callbacks in a bounded priority lane. Slow scheduling automatically when speech, retailer support or distributor queues back up.
- **Media scaling.** Route each long-lived connection to a media worker. Autoscale on concurrent live audio sessions, event-loop lag and backlog. Maintain enough spare capacity to drain workers on deploy. Reconnect only when the transport allows a clean session, then invalidate the offer and re-read if needed.
- **Transactional ordering.** Move to managed PostgreSQL for call/order/outbox records. Lock or conditionally allocate distributor stock under the authoritative reservation contract, use stable lock order for multi-line baskets, and reconcile stale or rejected allocations. Treat a distributor acknowledgement as traceable evidence. A distributor incident should pause impacted campaigns while others remain available. [PostgreSQL locking clauses](https://www.postgresql.org/docs/current/sql-select.html)
- **Language and human operations.** Expand by language only after voice quality and critical field scores pass. Assign callbacks to distributor or territory owners, with queue age and resolution metrics. Sample call outcomes for QA using appropriate access and retention controls.
- **Contact controls and privacy.** Validate campaign classification, sender registration and approved routes with the carrier and Marico before live calls. TRAI’s consolidated rules address promotional content, recipient preferences and advance declaration of automated A2P calls. Apply purpose-specific consent rules, opt-out synchronization, access control, audit, and appropriate retention. Default to no raw recording and minimum necessary data. [TRAI consolidated regulations](https://trai.gov.in/node/3199) · [TRAI preference registration](https://www.trai.gov.in/preference-registration)

| Stage | Proposed volume and release decision |
|---|---|
| Controlled demo | Synthetic only. Open-ended voice, precise cart, workbook scenarios, and measured simulator behaviour. |
| Operations pilot | One distributor and roughly 100–500 approved outlets. Establish baseline and validate order routing, stock accuracy, language experience and follow-up ownership. Pause on systemic consent or order correctness failures. |
| Regional rollout | 5,000–25,000 distinct eligible outlets per day across several distributors and languages. Confirm order reconciliation, double-submission controls, staff workload and capacity. |
| Scale trial | 50,000–100,000 distinct eligible outlets per day with partitioned operations and an approved peak burst test. Verify throughput, carrier status reconciliation, cost and rate-limit recovery against measured mix. |
| Target | 500,000 distinct eligible outlets per day. Proceed after validated peak quotas, integration performance, commercial value versus baseline, and operational ownership of exceptions. Roll out per distributor with a defined stop control. |

## 11. Pilot impact and economics

Randomize eligible retailers between the agent and the existing telecalling process, stratifying by distributor, preferred language, and comparable purchase cadence. If the same people or distributors cannot operate both groups independently, use a clustered rollout with enough distributor cohorts. Prevent duplicate touches across arms. Link orders to confirmed, acknowledged and fulfilled outcomes, including cancellations and returns. Use the same measurement window and operating hours in both groups. Fit the required sample to the baseline and the minimum worthwhile lift before calling the pilot conclusive.

| Metric | Definition |
|---|---|
| Calling productivity | Eligible distinct outlets attempted per staff-hour, including operator, follow-up and QA time. Also report answer rate per attempt and unique retailer reach. |
| Retailer engagement | Verified connected calls completing a meaningful conversation divided by verified connected calls. Report callback completion and opt-outs separately. |
| Conversion | Share of eligible assigned outlets with at least one fulfilled order as the primary impact measure. Also report fulfilled orders per eligible outlet, confirmed per connected call, and acknowledged per confirmed order. |
| Average order value | Billed fulfilled value per fulfilled order. Report basket value at confirmation separately to expose cancellations or adjustments. |
| Assortment penetration | Share of eligible outlets placing a fulfilled order containing an SKU new to that outlet over an agreed lookback. The demo labels “new” against its supplied history. |
| Reliability | Exact order accuracy on audited calls, rejected/duplicate rates, stock-related order changes, and time to resolve the human queue. |
| Commercial outcome | Fully loaded cost per fulfilled order and incremental contribution per eligible outlet. Compare channel contribution after costs against the control. |

### Illustrative cost at the scale target

Assume one attempt per outlet, ₹0.15 variable cost per attempt, ₹0.70 carrier cost per connected minute, three connected minutes, 600 synthesized characters, ₹0.35 model and infrastructure cost per connected call, and ₹0.80 of expected human follow-up cost per connection. These are placeholders except the published Sarvam speech rates of ₹0.49 per billed transcription minute and ₹2 per 1,000 Bulbul v4 Flash characters. The resulting speech estimate is ₹2.67 per answered call and total modeled variable cost is ₹5.92 per answered call plus the ₹0.15 attempt cost. Replace the placeholder assumptions with quotes and usage logs. Include fixed contracts, QA, tax, retry costs and distributor support in a fully loaded comparison as applicable. [Sarvam pricing and rate limits](https://docs.sarvam.ai/api/getting-started/pricing)

| Illustration | Answer rate | Confirmed / answered | Fulfilled / confirmed | Daily variable cost | Variable cost / fulfilled order |
|---|---:|---:|---:|---:|---:|
| Conservative | 25% | 12% | 85% | ₹8.15 lakh | ~₹64 |
| Base | 40% | 20% | 90% | ₹12.59 lakh | ~₹35 |
| Upside | 55% | 25% | 95% | ₹17.03 lakh | ~₹26 |

Incremental contribution equals the additional fulfilled contribution observed versus the existing process plus any verified operating savings minus added campaign and follow-up costs. The table estimates campaign economics under named assumptions. The workbook provides no measured conversion, margin, fulfilment, or carrier pricing. Keep assumptions and pilot measurements separate in the submission.

Treat a ₹9 national self-hosting target as a separate hypothesis. Before putting it next to the ₹35 API base case, normalize the cost basis, retries, conversion and fulfilment rates, vendor and staff costs, and denominator. Confirm user-facing latency, utilization, and staffing with actual runs. Compare fully loaded cost per fulfilled order and incremental contribution against conventional telecalling before deciding on national self-hosting.

## 12. Final sign-off

- A reviewer can independently launch the product and speak naturally with the agent.
- The retailer hears the exact SKU packs, counts, and billing total before their consent is used.
- Busy, wrong-recipient, opt-out, complaint, ambiguity, stock and interruption cases are observable and leave the correct persistent records.
- An agreed order survives a restart, and the distributor receiver can identify duplicate submissions and return acknowledgement.
- The submission includes the build, supported languages with evidence level, measured acceptance results, architecture, business logic, impact model and a realistic 5 lakh-outlet roadmap.
- The last rehearsal uses a clean sandbox, a real microphone, and a scenario chosen by someone other than the builder.
