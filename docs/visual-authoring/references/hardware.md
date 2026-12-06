# Hardware structures and overview/detail explanations

Read with [technical mechanisms](technical.md) and the [common workflow](workflow.md). These lessons come from a bounded CPU/GPU, CUDA, CS:APP and Ascend teaching-figure review. They are reusable design guidance with subject-specific examples. Verify a new architecture against its own source and version.

## [Choose the abstraction and preserve the mechanism](../Visual_Authoring.zh-CN.md#选定抽象层级保留机制)

Decide whether the view explains resource allocation, logical hierarchy, a data/control path, physical layout or one instruction. A chip-resource comparison may use schematic areas. A request trace needs visible connectivity. A physical arrangement needs architecture-specific evidence. Declare illustrative counts and relative areas in accompanying prose or accessible descriptions when they could be mistaken for measured capacity.

Before drawing, identify the objects and relationships needed for the reader's question. For each necessary relationship, determine the source, direction, condition and visible route. Set group membership, adjacency and port sides from that model before arranging shapes. Physical placement claims require the target architecture's evidence. A compact working note is sufficient. A major component connected only to the outer chip boundary needs review when the reader must follow a request through its internals. Add a verified abstraction, show a focused path or explain the omitted relationship in nearby prose. Preserve uncertainty when the source does not establish a connection.

A simplified instruction walkthrough and a detailed datapath answer different questions. Keep the example instruction, operand names and storage identities consistent. The detail can expose ports and selection logic while the overview traces the chosen operation. The graphic positions of repeated display instances do not establish separate physical hardware.

## [Keep mappings identifiable](../Visual_Authoring.zh-CN.md#保持映射可辨认)

- Carry the same selected instance from overview to detail and onward to related figures. A block can retain its coordinate and emphasis when shown inside a grid and assigned to an SM. Distinguish `blockIdx` from `threadIdx` beside their respective coordinate spaces.
- Pair a detail identifier with the selected object's outline. Apply the [straight magnification-guide treatment](composition.md#overview-and-detail) to corresponding edges or corners. Recheck contact, ordering and clearance after moving or resizing frames. Guides must remain distinguishable from dashed control edges.
- Reserve routing space before fixing node sizes. Include label width, straight approach, both arrow wings and separate read/write or request/return anchors. A gap in a group border may help a real route cross it, provided group membership remains clear.
- Show omitted peers with `…` or `⋮` when counts are illustrative. Preserve a specified grid's actual dimensions. A drawn pair of active blocks must not imply two fixed hardware slots. Scheduling assignments and pending states require their stated example conditions.
- When a detail is outside a narrow viewport, provide local scrolling and, when useful, a direct detail jump with a way back. Verify the same highlighted instance at both destinations.

## [Use internals that explain the object](../Visual_Authoring.zh-CN.md#用内部形状解释对象)

| Object and reader task | Useful treatment | Verify |
| --- | --- | --- |
| Register file as a collection | A shared body containing a few labeled register cells and an ellipsis | Cell labels such as R0/R1 are illustrative unless the architecture uses them. Parallel short lines can look like prose. Memory hierarchy and read/write semantics remain explicit. |
| Register file in a detailed datapath | A clear storage body with named source/destination and data ports | Keep input and output directions and the source's port identities. Interior cells are optional when ports carry the explanation. |
| Instruction queue | Name it Instruction queue. Add a short sequence of instruction slots if ordering matters. | Distinguish queued instructions, dispatch and returned data. Slots must not imply an undocumented capacity or instruction format. |
| ALU or other circuit component | Use a source-appropriate circuit symbol when it supports datapath reading | Preserve operands, result, operation selection and condition outputs. A conceptual overview may use a simple labeled component. |
| Disk or persistent store | A familiar cylinder can help identify storage | The symbol alone does not establish a database, file format, persistence contract or storage hierarchy. |
| Repeated compute resources | A small repeated array or peer blocks with a shared role color | Distinguish illustrative repetition, exact unit counts and measured areas. Keep logical groups separate from asserted physical placement. |

Use icons where they add recognition. In a dense datapath, meaningful shapes, ports and labels often carry more information than additional pictograms.

## [Color and type support the reading task](../Visual_Authoring.zh-CN.md#配色和字体服务阅读任务)

Retain a compact role mapping across the related figures. In the reviewed teaching set, compute, control/interface, cache and other storage use distinguishable roles. The exact mapping belongs to that figure family. An interface may use a pale derived tint while a key operation keeps the stronger role fill. White interiors remain an option for subordinate or unclassified objects. Check unexpected omissions and optical balance before choosing a tint.

Repeat short labels such as Control or L1 cache when they help a reader decode smaller repeated regions. A short leader can associate one label with tiny marks. Put long qualifications in nearby prose. Retain necessary conditions and meaningful stage labels on the figure. Use [the scoped font preference](composition.md#typography) for conceptual teaching diagrams, remeasure labels and keep technical code or symbols legible in their appropriate face.

## [Apply the review to a representative path](../Visual_Authoring.zh-CN.md#用代表路径完成检查)

Trace one example appropriate to the figure, such as a chosen block's assignment, an instruction's operands/result/PC update, an L2-miss request or a DMA copy in each direction. Check the response path whenever it belongs to the reader's question. A one-direction example trace can be valid when its scope is explicit.

Inspect separately the endpoints, direction, junctions, labels, group boundaries and connections within each layer. Then compare the overview, detail, PNG and intended embedding for identity, type ratios, color roles and current revision. A neat arrangement of modules still needs its essential relationships. Record a source gap explicitly instead of drawing a plausible-looking route.

These sources illustrate why version and abstraction matter. The [CUDA hardware model](https://docs.nvidia.com/cuda/cuda-programming-guide/01-introduction/programming-model.html#gpu-hardware-model) describes a conceptual GPU and architecture-dependent resources. The [GPU performance background](https://docs.nvidia.com/deeplearning/performance/dl-performance-gpu-background/#gpu-architecture-fundamentals) uses simplified memory and execution models. Check the relevant official material for the actual target. Original figures, private discussion history, fonts and project-specific artifacts stay with their owners.
