# Marico General Trade Call Desk

Local prototype for simulated outbound calls to the synthetic retailers in the Marico candidate workbook. The browser displays the call, transcript, product quantities, stock decisions, persisted order and simulated distributor receipt.

## Run locally

On a Mac, double-click **Start_Marico.command** in Finder. It opens the call desk once the server is ready and preselects R003. It selects Live microphone when voice is configured. Keep the Terminal window open while placing the simulated call.

### Manual setup

Use Python 3.12 or 3.13. The workbook belongs beside this README.

```sh
python3 -m venv .venv
source .venv/bin/activate
make setup
make test
make dev
```

Open [the local call desk](http://127.0.0.1:8000). The typed simulator starts without API credentials. It runs on the same cart, checkout, inventory and order-submission logic as microphone calls. Start the app with a single Uvicorn worker. It binds to loopback and uses synthetic data.

## Try the first order

1. Select **R003**, keep the simulated time at **15:00 IST**, and place the simulated call.
2. Answer. Type **yes** to confirm the shop and **yes** again to confirm you can talk.
3. Type **15 P001 and 10 P006**, then **read back**.
4. Review the displayed summary and type **yes**. The saved order should total **₹4,320** on a clean database.
5. Wait for the local distributor receipt. Open **View bill** to see quantities, unit prices, and totals, or download the order JSON.

**Past orders** lists confirmed orders across restarts. Filter by retailer and use **View bill** to print or save the bill as a PDF. Normal launches, including `--retailer R069`, reuse the main database. Pass `--fresh` for a separate rehearsal with fresh stock.

Try **R001** to see a block before ringing. On **R064** at **10:00 IST**, add `15 P001`, request `10 P002` and accept the Aloe Vera substitute, request `14 P009` and accept eight, then ask for `10 litres Saffola Gold` and select `1 litre`. The expected total for these exact choices is **₹6,536**. For **R031** at **12:00 IST**, requesting one `P003` allows the distributor’s in-stock two-pack alternative as an explicit choice.

For the R064 microphone rehearsal, confirm the shop and your availability. Ask for **Parachute 500 ml के 14 पीस**, then **Parachute 200 ml के 10 पीस**. Accept the Aloe Vera substitute. Ask for **Saffola Oats 500 g के 14 पैकेट**, then accept eight. Say **Can we speak in English?**, correct the first line with **Make it 15 Parachute 500 ml**, and request **10 litres of Saffola Gold** in **1 litre** packs. Ask for a read-back. Once it finishes, say **yes**. The order desk shows the original demand and the quantities chosen for each gap.

Use a fresh isolated database when repeating a stock case. The default database preserves stock and saved orders across restarts. For a separate run, pass a new path with `MARICO_DB=.runtime/rehearsal.sqlite3 make dev`. Point `MARICO_WORKBOOK` at an alternate copy if needed.

A read-back is valid for two minutes. A price change, cart edit, or interrupted read-back requires a fresh summary and confirmation. A repeat of the same confirmation event returns the saved order. Reusing that event ID with different text returns a conflict. Run `make test` to replay checkout on fresh databases, including a lost response after commit and two calls competing for the same stock.

### Replenishment and larger packs

On **R003**, say **I have 3 Parachute 500 ml left**. The agent estimates a six-bottle refill from the buying history and cadence and suggests adding three. The decision trace shows the inputs. A shelf count belongs to the retailer and stays separate from the distributor’s inventory. A number for an ambiguous pack needs clarification.

On **R041** at **12:00 IST**, request five plain Parachute 200 ml bottles. The workbook’s trade-up hint allows the agent to offer two 500 ml bottles for the same litre. The original draft is ₹420 and the proposed draft is ₹352. Say **yes** to swap packs, **no thanks** to keep the original, or **read back** to review the existing draft. A pack switch still needs a full order read-back and a separate confirmation.

## Scenario replay

Run `make eval` for 19 workbook scenarios, six surprise scenarios from the brief, and a Tamil checkout. Each case uses an isolated copy of the workbook inventory and leaves the live call desk database untouched. To save the result, run `make eval EVAL_ARGS="--json Marico_Scenario_Replay.json"`.

### Microphone release checks

On a Mac, double-click **Start_Marico_R064.command** in Finder to open an isolated R064 voice trial in your default browser. It uses the project’s existing `.env`. Start the launcher from Finder when the development executor cannot resolve the speech provider. To open a different trial from Terminal, run `./Start_Marico.command --trial A02` with the desired trial ID.

Run `python -m marico.benchmark list` for the 24 trial IDs and outcome prompts. Start with `A01` for the ₹6,536 R064 basket and `A02` for the ₹352 Tamil basket. The second round uses the same outcomes with different phrasing and a second speaker if available.

```sh
python -m marico.benchmark serve A01
```

Open the printed URL on port 8001, click **Simulate outbound call**, then **Answer**. Paraphrase the printed prompt. For an order, wait for **Acknowledged**. For a no-order trial, wait for its terminal outcome. Click **Download timing trace** and put the export in a dedicated folder such as `.runtime/voice-evidence`. Each invocation starts with fresh workbook balances and preselects the appropriate retailer. Stop the trial server with `Ctrl+C` before launching the next ID. It uses a separate database from the primary desk.

```sh
python -m marico.benchmark score .runtime/voice-evidence --json .runtime/voice-score.json
python -m marico.benchmark compare .runtime/voice-evidence
```

The score checks one application build, exact SKU quantities and totals, persisted opt-outs and follow-ups, completed read-backs, stock movements, distributor receipts, and reply and interruption timing. The release gate requires all 24 trials, at least 23 exact outcomes, no recorded hard-rule violations and latency within the stated targets. Replace an export for a rerun by keeping the intended attempt’s file only. Record the reviewer’s observations of the actual spoken consent and pronunciation alongside the report. The export contains structured evidence and timings, with no transcript or raw audio.

For an A/B timing comparison, run the same trial with `serve A01 --wav`. Keep comparison exports in a separate folder and pass both folders to `compare`. Archived pre-benchmark traces can go into `compare` for historical context. `score` requires the newer export with its labelled scenario and persisted evidence.

### Distributor recovery

Run `make faults` to exercise delayed acknowledgement, lost responses, worker restart, duplicate submission, stock and SKU rejection, and retry exhaustion. The call desk tracks **Captured**, **Submitted**, **Acknowledged**, and **Needs review**. A definite rejection opens a follow-up and releases the simulated reservation once. An uncertain outcome opens a follow-up and keeps the reservation until reconciliation.

With the live desk stopped, run `MARICO_DB=.runtime/distributor-test.sqlite3 MARICO_DISTRIBUTOR_PROFILE=reject_stock make dev` to rehearse a rejection in an isolated database. Other simulation profiles are `delayed`, `lost_response`, `reject_sku`, and `unavailable`. The default profile is `normal`. `/health/live` reports that the server is running. `/health/ready` reports database readiness, the workbook revision, and voice configuration.

When a retailer gives an explicit callback time such as “after 5 PM,” the follow-up preserves both the original request and the earliest preferred time in IST. An ambiguous time stays in the original wording for the team to confirm. A carton order waits for either the number of pieces per box or an explicit total in pieces. No assumed carton conversion goes into the cart.

### Scheduled callbacks

On **R003**, say **Call me back tomorrow at 4 p.m.** The simulator records a 16:00–16:01 IST slot relative to the selected **Simulated date**. Requests such as **tomorrow after 4 p.m.** use the overlap with the retailer’s preferred hours and the desk’s 10:00–19:00 IST operating hours. Missing dates, ambiguous times and requests outside that overlap stay open for a human to arrange. During the scheduled window the follow-up shows **Simulate callback**. Once pressed, the task links to one call and displays its outcome. An opt-out cancels open callback tasks.

### Ranked call queue and no answer

Select the simulated date, time and call mode to see the number of eligible retailers. **Call next** picks a due callback first, then the highest-ranked retailer with replenishment available. The score explains how urgency, order value and available stock contribute. Ties favour the retailer with the oldest attempt. The selected retailer’s status explains an exclusion such as do-not-call, outside hours, an open call or an unsupported speech language. **Simulate outbound call** remains available for individual fixtures. A call that rings for 45 seconds without being answered is recorded as **No answer** in Saved activity. The operator can place a later attempt.

## Enable microphone mode

Copy `.env.example` to `.env` and set `SARVAM_API_KEY` locally. Set `GEMINI_API_KEY` to enable the secondary conversation provider. Restart the process, select **Live microphone**, and grant microphone access when answering. Provider keys remain on the server.

Speech recognition starts in the retailer’s preferred language. The desk has voice paths for Hindi, Tamil, Marathi, Gujarati, Telugu, Kannada and Bengali, with English available as an additional call language. **Listen in** switches the recognizer or selects automatic detection. Ask the agent to change languages to switch the spoken replies while retaining the cart. For R003, try **जी हाँ, Friends Provisions से बात हो रही है**, or choose **AI text rehearsal** to see the decision trace without a microphone. The offline typed simulator remains available without keys.

For the added languages, try R005 (Gujarati, 17:00 IST), R013 (Telugu, 15:00 IST), R015 (Kannada, 10:00 IST), or R017 (Bengali, 15:00 IST). The test suite exercises retailer selection, localized prompts, stock and price queries, quantity changes, explicit read-back confirmation and callback capture. Microphone quality and latency have a separate live acceptance run.

For a mid-call correction, try **Saffola Masala Oats चाहिए, और Saffola Gold निकाल दीजिए**. Once the agent asks for the packet count, **10 piece** answers that question. Ask **what's in my order so far?** to hear the draft and its total. Use **read back** when you're ready to place it.

Microphone calls use browser PCM over WebSocket, Sarvam Saaras v4 for transcription and Sarvam Bulbul v4 Flash for playback. The conversation model sees recent turns and interprets natural questions, references and corrections. Clear local controls handle direct replies and order confirmation. The backend looks up stock and prices and controls cart changes. For checkout, the voice service compares the transcript’s start offset with the exact read-back playback marker before it can accept confirmation. An exploratory Hindi-to-English call finished with a receipt. The R064 reference basket and R031 Tamil checkout still need complete microphone runs. The prototype uses a simulated distributor receipt and never dials the synthetic retailers over the phone network.

For the R003 timing rehearsal, say **हाँ**, **हाँ**, **पैराशूट 500 एमएल के 10 पीस चाहिए**, and **ऑर्डर सुनाओ**, allowing each reply to start before the next turn. While the read-back is still playing, say **रुको** once. Repeat **ऑर्डर सुनाओ**, let the full read-back finish, then say **हाँ**. Save **Download timing trace** and the order JSON before starting another call. The timing trace estimates response and interruption latency from the microphone audio timeline and the browser's playback events. It includes the word count and intent of the interrupted turn, the read-back events, and the order reference.

For R031, say **ஆம்** twice, then **பாராசூட் ஒரு லிட்டர் ஒன்று வேண்டும்** (one Parachute one-litre pack). When offered two 500 ml packs, say **ஆம்**. Request a read-back with **ஆர்டரைச் சொல்லுங்கள்** or **read back**. Wait for the full ₹352 summary, then say **ஆம்** to confirm.

The call desk plays complete WAV replies by default. Its streaming benchmark plays 16 kHz PCM as frames arrive. A read-back must finish playing before checkout opens. Streaming also requires the end marker. A streaming failure before playback falls back to WAV. If audio was already queued, **Retry audio** plays the complete reply via WAV. The server reuses provider HTTP connections and caches only complete responses within a bounded in-memory cache.

The browser reports median time to first playback and median fetch time to playable audio. Each trace reports the transport, time to first playable frame or WAV, time to receive all audio, and turn processing time when available. To compare transports using one build and the same rehearsal phrases, open [streaming audio](http://127.0.0.1:8000/?mode=voice&tts=stream) and [WAV audio](http://127.0.0.1:8000/?mode=voice&tts=wav) in separate runs. Run `make test-browser` with Node.js 24 to check framing and playback timing logic.

Add an OpenAI project key as `OPENAI_API_KEY` in `.env`, then restart the server to use OpenAI for turns that need a conversation model. The default is `gpt-5.4-mini`. Set `OPENAI_MODEL=gpt-6.2-sol` to compare Sol. When OpenAI is unconfigured or unavailable, the app can use `sarvam-105b-conversations` and then Gemini if configured. Sarvam still supplies live transcription and playback. OpenAI also works with **AI text rehearsal** by itself. The decision trace shows the actual model used for each turn or the local fallback.

When the conversation needs a model, it receives the call transcript so far, the open question, the most recently discussed stock options, and the current cart. OpenAI requests set `store` to `false`. Clear replies to the opening questions, named stock lists, and the checkout confirmation can run without a model call.

## Implementation

| Component | Responsibility |
|---|---|
| `marico/data.py` | Typed workbook import, source hash, retailer and SKU relationships, and inventory snapshot checks |
| `marico/interpret.py` and `marico/providers.py` | Local typed interpretation and optional voice-provider adapters |
| `marico/engine.py` | Call gating, retailer verification, cart revisions, quote/read-back state, stock exceptions and follow-ups |
| `marico/store.py` | SQLite order/stock transaction, persisted suppression and demand gaps, and local distributor delivery queue |
| `marico/web.py` and `web/` | FastAPI, browser operator UI and live media bridge |

The first slice covers the primary order path, do-not-call, time windows, quantity edits, stock limits, exact pack selection, local follow-up capture and simulated distributor acknowledgement. Callback requests currently become follow-up tasks with the retailer's wording. The full scenario and live-audio acceptance work described in the implementation plan is a separate milestone.
