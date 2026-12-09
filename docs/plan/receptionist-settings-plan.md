# T211 — Receptionist Settings Experience Upgrade

Design plan | Screen-only scope

Route: `/businesses/<id>/receptionist`

**Objective:** Transform the receptionist settings screen from a traditional configuration interface into a premium, AI-assisted receptionist profile management experience. Make configuration effortless for business owners while preserving precise manual control.

> The owner's design plan, converted from their document "T211 Receptionist Settings Experience Upgrade" with the
> content unchanged. It is built in two tasks: T226 (the screen: 2A, 2C, 2D, the non-AI states of 4, 5, and missing
> configuration detection by code) and T227 (the AI half: 2B, natural-language suggestions, per-field review).

## 1. Product and design direction

The screen should communicate that the business owner is preparing a digital employee, not configuring an AI model.

The experience should support two complementary paths:

- **AI-assisted configuration:** The owner describes the desired receptionist behavior in natural language and receives structured suggestions.
- **Manual configuration:** The owner can inspect and edit every individual setting without using AI.

Design principles:

- Premium, professional, enterprise-level interface with minimal visual noise.
- Progressive disclosure: important information first; advanced details when needed.
- Natural Hebrew RTL experience, including correct handling of English text.
- AI assistance should feel integrated into the product, not like a separate chatbot.
- Avoid excessive gradients, decorative AI imagery, childish illustrations and unnecessary animations.
- Maintain consistency with the existing application design system.

## 2. Proposed screen structure

### A. Receptionist profile — centerpiece

Make this the first and most prominent section. Display a concise summary of the receptionist’s current personality and behavior.

Example profile: “חברותית, נעימה ומקצועית” with a short explanation that she represents the business professionally, speaks naturally and keeps answers concise.

Requirements:

- Generate a concise, human-readable profile summary from the current settings.
- Display relevant personality attributes as compact labels.
- Allow the profile to be refined through AI assistance.
- Clearly indicate when the profile is incomplete.
- Never imply that a draft profile is published.

### B. AI-assisted configuration

Introduce a natural-language configuration experience. The owner should be able to describe the receptionist they want in their own words.

Example: “אני רוצה מזכירה נעימה ומקצועית, שתדבר בגובה העיניים, תענה בקצרה ולא תישמע רובוטית. אם לקוח מתלונן, שתעביר אותו אלינו.”

The AI should:

- Interpret the owner’s description.
- Generate structured suggestions for relevant receptionist settings.
- Briefly explain what each suggestion means.
- Show the current value alongside the proposed value when applicable.
- Allow approval, editing and rejection of each suggestion.
- Provide an option to approve all suggestions.

Each suggestion should distinguish the current value, proposed value, reason, and information source where available. Sources may include the owner’s description, existing business knowledge, setup interview or system default.

Important behavior:

- AI must not silently change settings.
- Existing owner-defined values must not be overwritten by default.
- Suggestions must be editable before approval.
- No API key or no applicable suggestions should produce a clear non-error state.
- AI-generated content must pass existing configuration validation rules.
- Reuse and extend the existing “הצעה מתוך הראיון” capability where appropriate; do not create disconnected suggestion systems.

### C. Individual settings

Retain all existing receptionist capabilities, but organize them into intuitive groups.

1. **אופן הדיבור**
   - Tone
   - Reply length
   - Languages: Hebrew and English
2. **פתיחת שיחה**
   - Greeting
   - Ability to edit and preview the greeting text
3. **גבולות והתנהלות**
   - Topics the receptionist must avoid
   - Human handover conditions
   - Relevant additional instructions

Design requirements:

- Use clear labels and short contextual explanations.
- Provide examples where they help owners understand implications.
- Prefer understandable options over technical terminology.
- Use progressive disclosure for advanced configuration.
- Preserve all existing functionality and validation.
- Allow manual editing regardless of whether AI has been used.
- Do not remove settings merely to make the screen appear simpler.

### D. Save and publish status

Preserve the existing save, undo and publish workflow. Make the distinction between saved changes and published changes immediately understandable.

- The owner can identify what is currently saved.
- The owner can identify whether unpublished changes exist.
- The owner can identify which configuration customers currently experience.
- Maintain existing undo functionality.
- Preserve the separation between saving and publishing.
- Do not introduce automatic publishing.
- Make publishing status visible without overwhelming the main screen.

## 3. Additional AI capabilities

Consider the following capabilities selectively; do not expand the scope into unrelated product areas.

| Capability | Description | Priority |
|---|---|---|
| Generate receptionist profile | Natural-language description converted into structured settings | P0 |
| Improve existing profile | Suggest improvements to current configuration | P1 |
| Contextual suggestions | Recommendations based on existing business knowledge | P1 |
| Explain configuration | Explain what a setting means and why it matters | P1 |
| Missing configuration detection | Identify important fields that remain incomplete | P1 |

Suggestions must be actionable rather than generic. Example: “Your receptionist supports English, but the greeting is currently written only in Hebrew. Consider adding an English greeting.”

## 4. UX states and edge cases

| State | Expected experience |
|---|---|
| Empty configuration | Encourage creating the first receptionist profile. |
| Partially configured | Clearly identify incomplete settings. |
| Fully configured | Show a concise profile summary. |
| AI generating | Show a clear loading state without blocking unrelated screen functionality. |
| Suggestions available | Provide a reviewable suggestion interface. |
| No suggestions | Explain that no applicable recommendations were found. |
| AI unavailable | Manual configuration remains fully functional. |
| Unsaved changes | Show a clear save indication. |
| Saved but unpublished | Clearly indicate that publishing is still required. |
| Rejected suggestions | Do not repeatedly force the same suggestions into the interface. |

## 5. Visual and interaction requirements

- Follow the existing enterprise visual direction.
- Maintain consistent spacing, typography, borders and component behavior.
- Avoid unnecessary cards nested inside cards.
- Keep the AI interaction visually distinct but integrated.
- Avoid oversized headings and excessive empty space.
- Ensure the page works well on desktop and mobile.
- Treat Hebrew RTL as the primary design consideration.
- Use subtle transitions only when they improve comprehension.
- Design all interactive states, not just the default state.

## 6. Scope boundaries

In scope:

- T211 receptionist settings screen at `/businesses/<id>/receptionist`.
- Screen layout and visual redesign.
- AI-assisted configuration UI.
- AI suggestion review and approval UX.
- Receptionist profile summary.
- Manual settings organization.
- Screen-specific empty, loading, error and success states.
- Relevant screen-level component refactoring.

Out of scope:

- Test conversations / שיחת ניסיון, including its interface and behavior.
- Receptionist runtime and system prompts.
- Setup agent architecture or onboarding flow changes.
- Business knowledge acquisition architecture.
- Publishing infrastructure changes.
- Changes to other application screens.
- Conversation analytics or automatic learning from customer conversations.
- Testing playground features.

## 7. Implementation guidance

Relevant existing files:

- `apps/web/src/components/receptionist-settings.tsx`
- `apps/web/src/components/receptionist-fields.tsx`
- `apps/web/src/components/receptionist-suggestions.tsx`
- `docs/runbooks/setup-agent.md`

Before implementation:

- Inspect the existing components and their responsibilities.
- Understand current save, undo and publish behavior.
- Identify existing suggestion-generation and approval contracts.
- Review the application design system and existing enterprise UI patterns.
- Produce the redesigned screen using existing capabilities wherever possible.

Do not duplicate existing functionality or introduce unnecessary abstractions. Existing AI suggestion behavior must remain intact unless a specific change is required for the new UX.

## 8. Acceptance criteria

- [ ] The screen immediately communicates what kind of receptionist the owner has configured.
- [ ] An owner can configure a receptionist using natural language.
- [ ] AI suggestions are reviewable individually.
- [ ] Suggestions can be edited, approved or rejected.
- [ ] Existing manual configuration remains available.
- [ ] All existing receptionist settings remain supported.
- [ ] The owner can understand the difference between saved and published settings.
- [ ] Existing undo behavior continues working.
- [ ] AI failure never prevents manual configuration.
- [ ] No changes are made to test conversations or unrelated screens.
- [ ] Hebrew RTL and responsive layouts are properly implemented.

## Final direction

AI should be the easiest way to configure the receptionist, but never the only way.

The owner should be able to get an excellent receptionist by describing what they want in one or two sentences, while advanced users retain complete control over every setting.

Prioritize the experience and visual quality over adding more configuration options. The result should feel like a polished enterprise product, not another generic AI settings dashboard.
