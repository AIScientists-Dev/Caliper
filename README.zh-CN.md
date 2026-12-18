<div align="center">

# Caliper

### 放手让 AI 助手干活，Caliper 告诉你什么时候该看一眼

[English](README.md)

</div>

Caliper 不是 AI 助手，它自己不干活。它待在你已经在用的编程助手旁边，读这些助手留在你电脑上的记录，判断哪几件活需要你看一眼。你定多久被叫一次，比如每 10 件活叫一次；Caliper 挑最可能出错的叫你，没叫你的那些后来错了多少，也算给你看。

打个比方：AI 助手是发动机，能干活、能自己跑，靠的是它；Caliper 是仪表盘上的自动驾驶档位（六级里的 L2 到 L4，用一个旋钮设）和驾驶员注意力提醒，管的是什么时候放手、什么时候叫你、放手的代价是多少。

| Caliper 是什么 | Caliper 不是什么 |
|---|---|
| 守在 AI 助手旁边的一层，只读它们的记录 | 不是 AI 助手：不写代码、不跑命令、不替你干活 |
| 在你定的比例之内，挑出需要你看的活 | 不是"全部自动批准"，也不负责拦截：批准和拦截仍由 AI 助手自己的权限设置决定；Caliper 保证发布这类有风险的操作一定摆到你面前 |
| 把没叫你的活的出错率摆出来 | 不是云服务：Caliper 不往外发任何东西（你的 AI 助手自己用的模型可能在云上；数据敏感就换本地模型） |

**现在支持：** Claude Code · Codex 命令行和桌面版 · 通过 Codex 命令行运行的本地模型（`codex --oss`，或任何兼容 OpenAI 接口的服务；尚未完整实测）。
**计划中：** 其他个人 AI 助手，等它们开放接口后接入。

**适合你，如果**你每天几个小时开着 Claude Code 或 Codex，时间花在盯着它们上；或者你在实验室、医院或公司里用本地模型处理不能外传的数据，需要留下"什么时候有人检查过"的记录；或者你已经让 AI 自己干活，想知道这样做错得有多频繁。如果你要的是一个替你干活的 AI，请用 Claude Code 或 Codex，再把 Caliper 放在旁边。

## 60 秒上手

```bash
git clone https://github.com/AIScientists-Dev/Caliper && cd Caliper
pip install -e .
caliper console --demo     # 先看演示（虚构的活）
caliper console            # 看你自己的 Claude Code 和 Codex
caliper doctor             # 可选：这台机器适合跑哪个本地评判模型
```

浏览器会打开一个 `127.0.0.1` 的页面。你的 AI 的活分成四组：等你回答、请你检查、正在跑、已完成。右边是旋钮。只需要 Python 3.9 或更高：不要云账号、不要 API 密钥，也不往 AI 助手里装任何东西（Caliper 只读它们自己的日志）。核心是规则加统计，只用 Python 标准库。可选一个本地评判模型（比如 Ollama 跑 Qwen4），让步骤名称、含糊的回复和经验规则更准，见 [docs/LOCAL.md](docs/LOCAL.md)（英文）。

<p align="center"><img src="docs/img/console-top.png" alt="Caliper 控制台演示数据：两个 AI 在等回答，一件活请你检查。右边旋钮设为大约每 10 件叫一次，显示为 L4 校准级；最近 7 天 190 件里有 18 件叫了你，自己跑完的 172 件里后来有 15 件被发现不对。" width="860"></p>
<p align="center"><sub>演示数据（虚构的活）。运行 <code>caliper console --demo</code> 可以看到同样的画面。界面是英文的。</sub></p>

## 自动驾驶分级

<p align="center"><img src="docs/img/levels-zh.png" alt="AI 助手的自动驾驶分级：L0 手动、L1 建议、L2 监督、L3 有条件、L4 校准、L5 全自动（不提供）。Caliper 的旋钮覆盖 L2 到 L4。发布、删除临时目录以外的文件、强推、删除云资源、运行网上下载的安装程序，在任何级别都要你点头。" width="900"></p>

| 级别 | AI 自己做什么 | 什么还会来找你 |
|---|---|---|
| **L2 监督** | 自己干，你在旁边看 | 任何反常的地方，你也经常看一眼 |
| **L3 有条件** | 在划好的范围里把活干完 | 它的提问、危险步骤、Caliper 标出来的活 |
| **L4 校准** | 大多数活从头做到尾 | 大约每 10 或 20 件叫你一次，挑最可能错的；其余的错误率量出来摆给你看 |

L0（活是你自己干）和 L1（每处改动都要你批）在旋钮以下。故意不做 L5：对外发布、删除临时目录以外的文件夹、强推、删除云资源、运行网上下载的安装程序，不管旋钮拧到哪都会摆到你面前。为什么 L4 不等于"全部自动批准"，以及每一级的例子，见 [docs/HOW-IT-WORKS.md](docs/HOW-IT-WORKS.md)（英文）。

## 旋钮

只有一个设置：多久叫你一次，从每件都叫到每 20 件叫一次。AI 停下来问你、你自己插手、Caliper 把做完的活标出来，都算进额度；Caliper 只用剩下的额度去标。不用点按钮：你的下一句话就是反馈（"谢谢"算对，"不对，重做"算错）；AI 在等你回答不算出错。背后的统计（小的逻辑回归打分、自适应共形控制、前序方式计算错误率）见 [docs/HOW-IT-WORKS.md](docs/HOW-IT-WORKS.md)（英文）。

## 实际效果

<table>
<tr>
<td width="60%"><a href="docs/img/console-check.png"><img src="docs/img/console-check.png" alt="一件做完的 Claude Code 活被标出来请你检查：四个步骤，最后一步"发布"标红，一行写明原因，下面两个按钮。"></a></td>
<td valign="middle"><b>编程 AI</b>。Claude Code 和 Codex 的活集中在一处：哪些等你、哪些要查（写明为什么）、哪些自己跑完了。已可用。<br><br><code>caliper console --demo</code></td>
</tr>
<tr>
<td><a href="docs/packs/rnaseq.md"><img src="docs/img/rnaseq-hero.gif" alt="对话页面在 airway RNA-seq 数据上的一次真实运行：提问、计划，然后是带基因表、火山图、热图和可信度分数的回答。"></a></td>
<td valign="middle"><b>基因组：RNA-seq</b>。选好数据，用大白话提问。DESeq2 在你自己的机器上跑，每个答案都带可信度分数；低于你设的标准就交给人。研究原型。<br><br><a href="docs/packs/rnaseq.md">RNA-seq 领域包：界面、安装、人工核对过的一次运行</a>（英文）</td>
</tr>
<tr>
<td><a href="docs/packs/biostats.md"><img src="docs/img/biostats_km.png" alt="生物统计领域包在 GBSG2 乳腺癌试验上画的生存曲线：激素治疗对未治疗，带风险人数，风险比 0.69，标为可以直接用。"></a></td>
<td valign="middle"><b>临床统计</b>。生存分析、Cox、亚组、基线表，每个结果标"可以直接用"或"需要统计师复核"，并写明原因。研究原型。<br><br><a href="docs/packs/biostats.md">生物统计领域包：界面、安装、和 R 的核对</a>（英文）</td>
</tr>
</table>

其他领域包（ChIP-seq、硬件设计、实验仪器）：[docs/packs](docs/packs/README.md)（英文）。

## 测评

硬件设计，公开的 Omninvent 数据集，213 个设计，200 次随机划分。不用 Caliper 时 11.3% 的设计是错的。每一行要求"不经人工放行的设计里，错的不超过这个比例"。

| 承诺 | 不经人工直接放行 | 放行里错的比例 | 承诺被打破的划分 |
|---|---|---|---|
| 5% | 4% | 5.2% | 8 / 200 |
| 10% | 64% | 3.2% | 3 / 200 |
| 20% | 98% | 11.0% | 0 / 200 |

只有一个系统、跑了一次；注意事项和复现方法见 [docs/HOW-IT-WORKS.md](docs/HOW-IT-WORKS.md#benchmark-details)（英文）。

## 路线图

在仓库右上角点 Watch > Custom > Releases，下面每一项上线时你会收到通知。

- 常规问题自动替你回答，需要你点的事更少。
- 第二意见：拿不准的结果先交给更强的模型复核，再决定要不要找你。
- 更多领域的公开测评。
- 自动化实验室：通过仪器自己的接口操作实验室仪器（移液工作站、酶标仪），在该叫人的时候叫人来看。
- 接入其他个人 AI 助手，等它们开放接口。

## 现状

研究预览版。已可用：Claude Code 和 Codex（命令行和桌面版）的控制台、旋钮、经验规则、可选的本地评判模型、Omninvent 测评。原型：RNA-seq、ChIP-seq 和生物统计领域包。即将推出：其余的领域包和免手动模式。更多（英文）：[工作原理](docs/HOW-IT-WORKS.md) · [本地和实验室部署](docs/LOCAL.md) · [架构](docs/DEVELOPERS.md)。

## 许可

Apache License 2.0，见 [`LICENSE`](LICENSE)。
