# LiveKit Agents (Python) for a Hebrew voice receptionist

Last verified: 2026-11-27

## Use this when
Choosing the voice stack (LiveKit Agents + STT/LLM/TTS + telephony) and deciding which Hebrew-capable providers to wire in.

## Verified facts
- livekit-agents on PyPI: stable 1.9.0 (released 2026-11-25), Python >=3.10,<3.16; a 2.0.0b2 pre-release also exists. [PyPI](https://pypi.org/project/livekit-agents/)
- Framework is Apache-2.0; the LiveKit turn-detection models use the separate LiveKit Model License. [GitHub](https://github.com/livekit/agents)
- Architecture: an "agent server" process registers with a LiveKit server (Cloud or self-hosted), waits for dispatch, and boots a job subprocess that joins the room. Docs now say "agent server"/"job", not "worker". [Docs](https://docs.livekit.io/agents/)
- Python shape: `class Assistant(Agent)`, `AgentServer()`, `@server.rtc_session(agent_name="...")`, `AgentSession(stt=, llm=, tts=, turn_detection=)`, `session.start(room=, agent=)`, `session.generate_reply()`, `agents.cli.run_app(server)`. [Quickstart](https://docs.livekit.io/agents/start/voice-ai-quickstart/)
- Two pipeline styles: STT-LLM-TTS, or a single realtime speech-to-speech model in place of the pipeline. [Quickstart](https://docs.livekit.io/agents/start/voice-ai-quickstart/)
- Dispatch: if `agent_name` is unset, the agent is auto-dispatched to every new room (prototype only). With `agent_name`, dispatch is explicit via API (`AgentDispatchService`), access-token room config, or a SIP dispatch rule (`room_config.agents`). Docs recommend explicit for SIP. [Dispatch](https://docs.livekit.io/agents/server/agent-dispatch/)
- Turn detection modes: turn detector model (default), realtime-model built-in, `"vad"`, `"stt"` (e.g. Deepgram Flux/AssemblyAI endpointing), `"manual"`. [Turns](https://docs.livekit.io/agents/logic/turns/)
- The multimodal turn-detector model supports 14 languages (en, ar, de, es, fr, hi, id, it, ja, ko, nl, pt, tr, zh). Hebrew is NOT included; docs suggest `turn_detection="vad"` for uncovered languages. Behaviour with Hebrew on the default detector is not documented. [Turn detector](https://docs.livekit.io/agents/logic/turns/turn-detector/)
- Adaptive interruption (ignores backchannel like "mm-hm") is default on Cloud-deployed agents and in dev mode; self-hosted non-dev must set `mode="adaptive"`. [Turns](https://docs.livekit.io/agents/logic/turns/)
- Testing: unit tests (pytest) asserting messages/tool calls/handoffs, text mode recommended; Agent Simulations (simulated user); Agent Console; CLI Agent Debugger. README shows pytest with LLM judges and `uv run pytest --unit`. [Testing](https://docs.livekit.io/agents/start/testing/), [GitHub](https://github.com/livekit/agents)
- Telephony: you bring a third-party SIP trunk; inbound trunks (optionally IP/number-restricted), outbound via `CreateSIPParticipant`, dispatch rules route callers to rooms (shared or separate). Tested providers: Twilio, Telnyx, Exotel, Plivo, Wavix, Sinch, didlogic, DIDWW. [SIP docs](https://docs.livekit.io/telephony/)
- LiveKit server: Apache-2.0, single binary/Docker/Helm; `livekit-server --dev` gives key `devkey`/secret `secret` on 127.0.0.1:7880; `brew install livekit` on macOS. [Local](https://docs.livekit.io/home/self-hosting/local/), [GitHub](https://github.com/livekit/livekit)
- Self-hosted agents connect with `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`; `python myagent.py console` talks to the agent from the terminal. [GitHub](https://github.com/livekit/agents)
- Agent Console (browser) works with Cloud-deployed, self-hosted and local agents (needs Python SDK >=1.5.2); started via `lk agent dev` and a printed link / "Launch Console". [Console](https://docs.livekit.io/agents/start/playground/), [Quickstart](https://docs.livekit.io/agents/start/voice-ai-quickstart/)
- `agent-starter-react` (MIT, Next.js): browser voice UI, needs a token source (`LIVEKIT_URL/KEY/SECRET` in `.env.local`), optional `AGENT_NAME`; docs examples target Cloud. [Repo](https://github.com/livekit-examples/agent-starter-react)
- LiveKit Inference STT models listing Hebrew (`he`; `auto:he` also usable): AssemblyAI (3.7 realtime-agent, universal-3.5/3.6-pro), Deepgram nova-3, Cartesia ink-whisper, Gemini 3.5 transcribe live, Meta muse-voice-transcribe, OpenAI gpt-live-transcribe, Speechmatics linden-1/oak-1. [STT models](https://docs.livekit.io/agents/models/stt/)
- Inference TTS listing Hebrew: Cartesia Sonic 3/3.5/3.6/Preview, Inworld Realtime TTS 2.0 (+Flash), Gemini 3.8 Flash and Flash-Lite TTS. Not Hebrew: Deepgram, Fish, Gradium, AssemblyAI, Rime, SpaceXAI. [TTS models](https://docs.livekit.io/agents/models/tts/)
- Plugins (own API key) exist for: Deepgram, Azure Speech, Google Cloud, ElevenLabs, OpenAI, Soniox, Speechmatics, Cartesia, plus many more (STT and TTS pages). Install e.g. `livekit-agents[deepgram]~=1.8`. [STT](https://docs.livekit.io/agents/models/stt/), [TTS](https://docs.livekit.io/agents/models/tts/)
- Deepgram plugin example: `deepgram.STT(model="nova-3", language="he")`. Deepgram docs confirm Nova-3 Hebrew `he`, streaming OK. [LiveKit](https://docs.livekit.io/agents/models/stt/deepgram/), [Deepgram](https://developers.deepgram.com/docs/models-languages-overview)
- Google Cloud TTS: Hebrew he-IL has Chirp 3 HD (30 voices), Standard (4), WaveNet (4); no Neural2. Chirp 3 HD page lists Hebrew but says pause control is unavailable for he-IL. [Voices](https://docs.cloud.google.com/text-to-speech/docs/list-voices-and-types), [Chirp3](https://docs.cloud.google.com/text-to-speech/docs/chirp3-hd)
- Google Cloud STT lists Hebrew as code `iw-IL` (not he-IL): chirp/chirp_2 in asia-southeast1 and europe-west4, chirp_3 in `eu`; not in the global table. LiveKit Google STT plugin default model is `long`; `endpointing_sensitivity` only with `chirp_3`. [Google STT langs](https://docs.cloud.google.com/speech-to-text/docs/speech-to-text-supported-languages), [LiveKit](https://docs.livekit.io/agents/models/stt/google/)
- Azure Speech he-IL: realtime STT supported; TTS neural voices he-IL-HilaNeural and he-IL-AvriNeural only (no HD voices listed in the visible portion). Plugin: `livekit-agents[azure]`. [Azure langs](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/language-support), [LiveKit](https://docs.livekit.io/agents/models/stt/azure/)
- ElevenLabs TTS: Eleven v3 lists Hebrew; Multilingual v2, Flash v2.5, Turbo v2.5 do NOT. LiveKit plugin default model is `eleven_turbo_v2_5` (no Hebrew), so set a v3-class model explicitly. LiveKit Inference stopped serving ElevenLabs on 2026-08-31 (plugin only). [Models](https://elevenlabs.io/docs/overview/models), [LiveKit TTS](https://docs.livekit.io/agents/models/tts/elevenlabs/)
- ElevenLabs STT: Scribe v2 lists Hebrew in the "Good" tier (WER >10% to 20%); realtime variant `scribe_v2_realtime` is a LiveKit plugin option (Hebrew for realtime not confirmed). [Scribe](https://elevenlabs.io/docs/overview/capabilities/speech-to-text), [LiveKit STT](https://docs.livekit.io/agents/models/stt/elevenlabs/)
- OpenAI STT plugin: Python default `gpt-4o-mini-transcribe`; Inference `openai/gpt-live-transcribe` lists Hebrew (`he`/`iw`). Plugin TTS default `gpt-4o-mini-tts`; Hebrew not stated. [STT](https://docs.livekit.io/agents/models/stt/openai/), [TTS](https://docs.livekit.io/agents/models/tts/openai/)
- Soniox: Hebrew (`he`) in 60-language list; LiveKit plugin exists. Speechmatics: Hebrew `he` listed, Linden 1 model, plugin exists; language access depends on contract. [Soniox](https://docs.soniox.com/stt/concepts/supported-languages), [Speechmatics](https://docs.speechmatics.com/speech-to-text/languages)
- Cartesia: Hebrew on sonic-3 and later (not sonic-2/turbo); plugin default `sonic-3`. [Cartesia plugin](https://docs.livekit.io/agents/models/tts/cartesia/)
- ivrit.ai: `ivrit-ai/whisper-large-v3-turbo-ct2` (Apache-2.0, CTranslate2 for faster-whisper, `language='he'`; trained on ~295 h volunteer + ~93 h professional transcripts; no WER on the card). No LiveKit plugin found. [HF card](https://huggingface.co/ivrit-ai/whisper-large-v3-turbo-ct2)

## Recommended approach for this project
- Start with STT-LLM-TTS pipeline (not a realtime S2S model) so Hebrew STT and TTS can be swapped independently.
- First test config: Deepgram Nova-3 `he` (via Inference or plugin) + LLM of choice + Cartesia Sonic 3 or Google Chirp 3 HD he-IL for TTS; A/B against Gemini/Inworld TTS and Soniox/Speechmatics/ElevenLabs STT on real Hebrew phone-quality audio.
- Set `turn_detection="vad"` (Silero) at first because the turn detector model does not list Hebrew; then try `"stt"` endpointing with a Hebrew-capable STT and compare.
- Use explicit dispatch (`agent_name`) from day one so SIP dispatch rules and later multi-agent work match docs.
- Develop with no phone number: `python agent.py console` (terminal mic) and `lk agent dev` + Agent Console in browser; for a custom UI use `agent-starter-react` with a local `livekit-server --dev` (all free; verify compatibility yourself).
- Write pytest text-mode tests for tools/booking logic; reserve audio runs for turn-taking checks.
- Defer telephony until the pipeline is good; pick an Israeli-number-capable SIP provider from the tested list and verify Israeli DID availability separately.
- Treat self-hosted ivrit.ai Whisper as a later experiment (needs custom STT wrapper; no streaming path verified).

## Gotchas
- Docs say agents/hosting terms changed ("agent server", `AgentServer`, `rtc_session`); older tutorials using `WorkerOptions`/`entrypoint` may be outdated.
- Google STT uses `iw-IL`, Google TTS uses `he-IL`; LiveKit also accepts `he`/`iw`. Check which code each plugin passes through.
- ElevenLabs plugin defaults to a model without Hebrew; Multilingual v2 and Flash also lack it.
- Chirp 3 HD Hebrew: no pause control. Google STT Hebrew is region-limited (not in global table seen).
- Turn detector and adaptive interruption are free on Cloud-hosted agents; self-hosted agents are billed per 1,000 requests after a dev allowance.
- `gpt-realtime-whisper` needs a `vad` instance; OpenAI-compatible `baseURL` is documented for Node.js only, not Python.
- Hebrew STT quality for phone audio (8 kHz) is untested here; VENDOR CLAIMS of Hebrew support are only presence in language lists, not accuracy.
- Custom SIP domains are not available on any Cloud plan.

## Cost
- LiveKit Cloud Build (free, $0): 1,000 agent session min, 5 concurrent sessions, 1 deployment, $2.50 inference credits (~50 min), 1 free US local number, 50 US inbound min, 1,000 third-party SIP min, 5,000 WebRTC min, 100 connections. Ship $50/mo: 5,000 session min, 20 concurrent, $5 credits. Scale $500/mo: 50,000 min, up to 600 concurrent. Overage (Ship/Scale): agent session $0.01/min, third-party SIP $0.004/$0.003 per min. Build has no listed overage prices. [Pricing](https://livekit.com/pricing)
- Inference per minute (Build/Ship): Deepgram Nova-3 $0.0048 (multilingual $0.0058), Cartesia Ink Whisper $0.0030, Speechmatics Linden-1 $0.0050, AssemblyAI Universal-3.5/3.6 Pro $0.0075, OpenAI GPT-Live Transcribe $0.0170; TTS per 1M chars: Cartesia Sonic 3 $50, Inworld 2.0 $25 (Flash $15), Gemini 3.8 Flash $24 (Flash-Lite $16). [Inference pricing](https://livekit.com/pricing/inference)
- Self-hosting livekit-server and agents is open source/free (you pay infrastructure and provider keys). [GitHub](https://github.com/livekit/livekit)
- Deepgram: $200 free credit on pay-as-you-go, no card; Nova-3 streaming $0.0048/min. [Deepgram](https://deepgram.com/pricing)
- Speechmatics: $100 free credits, 2 concurrent realtime sessions; Linden 1 realtime $0.30/h promo ($0.40 list). [Speechmatics](https://www.speechmatics.com/pricing)
- ElevenLabs free: 10,000 TTS chars (v3/Multilingual v2), 4.5 h Scribe batch + 2.5 h realtime; TTS $0.08/1K chars (v3), Scribe v2 realtime $0.22/h. [ElevenLabs](https://elevenlabs.io/pricing/api)
- Cartesia free: 20K credits/month (~27 min TTS; 1 credit/char), Ink STT ~1 h 51 min/month. [Cartesia](https://cartesia.ai/pricing)
- Soniox: STT about $0.12/h realtime; no free credits stated on the page. [Soniox](https://soniox.com/pricing)

## Not verified
- Google Cloud STT/TTS and Azure Speech free tiers and prices (pricing page fetch failed or truncated; do not trust remembered numbers).
- Google STT streaming for Hebrew, and which model/region the LiveKit plugin needs for Hebrew.
- Whether Azure has further Hebrew voices beyond the two listed (page truncated).
- ElevenLabs Scribe v2 Realtime Hebrew support; Eleven v3 Hebrew quality in a low-latency agent.
- OpenAI TTS Hebrew support; OpenAI STT free credits.
- Any LiveKit plugin or documented Python path for ivrit.ai models, vLLM serving of ivrit.ai weights, and ivrit.ai WER versus commercial STT.
- Turn detector behaviour with Hebrew; Silero VAD Hebrew behaviour.
- Whether `agent-starter-react` and the Agent Console work with a local `livekit-server --dev` (docs examples target Cloud; local-agent console support is stated).
- Israeli phone number (DID) availability per SIP provider; "Agents Playground"/sandbox web page (not found in docs fetched).
- Azure and Google LiveKit plugin Hebrew behaviour; Hebrew accuracy of any vendor (all VENDOR CLAIMS).

## Links
- https://docs.livekit.io/agents/
- https://docs.livekit.io/agents/start/voice-ai-quickstart/
- https://docs.livekit.io/agents/models/stt/
- https://docs.livekit.io/agents/models/tts/
- https://docs.livekit.io/agents/logic/turns/turn-detector/
- https://docs.livekit.io/agents/server/agent-dispatch/
- https://docs.livekit.io/agents/start/testing/
- https://docs.livekit.io/telephony/
- https://docs.livekit.io/home/self-hosting/local/
- https://livekit.com/pricing
- https://livekit.com/pricing/inference
- https://github.com/livekit/agents
- https://github.com/livekit/livekit
- https://github.com/livekit-examples/agent-starter-react
- https://huggingface.co/ivrit-ai/whisper-large-v3-turbo-ct2
- https://developers.deepgram.com/docs/models-languages-overview
- https://elevenlabs.io/docs/overview/models
- https://docs.cloud.google.com/text-to-speech/docs/chirp3-hd
- https://learn.microsoft.com/en-us/azure/ai-services/speech-service/language-support
