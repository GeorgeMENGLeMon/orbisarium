# Recovered Experiments and Results

## 三种记录分开看

**工程 smoke test / canary** 检查原件完整性、控制流、checker 边界或事务。
公开 dossier 中有 typed-provenance、forced-interruption、transactional
side-effect、MoE routing verifier 等案例。这些可以转成小型回归测试的参考。

**领域实验计划** 描述可能怎样比较算法、数据、指标与条件。旧本地库有大量
`planned` 项，本轮不把它们计作执行结果。

**执行与评估记录** 保存程序报告的状态和指标。Azure dump 中各有 106 和
104 条，并不一一等价于两个同样数量的成功实验。缺失输入、unsupported
execution mode 和不完整数据/指标会留下阻断记录，应该保留而不是删掉失败。

## 代表性公开案例

| 案例 | 原始记录 | 本轮用途 | 证据边界 |
| --- | --- | --- | --- |
| Typed-provenance replay | `dossier_0e093fbc1e09444a832388329058d8ea` | 校验完整性和结果标签 | 不是领域收益证明 |
| GQA semantic smoke | `dossier_8105fdd0ffc847e5b3d3fa3416969df9` | 保留字段与验证条件的案例入口 | 未重新核验算法性能 |
| Transactional side-effect | `dossier_d8483b922bfd47328c38c76bc54b060d` | 参考事务失败保护测试 | 未运行旧执行器 |
| Synthetic event study | `dossier_35f345d1629b47a39d008252283835ab` | 区分 synthetic 与外部数据 | 不能推断真实市场/事件效果 |

记录标题、ID、privacy 和更新时间来自隔离恢复；更细的执行数据仍在本机。
我们没有运行旧实验，也没有调用模型、GPU 或云 API 来完成实验。

## 下一次真正恢复某项实验

选单项 -> 找到对应计划、原件、数据和代码版本 -> 核对 baseline/treatment
确实不同且任务匹配 -> 验证指标与失败条件 -> 隔离复现 -> 报告不确定性。
若原件不可恢复，明确报告缺口，不用新的模型回答填补旧实验数据。
