import type { WorkbenchEvent } from './types';

export const exampleEvents: readonly WorkbenchEvent[] = [
  {
    id: 'demo-agent-tools',
    dataKind: 'demo',
    title: '示例 A：Agent 的工具调用与错误恢复',
    entity: { id: 'demo-lab-a', name: 'Example Lab A', kind: 'lab' },
    sourceLabel: '示例材料',
    sourceUrl: null,
    publishedAt: null,
    blocks: [
      { id: 'a-context', heading: '背景', text: '这是一条虚构的 Agent 研究材料，用于练习阅读界面的结构，不代表任何机构发布了新成果。' },
      { id: 'a-question', heading: '研究问题', text: '一个 Agent 在工具调用失败后，应该重试、修改输入，还是请求人的帮助？' },
    ],
  },
  {
    id: 'demo-inference',
    dataKind: 'demo',
    title: '示例 B：Inference 系统中的延迟与吞吐量',
    entity: { id: 'demo-person-b', name: 'Example Researcher B', kind: 'person' },
    sourceLabel: '示例材料',
    sourceUrl: null,
    publishedAt: null,
    blocks: [
      { id: 'b-context', heading: '背景', text: '这是一条虚构的系统研究材料。这里没有真实的 benchmark、发布日期或独立验证结论。' },
      { id: 'b-question', heading: '研究问题', text: '怎样在相同硬件与输入条件下，同时观察请求的 latency 和系统的 throughput？' },
    ],
  },
  {
    id: 'demo-multimodal',
    dataKind: 'demo',
    title: '示例 C：多模态任务中的证据与解释',
    entity: { id: 'demo-lab-c', name: 'Example Lab C', kind: 'lab' },
    sourceLabel: '示例材料',
    sourceUrl: null,
    publishedAt: null,
    blocks: [
      { id: 'c-context', heading: '背景', text: '这是一条虚构的多模态研究材料。示例中的问题可以用于阅读练习，但不应被当作当前新闻。' },
      { id: 'c-question', heading: '研究问题', text: '如何区分模型直接观察到的视觉 evidence 与根据上下文作出的 inference？' },
    ],
  },
];
