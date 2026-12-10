# Pilot Assessment System v0.1.0-rc.5

此 Windows x64 候选版用于从 eVTOL 模拟器的 100 Hz CSV 生成飞行员讲评。用户验收状态为 `pending`。

1. 核对随包提供的 SHA-256，将整个 ZIP 解压到可写目录，运行根目录的 `PilotAssessment.exe`。
2. 在「飞行日志评估」中选择与本次飞行相符的训练场景，点击「选择 CSV」，选择一趟原始模拟器记录。
3. 如需保存训练历史，填写飞行员标识，勾选「保存到本机训练档案」，并填写能唯一标识本趟的训练批次。
4. 点击「生成讲评报告」查看各科目的判定和参考分。点击「打开讲评报告」逐项回看 performance 和对应的原始信号。
5. 点击「打开结果目录」可取得本次生成的 `report.html` 和 `report.json`。结果保存在 `%LOCALAPPDATA%\PilotAssessment\Briefings` 下。开启档案时，同一目录下的 `history.sqlite` 保存训练摘要。

打开旧版项目或编辑既有模型时，在解压目录的 PowerShell 中运行：

```powershell
.\PilotAssessment.exe --legacy-workbench
```

系统框架图、贝叶斯模型图和两个场景的驾驶舱录像见[本版本项目介绍](https://github.com/Foreverlongdamai/pilot-assessment-AI-system/tree/v0.1.0-rc.5#readme)。
