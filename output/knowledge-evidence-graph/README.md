# Orbisarium Local Graph: Reading Loop

This isolated preview reads the existing Workbench and reviewed Library through read-only connections. It neither imports research records nor changes the main WebUI or Make prototype.

## Try the reading loop

1. [Local Reader](http://127.0.0.1:5206/?event=norm_wb_e97319d8730a2e8019549014): scroll into the Sleep Framework article, open **Relations**, then close it. The document has no recorded links in the current view; the article, version, scroll, and entry focus remain in place.
2. [Preview](http://127.0.0.1:5206/): open **Library**, search **ReAct**, select the concept, and open **Relations**. The line opens the existing relationship Inspector. **Inspect evidence** shows the scope and the fixed [arXiv v3](https://arxiv.org/abs/2210.03629v3) source. The stored excerpt supports method description, not benchmark validation or independent replication.
3. Select the paper node. **Open reading record** opens a metadata-only Reader with a link to the original paper. **Back to graph** restores the previous camera, selected node, and keyboard focus. This is not a captured local copy of ReAct.
4. The flask opens a separate synthetic 6/12/20-node layout test. From 6 nodes, select **Evidence extraction with extended labels**, then **Explore one hop**. Four synthetic nodes join the view without moving existing nodes. This control never writes relationship records.

## Design decisions

- A permanent sidebar would compete with Context and reflow the article. A page switch would detach exploration from the current reading task. A focused dialog keeps the source mounted underneath and is full-width on narrow screens. It does not provide simultaneous full-text reading and canvas interaction.
- Local Graph answers which objects are reachable and how they connect, not how certain a claim is. A short connections list remains useful when there is only one link, or when keyboard or touch navigation is easier than hitting a thin line.
- A thin ring identifies the starting object; subdued hues identify object types. Label density follows the number of visible objects, with complete titles in the object preview and accessible names. Hover/focus reveal context without selection. Solid/dashed/dotted styles separate support states and exploratory semantics; the Inspector communicates the stored predicate, direction, and evidence scope.
- Layout has no running simulation. Existing coordinates are retained when a branch is added. Each explicit expansion adds at most five objects, within the 20-object view limit. Distance and geometric proximity do not create domain relationships.
- An evidence excerpt, source version, and claim history fit in the existing Inspector. Reserve a separate, directed Evidence Graph for verified examples where following supporting and contradictory evidence across multiple versions is harder to do in an ordered list. Keep claim-revision history distinct from source-version history.

## Reproduce

Use `Start.command` to start the local service if it is not running. From this directory:

```sh
../../prototypes/make-bilingual/node_modules/.bin/vite build --config vite.config.mjs
node --test layout.test.mjs
node browser.test.cjs
node walkthrough.cjs
```

The browser checks use installed Chrome, and the recording is `local-graph-walkthrough.webm`. Narrow checks use emulated touch and reduced motion; this is not a physical trackpad or assistive-technology audit.

## Next research

1. Find one real, version-resolved relation from a daily article to another readable item; verify the round trip without adding invented links.
2. Observe denser real neighborhoods before investing in node search, relation filters, durable per-object camera memory, or dragging and pins.
3. Prototype a directed evidence view only when real claims have contrasting sources or revisions. Carry stable object IDs between Timeline and Local Graph; keep filters and camera as view state.
4. Explore Global Graph with aggregated topic navigation and measured load/interaction budgets once the real corpus warrants clustering or progressive loading. Do not treat cluster membership as a fact.
