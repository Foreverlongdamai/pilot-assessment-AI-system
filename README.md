# eVTOL 飞行员训练评估系统

飞行员在 VR 模拟器中完成一趟训练后，教员可以从原始飞行日志回答两个问题：这趟的必做任务是否完成？下次练习应该重点看哪一个动作？系统从 100 Hz 的飞行状态和操纵输入计算每个科目的 **performance**，逐项核对必做检查，估计科目能力，并生成可以回看原始信号的个人讲评报告。

## 仿真飞行录像

| 直线加速与定点停止 · 1:00 | 斜向移位与悬停机动 · 2:20 |
|:---:|:---:|
| [![驾驶舱视角：沿彩色标杆航线加速、减速并停在目标附近](docs/media/scn-001-flight.webp)](https://foreverlongdamai.github.io/pilot-assessment-AI-system/#scn-001) | [![驾驶舱视角：斜向移位、升降并建立稳定悬停](docs/media/scn-002-flight.webp)](https://foreverlongdamai.github.io/pilot-assessment-AI-system/#scn-002) |
| [播放原始录像](https://foreverlongdamai.github.io/pilot-assessment-AI-system/#scn-001) | [播放原始录像](https://foreverlongdamai.github.io/pilot-assessment-AI-system/#scn-002) |

本项目是 *Development of AI-Based System for Evaluating eVTOL Pilot Training Effectiveness* 的研究原型。目标是让学员在模拟器中反复练习基础动作，减少对真机、教员和场地的需求。训练向真机的迁移效果及实际节省的成本仍待实验验证。

## 在 Windows 上评估一趟训练

1. 在发布页选择包含「飞行日志评估」的 Windows x64 便携版（自 `v0.1.0-rc.5` 起）。完整解压 ZIP 后双击 `PilotAssessment.exe`。[GitHub Releases](https://github.com/Foreverlongdamai/pilot-assessment-AI-system/releases)
2. 在「飞行日志评估」中选择训练场景，选择该趟的原始 CSV。需要保留个人历史时，填写飞行员标识，勾选「保存到本机训练档案」并填写训练批次。
3. 点击「生成讲评报告」，完成后打开报告。先看本次场景及各科目的必做检查，再展开某条 performance 查看实测值、分档依据、取证窗口和相关信号。结果目录中同时提供离线 `report.html` 和机器可读的 `report.json`。

## 两个训练场景、五个科目

| 仿真场景 | 科目 | 任务要求 |
|---|---|---|
| SCN-001 直线加速与减速 | 直线飞行与速度变换 | 建立并保持 30 节水平地速，控制航迹与航向偏差 |
| SCN-001 | 受控减速与定点停止 | 减速后在 500 米目标点附近停稳，观察初停、修正与终停 |
| SCN-002 悬停机动 | 45° 斜向移位与到点悬停 | 斜向移位后到达参照点并建立悬停 |
| SCN-002 | 定点悬停 | 分别核对四段保持中的位置、高度与航向 |
| SCN-002 | 垂直升降与悬停建立 | 分别核对三次升降后抵达新高度并恢复稳定悬停的情况 |

## 系统框架

![方法总览。由仿真场景和科目要求出发，将一次飞行的日志转化为必做检查、科目能力和训练反馈。](docs/media/framework-overview.png)

框架以 **Mission Task Element（飞行科目）**组织评估。任务设计参考 EASA 的驾驶员执照技能测试条款、FAA 的动力升力航空器认证标准，以及美军 ADS-33E-PRF 旋翼航空器操纵品质规范中的机动描述。每个科目的取证窗口、分档阈值和安全边界结合本模拟器的航线、参照物和日志定义。项目采用了既有 PAV 操纵品质研究中将任务精度、操纵活动和动作阶段联系起来的方法。[FAA Powered-Lift ACS](https://www.faa.gov/training_testing/testing/acs/private_pl_acs_13.pdf) · [Perfect 等，2015](https://doi.org/10.2514/1.G000862) · [Lu 等，2016](https://doi.org/10.2514/1.G001608)

<details>
<summary>展开系统设计细节图</summary>

![框架细节。左列为场景、数据及科目定义，中列为训练和评估流程，右列为贝叶斯模型及其输出。](docs/media/framework-detail.png)

图中的眼动、生理和语音是框架可扩展的观测模态。当前五科目流程从模拟器 CSV 的飞行状态和操纵量计算结果。

</details>

## 从日志提取 performance

一项 performance 是用固定规则从一次动作量出的结果。以定点停止为例，程序在减速阶段寻找地速连续至少 0.5 秒保持在 0.5 m/s 以内的区段，取其中首个地速不超过 0.2 m/s 的采样点作为初停时刻。从这一帧读取位置，就能计算初停误差。之后还会逐轴统计挪动次数，并在动作结束时读取最终停点。

初停和终停共用下表的项目阈值，单位为米。

| 相对 500 米目标点的误差 | D 期望 | A 可接受 | U 不可接受 |
|---|---:|---:|---:|
| 沿航线停短 | ≤5 | >5 至 15 | >15 |
| 沿航线向前越过目标 | ≤3 | >3 至 15 | >15 |
| 横向绝对偏差 | ≤2 | >2 至 5 | >5 |

初停只为进入 U 区的方向生成 performance，每条 U 进入科目模型一次。其余方向的实测位置保留在报告中供回查。终停的各方向均按实测档位进入模型。初停纵向 U 同时构成必做检查失败。从直线飞行到停后修正结束，只要任一帧向前越过目标**超过 15 米**，定点停止科目和本次场景即判为未通过，即使后来退回目标区停准。恰好 15 米在限内。该判据使用飞行器参考点轨迹，日志无法直接确认机体与前方立杆发生接触。[SCN-001 取证及判定实现](src/pilot_assessment/scene_assessment/briefing_scn1.py)

## 从 performance 更新科目能力

![贝叶斯模型。先从日志和观察窗口提取分档证据，再将各档的似然与科目先验逐格相乘、归一化，最后用后验加权计算参考分。](docs/media/bayesian-model.png)

模型给每个能力格点指定观测到 D、A、U 的概率。读入某条 performance 的档位后，把该档位在各格点的似然与当前概率逐格相乘并归一化。更新后的分布用于下一条证据。同一动作派生的关联指标共享预先分配的证据强度，缺测项跳过更新。

上图保留了原 PPT 的三格演算。以减速航迹 D 为例，三个格点等先验，经更新得到 6.2%、26.7%、67.1% 的后验概率。用它们对 20、50、80 三个格点参照分加权，参考分约为 68.3。实际软件使用**九个能力格点**，从完整后验计算科目参考分、分数的后验标准差和低、中、高三个能力区间的概率。四个计分科目各自只使用本科目的观测；定点悬停逐段报告必做检查。[科目贝叶斯模型实现](src/pilot_assessment/scene_assessment/briefing_bayes.py)

## 飞行员最后看到什么

下面是同一飞行员两趟日志中「受控减速与定点停止」的实算结果。两趟最终均停在期望区内，第一次停住时的位置和后续修正过程却不同。

| 记录 | 初停纵向误差 | 停后挪动 | 本科目必做检查 | 本科目参考分 |
|---|---:|---:|---|---:|
| 一次停准 | 停短 2.48 米 | 0 次 | 通过 | 88.6 |
| 停短后修正 | 停短 15.38 米 | 8 次（纵向 6、横向 2） | 未通过 | 74.3 |

第二趟最终仅越过目标 0.89 米，终停纵向为 D。教员可以在报告里依次回看初停前后的地速、纵向位置和杆量，以及停后调整的动作窗口，区分下一次应练习的减速时机和停后微调。规则判定列出未满足的要求；参考分反映已观测分档对科目能力的支持程度。多趟结果按飞行员、训练批次及方法版本存入可选的本地档案，每趟独立估计。

## 从源码运行

Windows 源码环境需准备与仓库一致的 Python 环境、.NET SDK 和 WinUI 构建依赖。安装 Python 项目依赖后，可从仓库根目录启动桌面程序，也可通过命令行直接生成报告。

```powershell
uv sync --locked --all-groups
.\tools\Start-SceneAssessment.ps1 -Build
```

```powershell
uv run python -m pilot_assessment.scene_assessment.briefing_cli ".\flight.csv" --scene SCN-001 --output-dir ".\reports\example"
```

将 `flight.csv` 替换为本机的原始日志。追加 `--pilot P1 --session-id run-01 --history ".\reports\history.sqlite"` 可写入个人档案。也可运行 `.\tools\Open-FlightBriefing.ps1` 从对话框选择 CSV。输入须为原生 100 Hz 时间轴，包含 `Simulation time`、`Phase ID` 以及相应动作的飞行状态和操纵信号。[CSV 入口与数据检查](src/pilot_assessment/scene_assessment/briefing.py) · [SCN-002 取证及判定实现](src/pilot_assessment/scene_assessment/briefing_scn2.py)

当前桌面程序也保留场景评估工作台。早期版本的模型编辑器、可编辑证据和离散贝叶斯网络可参阅产品文档。源码工作区可用 `.\tools\Start-SceneAssessment.ps1 -LegacyWorkbench` 打开原模型工作台。[产品文档](docs/product/README.md) · [随附手册](docs/product/manuals/README.md) · [自定义 Python 操作符示例](developer/examples/operator-extension/README.md) · [便携版构建与验证](tools/release/README.md)
