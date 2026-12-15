# Yang Gao（高阳）具身智能与视觉表示人物档案

> 来源：从 [Observatory 开发与研究交接](../observatory/handoff-2026-12-02.md) 整理入库；页面身份与论文状态为历史截面，未在本轮逐条重核。
> 核查日期：2026-08-17。

## 身份确认

清华大学交叉信息研究院（IIIS）助理教授 **高阳（Yang Gao）**（非其他同名学者），负责 Vision and Robotics Lab（VAR Lab）；本科毕业于清华计算机系，博士毕业于 UC Berkeley，导师是 Trevor Darrell。

- [清华官方档案](https://iiis.tsinghua.edu.cn/en/People/Faculty/GaoYang.htm)
- [个人主页](https://yang-gao.weebly.com/)
- [VAR Lab](https://iiis.tsinghua.edu.cn/kxyj/ktzjs/sjyjqrsys_VAR_.htm)
- [完整论文目录](https://yang-gao.weebly.com/publications.html)
- [Google Scholar](https://scholar.google.com/citations?user=bo0P2qYAAAAJ&hl=en)（身份已确认，自动读取受限，未填可能失真的实时引用数）

## 核心判断

高阳的长期主线不是简单的“机器人学习”，而是：

> 如何把大量、高维的视觉经验，转换成紧凑、与动作直接相关的表示，从而降低智能体学习真实世界技能的成本。

研究演进路线：**视觉特征 → 潜在世界模型 → 二维动作轨迹 → 三维动作流 → 通用具身策略**

1. **视觉表示学习**：[Compact Bilinear Pooling](https://arxiv.org/abs/1511.06062) 用紧凑表示保留视觉特征之间重要的二阶关系。
2. **样本高效强化学习**：[EfficientZero](https://arxiv.org/abs/2111.00210) 通过学习潜在动力学、改善一致性和价值预测，让基于规划的强化学习在有限交互数据下工作（[公开代码](https://github.com/YeWR/EfficientZero)）。
3. **从人类视频提取动作监督**：[Any-point Trajectory Modeling](https://arxiv.org/abs/2401.00025) 预测图像中任意点的未来运动轨迹，把视频变成更适合机器人策略学习的监督信号。
4. **从二维轨迹走向三维机器人控制**：[General Flow](https://arxiv.org/abs/2401.11439) 从 RGB-D 人类视频中学习语言条件下的三维物体点流，并将其用于闭环机器人操作。

## 当前重点（2025–2026）与开放问题

从[完整论文目录](https://yang-gao.weebly.com/publications.html)和实验室方向看，正在向“通用具身智能系统”集中：

- VLA 模型与自适应推理；
- 人类视频、VR、遥操作和机器人数据的规模化利用；
- 灵巧操作、触觉和力反馈；
- 人形机器人平衡与全身控制；
- foundation model prior 与闭环机器人学习的结合。

**开放问题**：这些项目究竟会汇合成一个共享的数据与策略平台，还是仍然是多个学生主导的独立系统？目前“统一平台”是合理推断，但证据还不充分。

## 推荐阅读顺序

不建议直接按照 Google Scholar 引用量排序：

1. Compact Bilinear Pooling——理解早期表示学习背景；
2. EfficientZero——理解样本效率和模型化规划；
3. Any-point Trajectory Modeling——理解视频如何转化为动作监督；
4. General Flow——理解二维轨迹到三维闭环控制的升级；
5. Data Scaling Laws in Imitation Learning、OneTwoVLA——理解实验室当前的规模化与 VLA 方向。

## 值得跟踪的信号

- 是否出现跨多种机器人共享的 VLA backbone；
- ATM、General Flow、CoPa、触觉和人形机器人项目是否开始共享训练基础设施；
- 触觉与力反馈是否被合并进通用策略，而非停留在专门任务；
- 新论文是否开始系统解决闭环错误恢复；
- 不同数据来源之间是否出现明确的 scaling law。

## 跨档案主题联系（非合作关系）

与 [Yann LeCun](yann-lecun.md) 建立研究主题对照：高阳的 ATM、General Flow 从轨迹和三维流切入，LeCun 的 JEPA 从预测表示和潜在动力学切入，适合并排研究“什么表示最有利于机器人行动”；两者无直接合作关系断言。
