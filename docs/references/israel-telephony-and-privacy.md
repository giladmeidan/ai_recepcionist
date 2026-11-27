# Israel telephony (+972 DIDs, SIP, call forwarding) and privacy law pointers

Last verified: 2026-11-27

## Use this when
Choosing an Israeli phone number/SIP provider for LiveKit SIP, designing missed-call forwarding onto the AI receptionist, or checking privacy/recording obligations.

## Verified facts
- LiveKit's documented provider quickstarts: Twilio, Telnyx, Plivo, Wavix. [LiveKit trunk setup](https://docs.livekit.io/sip/quickstarts/configuring-sip-trunk/)
- LiveKit's "tested" list: Twilio, Telnyx, Exotel, Plivo, Wavix, Sinch, didlogic, DIDWW. Other SIP providers are "designed to work" but untested. [LiveKit SIP overview](https://docs.livekit.io/sip/)
- LiveKit SIP supports UDP/TCP/TLS, DTMF, REFER transfer, SRTP, OPTIONS. It does NOT support SIP REGISTER, SIPREC or video. So an Israeli carrier trunk must be IP-to-IP (or user/pass on inbound), not registration-based. [LiveKit SIP overview](https://docs.livekit.io/sip/)
- Inbound trunk `allowed_addresses` is saved but not enforced until LiveKit support enables it; empty list accepts calls from any address. Twilio Elastic SIP Trunking does not support inbound user/pass. [LiveKit inbound trunk](https://docs.livekit.io/sip/trunk-inbound/)
- Twilio Israel voice pricing (page dated Oct 2026): Local number $5.50/mo, inbound $0.0107/min; Mobile number $15/mo, inbound $0.0350/min; Toll-free $22/mo, inbound $0.1344/min; BYOC trunking $0.0040/min each direction; outbound Israel $0.0659/min, Israel mobile $0.1868/min (from Israel: $0.0294 / $0.0646). [Twilio IL voice pricing](https://www.twilio.com/en-us/voice/pricing/il)
- Twilio Israel: inbound/outbound/domestic calling supported; emergency calls not allowed over Twilio. [Twilio IL voice guidelines](https://www.twilio.com/en-us/guidelines/il/israel--voice-guidelines---twilio)
- Telnyx: local Israel numbers "start at $3/month" (per Telnyx FAQ); per-minute rates not on the page. [Telnyx Israel numbers](https://telnyx.com/phone-numbers/israel)
- Telnyx Israel requirements: Local/National business = legal rep name, contact phone, company name, business registration certificate, use case, address plus proof of address (<3 months). Mobile = name/company + email + address only. Toll-free = ID/passport copy (personal) or company registration (business). Local/National may be ordered with an address from any country; emergency calling only for Israeli addresses. [Telnyx Israel DID requirements](https://support.telnyx.com/en/articles/5466651-israel-did-requirements)
- Genesys (a different vendor, shown as a contrast): geographic Israeli numbers only for Israel-registered companies; end-user address must be in the number's zone. This is vendor-specific policy, not law. [Genesys Israel](https://help.genesys.cloud/310952)
- CloudTalk (reseller, claims): national $6, local $8, mobile $20, toll-free $15 per month; says no business documentation needed and instant activation. Vendor marketing. [CloudTalk Israel](https://www.cloudtalk.io/virtual-number-israel)
- Voicenter (Israeli CCaaS/PBX vendor) page does not mention SIP trunk/DID or prices; contact sales. [Voicenter](https://www.voicenter.com/)
- GSM MMI codes (generic standard, from Wikipedia): busy `*67*N#`, no answer `*61*N#`, unreachable `*62*N#`, all conditional `*004*N#`, all calls `*21*N#`; cancel `##61#` etc.; status `*#61#`; no-reply delay via `*11*SS#` style suffix (5 s steps, some networks cap at 30 s). [Wikipedia Call forwarding](https://en.wikipedia.org/wiki/Call_forwarding)
- Israeli-specific (secondary, 2021 article): Partner, Cellcom, Pelephone, 012 Mobile, HOT Mobile, Rami Levy, We4G activate "follow me" with `*67`, cancel `#67`; 012 Smile `*73`/`#73`; Bezeq landline `72*`+number / `#72`; HOT landline `73*` busy, `74*` no answer (set rings), `71*` unavailable. Activation free. [ice.co.il](https://www.ice.co.il/digital-140/news/article/836530)
- Same article says the forwarded leg is billed to the call originator at normal rates for that destination (claim; see Gotchas). [ice.co.il](https://www.ice.co.il/digital-140/news/article/836530)
- Amendment 13 to the Privacy Protection Law took effect 14 Aug 2025; it expanded the Privacy Protection Authority (PPA) enforcement incl. administrative fines; did not change one-party recording consent. [recordinglaw.com summary (secondary)](https://www.recordinglaw.com/world-laws/world-recording-laws/israel-recording-laws/)
- Secret Monitoring Law 5739-1979: a participant may record own call without telling others; recording to commit an offence/cause damage is still prohibited; later use/disclosure is limited by the Privacy Protection Law 5741-1981 ("record freely, disclose carefully"). [recordinglaw.com (secondary)](https://www.recordinglaw.com/world-laws/world-recording-laws/israel-recording-laws/)
- PPA draft AI guidance (comments closed 5 Jun 2025): telling people data is collected via an automated bot is part of informed consent where it may significantly affect consent. Draft status; final unconfirmed. [Gornitzky (secondary)](https://www.gornitzky.com/privacy-in-artificial-intelligence-systems-guidelines-of-the-israeli-privacy-protection-authority/)

## Recommended approach for this project
- Lead with Telnyx or Twilio for a +972 DID: both are LiveKit-documented, avoids registration-based Israeli carrier trunks that LiveKit cannot use.
- Prefer a Telnyx Local number (cheapest published, address from any country OK) but budget for business registration cert + proof of address; fall back to Mobile (+97250/52 style) if documents are a blocker.
- Customer onboarding: customer sets conditional forwarding (`*61*` no answer, `*67*` busy, `*62*` unreachable, or `*004*` all conditional) to the DID; ship per-carrier instructions and a test-call checklist.
- Always test forwarding end-to-end per carrier; do not assume the generic GSM codes work (see Gotchas).
- Have the agent state at call start that it is an automated assistant and that the call may be recorded; keep consent log.
- Treat call audio/transcripts as personal data: retention limit, access control, no reuse for training without consent. Get an Israeli lawyer to review before launch (not legal advice).

## Gotchas
- `*67` in Israeli carrier docs/articles appears as a general "follow me" activation, while GSM standard uses `*67*` for busy only. Verify what each carrier's code actually does on a test line.
- Billing of the forwarded leg: GSM networks commonly bill the forwarding subscriber; the 2021 article says the originator. Conflicting, unverified.
- Forwarded calls arrive with original caller ID or the forwarder's number depending on carrier/trunk (SIP Diversion/History-Info headers). Check what the provider passes to LiveKit.
- Emergency calling is unsupported on foreign-address numbers (Telnyx) and Twilio.
- Provider pages move: Twilio's IL regulatory page returned 404; Vonage's Israel page returned 403.
- Twilio Elastic SIP trunks cannot use inbound user/pass with LiveKit; use IP allowlisting or TwiML.

## Cost
- Numbers: Telnyx local from $3/mo (claim); Twilio local $5.50, mobile $15, toll-free $22; CloudTalk $6-20 (reseller).
- Minutes (Twilio): inbound local $0.0107/min, BYOC $0.004/min; outbound Israel mobile $0.1868/min (from Israel $0.0646).
- Telnyx per-minute Israel rates not published on pages opened; check its pricing API.
- Plus LiveKit usage, STT/TTS/LLM (not covered here).

## Not verified
- Twilio Israel regulatory bundle/address requirements (page 404).
- Vonage Israel numbers, prices, requirements (page blocked).
- Telnyx per-minute Israel rates.
- Israeli providers (Voicenter, Cellact, Bezeq/Partner/Cellcom/019 business SIP): no published DID/trunk pricing or LiveKit compatibility found. 3CX certified-provider list page did not render names.
- Official carrier forwarding pages (Partner, Cellcom, Pelephone, HOT, Bezeq, 019): none opened; codes above are secondary/generic.
- Whether forwarding to a +972 DID is charged and to whom, per carrier.
- Amendment 13 specifics (registration scope, DPO thresholds, fine amounts, sensitive data): LoC page blocked; no primary source opened.
- PPA AI guidance final status; no gov.il/Knesset primary text opened for the Secret Monitoring Law or Privacy Protection Law.
- Any statutory duty to disclose AI/bot status on calls (only draft guidance found).
- Legal advice: none given; consult an Israeli privacy lawyer.

## Links
- https://docs.livekit.io/sip/
- https://docs.livekit.io/sip/quickstarts/configuring-sip-trunk/
- https://docs.livekit.io/sip/trunk-inbound/
- https://www.twilio.com/en-us/voice/pricing/il
- https://www.twilio.com/en-us/guidelines/il/israel--voice-guidelines---twilio
- https://support.telnyx.com/en/articles/5466651-israel-did-requirements
- https://telnyx.com/phone-numbers/israel
- https://www.cloudtalk.io/virtual-number-israel
- https://help.genesys.cloud/310952
- https://en.wikipedia.org/wiki/Call_forwarding
- https://www.ice.co.il/digital-140/news/article/836530
- https://www.recordinglaw.com/world-laws/world-recording-laws/israel-recording-laws/
- https://www.gornitzky.com/privacy-in-artificial-intelligence-systems-guidelines-of-the-israeli-privacy-protection-authority/
- https://www.loc.gov/item/global-legal-monitor/2025-11-17/israel-amendment-to-privacy-protection-law-goes-into-effect/ (not opened; blocked)
