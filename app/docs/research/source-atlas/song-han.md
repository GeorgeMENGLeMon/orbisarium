# Song Han（韩松）高效 AI 计算人物档案

> 来源：从 [Observatory 开发与研究交接](../observatory/handoff-2026-12-02.md) 整理入库；引用数与页面身份为历史截面，未在本轮逐条重核。
> 核查日期：2026-08-04。

## 人物概览

Song Han 最适合被理解为“让 AI 真正跑得动”的研究者：长期研究如何降低模型的内存、算力、带宽与能耗需求，并把算法优化落实到芯片、推理引擎和实际设备上。

公开资料显示他同时具有两组身份：

- MIT EECS 终身副教授、MIT Han Lab 负责人：[MIT Han Lab](https://hanlab.mit.edu/songhan)
- NVIDIA Research Director，领导 Efficient AI 团队并共同领导 NVIDIA Singapore Lab：[NVIDIA Research](https://research.nvidia.com/person/song-han)

他在 Stanford 获得博士学位，导师是 Bill Dally。这里暂时保留“MIT + NVIDIA 并列身份”，不根据页面信息推断他是否已经离开或休假于 MIT。

## Google Scholar 历史截面（2026-08-04）

在 **2026-08-04** 打开的 [Google Scholar 档案](https://scholar.google.com/citations?user=E0iCaa4AAAAJ) 中，最前面的论文是：

| 论文 | 当时页面引用数 | 应怎样理解 |
| --- | ---: | --- |
| Deep Compression | 14,446 | 奠定其模型剪枝、量化与压缩路线 |
| SqueezeNet | 12,821 | 从模型架构层面追求小型化 |
| Learning both Weights and Connections | 10,967 | 早期神经网络剪枝代表作 |
| Deep Leakage from Gradients | 4,463 | 高影响力合作论文，但属于隐私安全分支，不是 Han Lab 的核心主线 |

引用数是动态截面，以后更新人物时应保存抓取日期，不能把它当成永久数字。

## 研究主线

1. **2015–2016：压缩模型并让硬件利用稀疏性**

   [Deep Compression](https://hanlab.mit.edu/projects/deep-compression) 将剪枝、训练后量化和 Huffman 编码组合起来；[EIE](https://hanlab.mit.edu/projects/eie) 进一步把压缩后的稀疏模型变成专门的推理硬件。这一组工作体现了他最典型的方法：算法与硬件协同设计。

2. **2018–2021：从单个压缩模型走向自动部署和 TinyML**

   [Once-for-All](https://hanlab.mit.edu/projects/ofa) 训练一个大网络，再针对不同设备快速选出子网络；[MCUNet](https://hanlab.mit.edu/projects/mcunet) 将神经架构搜索和微控制器推理引擎联合设计，使 ImageNet 级模型可以运行在极小内存设备上。

3. **2023–2025：进入大模型推理**

   [SmoothQuant](https://hanlab.mit.edu/projects/smoothquant) 解决 LLM 激活值异常点导致的 W8A8 量化困难；[AWQ](https://hanlab.mit.edu/projects/awq) 通过激活信息保护少量关键权重，获得 MLSys 2024 Best Paper；[StreamingLLM](https://hanlab.mit.edu/projects/streamingllm) 用 attention sink 支持持续流式推理。

4. **2025–2026：高效生成、长上下文与实时智能体**

   [SVDQuant](https://hanlab.mit.edu/projects/svdquant) 和 [HART](https://hanlab.mit.edu/projects/hart) 把高效计算推进到扩散模型和高分辨率图像生成。最新[论文目录](https://hanlab.mit.edu/publications)又出现 VLASH、StreamingVLM、LongLive、Fast-dLLM、SANA-Video 等工作。判断：他的研究计划正从“压缩已有模型”扩展为“从架构、训练到推理系统，整体设计实时生成式 AI、VLA 和世界模型”。

## 候选追踪入口（自动采集状态：`unverified`）

- 实验室主页：[MIT Han Lab](https://hanlab.mit.edu/songhan)
- 官方论文目录：[MIT Han Lab Publications](https://hanlab.mit.edu/publications)
- 机构档案：[NVIDIA Research](https://research.nvidia.com/person/song-han)
- 学术索引：[Google Scholar](https://scholar.google.com/citations?user=E0iCaa4AAAAJ)
- 代码组织：[GitHub · mit-han-lab](https://github.com/mit-han-lab)
