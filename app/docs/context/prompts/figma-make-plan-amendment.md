# Figma Make — Plan Amendment Prompt

Use this after the initial high-fidelity prototype Plan and before Build.

```text
Before Build, amend the Plan with these corrections.

1. LIBRARY VISUAL SOURCE OF TRUTH

Do not approximate Library from Stream styling.

The Library / Approved Desktop Figma frame is authoritative.

Before implementing Library, successfully load and inspect the actual attached Library / Approved Desktop design context.

If the Library frame cannot be read correctly, do not invent or approximate its visual layout. Stop the Library portion and request the correct design context.

2. DEMO RELATIONSHIP SAFETY

Do not mark unverified relationships between real people, labs, or companies as factual merely for prototype convenience.

Remove or replace any questionable factual demo edges such as inferred affiliations, authorship, or co-publication unless they are explicitly grounded in the supplied design/spec.

For prototype-only relationships:
- use clearly synthetic demo entities, or
- label the relationship as similarity / hypothesis / demo.

The prototype must not visually present fabricated real-world relationships as facts.

3. COLOR PALETTE REVISION

The current cool blue-gray palette feels too cold.

Keep pure white as the primary content background, but replace cool secondary grays with a more neutral, slightly warm grayscale.

Preferred direction:

Main background:
#FFFFFF

Subtle surface:
#FAFAF9

Secondary panel:
#F7F7F5

Selected background:
#F2F2F0

Default border:
#E5E5E2

Soft divider:
#ECECEA

Primary text:
#1F1F1D

Secondary text:
#686865

Muted text:
#90908C

Keep the existing blue accent only for:
- unread
- focus
- active interaction

Do not introduce beige or cream styling.
The result should remain modern, neutral, editorial, and research-oriented.

Apply this palette consistently to:
- global rail
- Stream
- selected Event
- Context rail
- Target Context
- Library graph surface
- pills and controls

4. VISUAL AUTHORITY

The attached Figma Design remains the visual source of truth.

If this palette revision is adopted in Make and judged better, it is still an exploration until we update the Figma Approved Visual Spec afterward.

Do not change any other architecture or interaction decisions in the Plan.

Return the amended Plan summary only.
Do not Build yet.
```
