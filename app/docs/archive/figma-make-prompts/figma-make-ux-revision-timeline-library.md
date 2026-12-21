# Figma Make — UX Revision Prompt: Timeline, Library Graph, Entity Profiles, IA

Status: exploratory Make revision. Not yet approved Figma authority.

Use this against the current GetInformation Make prototype/plan.

```text
Refine the current GetInformation interactive prototype based on the following UX review.

IMPORTANT:
Do not discard the existing product model. Preserve the warm-neutral palette and overall research-workstation character.
Treat this as a UX refinement pass, not a visual redesign from scratch.

==================================================
1. HOME / STREAM TIMELINE — ENTITY NODES ON THE AXIS
==================================================

The current Stream timeline separates the vertical timeline spine from the entity/avatar circles.

Change this.

The circle is not merely an avatar. It represents the ENTITY at a specific temporal point.

The vertical timeline line should pass through the centers of the entity circles/nodes.

Visual model:

date label        entity node + time         event content
                  |
TODAY             ● 10:42  Anthropic         How Claude is uplifting...
                  |
                  ● 09:18  Anthropic         Project Swap...
                  |
                  ● 08:05  Tri Dao           New systems paper...
                  |
YESTERDAY         ● Sep 28 OpenAI            Research release...
                  |

Requirements:
- one visually continuous timeline axis;
- entity circle sits directly on the axis;
- timestamp is positioned immediately beside the entity node;
- entity name and event title follow to the right;
- unread indicator remains separate from the timeline node;
- date labels remain lightweight on the far-left side;
- line means chronology only, not causality.

The experience should communicate:
“At this time, this entity published / changed / did this.”

Do not use a detached spine column with avatars floating in a separate event column.

==================================================
2. THREE-DAY SLIDING WINDOW
==================================================

Home/Stream is the quick view of recent collected information.

Default:
Today + Yesterday + Day -2

Provide simple previous/next window navigation.

Example:
Window 0:
Today / Yesterday / Sep 27

Previous:
Yesterday / Sep 27 / Sep 26

Previous again:
Sep 27 / Sep 26 / Sep 25

Requirements:
- always show three consecutive days;
- preserve smooth chronological continuity;
- provide a “Latest” action to return to the newest three-day window;
- do not replace this with pagination cards.

==================================================
3. LIBRARY GRAPH — SPATIAL FORCE GRAPH, NOT CANVAS PAN
==================================================

The current graph lets a normal drag translate/pan the whole graph.

Change the default interaction.

The graph should feel spatial and alive, closer to an Obsidian local graph / force-directed knowledge space.

Requirements:
- selected entity remains anchored near the center;
- dragging a NODE temporarily pins/repositions that node;
- connected nodes respond with spring/force movement;
- releasing the node lets the force simulation settle naturally;
- selected node remains the semantic center of gravity;
- ordinary left-drag on a node should move the node, not the whole canvas;
- canvas pan, if retained, should be secondary (for example Space+drag, middle-drag, or an explicit pan mode);
- trackpad/mousewheel zoom is acceptable;
- keep the experience 2D unless a 3D/WebGL implementation clearly improves usability.

The desired feeling is spatial depth/inertia, not a static diagram translated across a flat canvas.

==================================================
4. ENTITY LIBRARY — LINKEDIN-LIKE RESEARCH IDENTITY PAGE
==================================================

The selected-person page is currently too sparse and too much like a README/debug profile.

Redesign person entities into a research identity page inspired by the information density of LinkedIn / Google Scholar, while preserving GetInformation’s quieter editorial visual language.

For PERSON profiles, include:

Header:
- real portrait/avatar when a reliable source is available;
- full name;
- current role/title;
- current organization;
- concise one-line research identity;
- optional location only when useful and grounded.

Remove text such as:
“Person · selected from local semantic graph”

Replace it with real identity information, for example:
“Chief AI Scientist · Tencent”
or
“Senior Staff Research Scientist · Google DeepMind”

Add a compact external-link row:
- Personal homepage
- Google Scholar
- GitHub
- LinkedIn
- X / social profile when known
- Blog
- ORCID / arXiv / Semantic Scholar where useful

Sections:
- About / biography
- Current role
- Career / affiliation timeline
- Research directions
- Representative works / papers
- Recent signals
- Related entities / concepts
- Open questions

Representative works and Recent Activity items should be clickable.

==================================================
5. IDENTITY RESOLUTION — SAME-NAME PEOPLE MUST BE DISTINCT
==================================================

Library identity resolution is important.

Do not merge people because names match.

Support multiple entities with the same display name using:
- unique entity IDs;
- portrait/avatar;
- current role;
- current organization;
- education/background;
- source profiles;
- disambiguation subtitle.

For example, two different researchers named Shunyu Yao must remain separate entities if they are supported by different source identities.

The UI should make same-name distinction obvious without exposing database/debug IDs.

==================================================
6. RECENT ACTIVITY → READER
==================================================

Recent Activity should be actionable.

Clicking a Recent Activity event should:
- open the corresponding Information/Reader item;
- preserve a clear way to return to the entity profile;
- keep entity/activity context where possible.

Recent Activity is not merely decorative metadata.

==================================================
7. HIDE RAW VERIFICATION DEBUG INFO FROM READING SURFACES
==================================================

The current relationship/profile UI exposes raw fields such as:
- Evidence
- Valid range
- Review state

These feel like backend/debug information when shown directly in the normal reading/profile surface.

Move operational verification detail out of the normal Library profile.

Normal Library/Profile behavior:
- only high-confidence, reviewed information should appear by default;
- optionally show a quiet verified/source-backed indicator where useful;
- show source links and provenance naturally;
- do not expose raw review-state machinery unless the user asks for details.

Detailed operational information belongs in Dashboard:
- identity confidence;
- relationship confidence;
- source coverage;
- review queue;
- freshness;
- capture health;
- missing channels;
- failed imports;
- unresolved evidence;
- scoring / value metrics.

Relationship detail may still offer an optional “Sources” or “Why connected?” drill-down, but not a raw backend card by default.

==================================================
8. INFORMATION ARCHITECTURE — FIVE PRIMARY AREAS
==================================================

Refine the left navigation into five primary product areas:

1. Home
   - the three-day temporal timeline
   - current/recent collected signals

2. Library
   - people
   - labs/teams
   - concepts
   - works
   - semantic/local graph

3. Signals
   - durable library/archive of collected information/events/messages
   - searchable
   - taggable
   - filterable by source/topic/type/date
   - example tags: AI, Finance, Design/UI, Systems, Research

4. Research
   - generated research
   - relationship investigations
   - hypotheses
   - cross-document synthesis
   - potential/latent relationships
   - research questions and follow-up threads

5. Dashboard
   - operational backend / quality / pipeline view
   - source health
   - verification queues
   - confidence / value scoring
   - capture status
   - activity / failures
   - coverage gaps

The current separate “Operations” destination should be absorbed into Dashboard unless a specific remaining utility genuinely needs its own surface.

Bottom area:
- Help menu above profile
- Profile avatar at bottom
- clicking profile opens Settings/account/personalization

Do not create a separate permanent Settings primary nav item.

==================================================
9. SIGNALS LIBRARY
==================================================

Add a dedicated information/signal archive distinct from the entity Library.

Entity Library answers:
“Who / what is this?”

Signals answers:
“What information have I collected?”

Signals items should support:
- title;
- source;
- entity/entities;
- captured/published time;
- tags;
- saved/read state;
- related topics;
- open in Reader.

Use compact table/list/feed views, not large dashboard cards.

==================================================
10. DASHBOARD
==================================================

Create a functional prototype Dashboard so the new nav item is not dead.

The Dashboard is where operational trust/quality information lives.

Prototype modules can include:
- Source health
- Capture activity
- Review queue
- Identity resolution queue
- Relationship review queue
- Coverage gaps
- Freshness
- Confidence/value score distribution
- Recent failures

Keep this visually more utilitarian than Reader/Library.

==================================================
11. RESEARCH
==================================================

Create at least a minimal functional Research surface so the nav item is not dead.

It should hold:
- active research questions;
- generated analyses;
- relationship investigations;
- cross-source synthesis;
- “potential connection” threads;
- saved research artifacts.

Do not build a chat-first UI yet.
The Research surface should read more like a research notebook/workbench than a generic chatbot.

==================================================
12. CURRENT PRIORITY
==================================================

For this pass, prioritize:
A. Home timeline geometry
B. Library graph interaction
C. Person profile redesign
D. Recent Activity → Reader
E. New IA/nav shell
F. Signals/Dashboard/Research minimal functional surfaces

Do NOT spend time on deep AI-generation behavior yet.

==================================================
13. VISUAL CONTINUITY
==================================================

Preserve:
- pure white primary content surfaces;
- warm-neutral secondary surfaces;
- restrained blue interaction accents;
- compact density;
- Geist / Geist Mono;
- quiet editorial research-workstation feel.

Avoid:
- generic social-network visual styling;
- heavy cards;
- flashy 3D;
- large badges;
- dashboard SaaS chrome on the Reader/Profile surfaces.

Before applying changes, first summarize the proposed screen/interaction changes and any assumptions.
Then build only after the plan is internally consistent.
```
