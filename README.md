# BazaarCoach

**《大巴扎》局内野怪模拟与站位优化**　·　Windows 10 / 11 x64　·　Steam 版　·　简体中文

**[下载 2.1.3 Windows 完整包](https://github.com/Hzg1111/BazaarCoach/releases/download/v2.1.3/BazaarCoach-2.1.3-win-x64.zip)**　·　[发布说明](https://github.com/Hzg1111/BazaarCoach/releases/tag/v2.1.3)　·　[SHA-256 校验文件](https://github.com/Hzg1111/BazaarCoach/releases/download/v2.1.3/SHA256SUMS.txt)　·　[反馈问题](https://github.com/Hzg1111/BazaarCoach/issues/new?template=bug.yml)

进对局后按 **F9**，或点 BazaarPlusPlus（BPP）工具栏旁的**双剑**。选野怪时，可以先看挑战第 3 只野怪有多少胜算。逛商店或进入事件时，可以比较只换站位和从仓库换牌的收益。插件在本机按需计算，选择、交易和移动都由你完成。

> 这是独立的第三方插件。与 BPP 和游戏官方均无隶属关系。选怪前使用对战模拟可能带来账号风险。请先阅读[游戏用户协议第 3 节](https://store.steampowered.com/eula/1617400_eula_0)，自行决定是否使用。手动触发和本地计算无法保证合规。

## 安装前准备

| 组件 | 需要做什么 |
| --- | --- |
| Windows 10 / 11 x64 | 确认有游戏目录写入权限和系统自带的 Windows PowerShell 5.1。建议预留至少 1 GB 空间供解压、安装和备份 |
| [The Bazaar](https://store.steampowered.com/app/1617400/) | 通过 Steam 安装 Windows 版游戏 |
| [BazaarPlusPlus](https://bazaarplusplus.com/download) 和 BepInEx 5 | 先按 [BPP 安装教程](https://bazaarplusplus.com/tutorial) 配好插件与加载器。启动一次游戏，确认主菜单出现卡牌图鉴，然后完全退出 |
| BazaarCoach | 完整包自带专用 Python 3.12 和 PowerShell 7，无需额外安装运行环境、启动 Codex 或配置模型和密钥 |

2.1.3 验证时使用的游戏版本为 **1.0.13638**，BepInEx 为 **5.4.23.5**，BPP 为 **6.8.2**。BPP 是必需依赖。BazaarCoach 有独立的 DLL 和运行目录，不修改 BPP 的 DLL 或更新文件。其他版本组合需要实测。

## 第一次安装

1. 在[发布页](https://github.com/Hzg1111/BazaarCoach/releases/tag/v2.1.3)的 **Assets** 下载 **`BazaarCoach-2.1.3-win-x64.zip`**。`Source code` 和 `-source.zip` 仅供开发。
2. 核对下载来源和校验值后，将整个 ZIP 解压到本机短路径，例如 `D:\BC`。保留完整解压目录，方便日后自检和卸载。
3. 双击 **`Install.cmd`**。安装器会搜索 Steam 游戏库。如果提示选择目录，请从 Steam 的「管理 → 浏览本地文件」找到包含 `TheBazaar.exe` 的文件夹，粘贴其路径。
4. 看到「安装完成」后，从 Steam 启动游戏。进入对局，等物品和可选项出现再按 **F9**。主菜单不会出现模拟按钮。

<details>
<summary>如何核对安装包的 SHA-256？</summary>

在下载目录打开 PowerShell，运行以下命令。

```powershell
Get-FileHash -Algorithm SHA256 .\BazaarCoach-2.1.3-win-x64.zip
```

将输出的 `Hash` 与 [SHA256SUMS.txt](https://github.com/Hzg1111/BazaarCoach/releases/download/v2.1.3/SHA256SUMS.txt) 里 **`-win-x64.zip`** 对应行的值逐位比较，忽略大小写。如果不同，请先停止安装，重新从本仓库下载。

</details>

## 对局中怎么用

按 **F9** 打开或收起战报。插件根据当前页面选择模拟方式，只分析已拥有的物品。战斗中、等待真人对战、没有物品或选项尚未加载时，可能没有可模拟的牌面。提前按键不会在下一事件自动启动模拟。

| 当前页面 | 先看什么 | 怎么操作 |
| --- | --- | --- |
| 野怪选择 | 每只野怪的开战生命、原位胜率和调整后胜率 | 点选对应行，查看胜场和建议站位。开战生命取首次光环结算后、开战伤害触发前的数值 |
| 商店、事件、战利品、升级 | 原位、仅换位、仓库换阵 | 点选方案，对照击杀场次、伤害、用时和上下场物品。按从左到右的顺序摆放，编号从 **0** 开始，指物品占用的最左一格 |

- **拿不准时复测。** 初测每套 16 场。例如 12 胜对应 75%，即使 16 场全胜也无法保证实战必胜。点击「复测 64 场」可增加样本。「—」表示没有可核实的数据。
- **换牌后手动重算。** 同页挪牌或卖牌后，原结果会保留并标为「调整前战报」。等物品落位再点「重新模拟」。离开当前事件后战报收起。
- **调整窗口。** 拖动标题栏移动战报，点「− / +」每次调整 10%，范围 70% 到 130%。点百分比恢复 100%。大小会保存在本机。点「详情 / 精简」展开或收起说明，长站位可翻页。上述操作不触发复测。

### 为什么伤害更高却没有「荐」？

站位优化用按天数估算生命值的无防御目标比较输出，优先看 **30 秒内的击杀场次**。伤害包含溢出，用时只计击杀场次。能杀掉目标时，单次打出的伤害更高未必能更快击杀。这个比较无法预测真人胜率，候选搜索也可能遗漏更优解。

- 击杀次数相同时，用时要同时满足缩短至少 0.2 秒和至少 2% 两个条件。如果两套都没击杀，伤害至少要提高 2%。插件还会使用相同的随机种子复测，检查提升是否稳定。参考野怪胜场下降的方案不会被推荐。
- 移动钢琴等授予标签的物品时，逐套重算标签与伙伴数量。永久标签和光环授予的标签完全重合时，快照无法区分来源，移开光环后的收益可能被低估。
- 野怪模拟不计入胜负判定后的奖励。产药药水的随机附魔按合法选项等概率抽取，正式服权重可能不同。

## 自检、更新与卸载

| 需求 | 操作 |
| --- | --- |
| 检查游戏更新后能否使用 | 双击 **Check.cmd**，检查本地依赖、完整性和一次离线战斗 |
| 修改快捷键 | 首次启动后退出游戏，在 `BepInEx/config/local.bazaar.coach.cfg` 的 `[Controls]` 下改 `ToggleKey = F9`，支持 F1 到 F12 |
| 更新 | 退出游戏，解压新发布包，运行新版 **Install.cmd**。安装器会备份可识别的旧版本 |
| 卸载 | 退出游戏，双击 **Uninstall.cmd**。助手移到 `BepInEx/BazaarCoach-backups/`，保留 BPP、个人设置和本机数据 |

**找不到双剑或按 F9 没有反应？** 先确认 BPP 图鉴可用，再进入对局点回游戏窗口，等选项加载完成。如果工具栏改版导致双剑隐藏，仍可试快捷键。检查 F 键模式、快捷键冲突和 `BepInEx/LogOutput.log` 中两个插件的加载信息。

**升级后提示缺少依赖或版本不匹配？** 先运行 `Check.cmd`。确认只安装了一份 BPP，已完整解压发行包并用安装器更新。只复制 DLL 会缺少配套运行环境。若游戏程序集或数据结构发生变化，可能需要等待兼容版本。详见[安装位置、故障排查和备份恢复](docs/usage.md)。

## 性能与隐私

2.1.3 在游戏加载时分帧准备隐藏的战报，准备期间不读取牌面。手动请求模拟后，插件在后台写入快照，最多同时运行两个战斗进程。实际耗时会随硬件、物品效果和候选数量变化。

最新快照保存在当前用户的 `%LOCALAPPDATA%\BazaarCoach\live\snapshot.json`，可能包含英雄、生命、金币、物品和事件。BazaarCoach 不上传牌面，不调用 AI，不代操作游戏。BPP 的数据设置由 BPP 独立管理。

## 问题反馈与开发

[提交问题](https://github.com/Hzg1111/BazaarCoach/issues/new?template=bug.yml)时，请注明 Windows、游戏、BPP 和 BazaarCoach 的版本，写清复现步骤、预期与实际结果。模拟偏差可附上野怪名称、天数、物品和站位。只贴脱敏后的必要日志片段，请勿上传账号信息、个人路径、完整快照、整份日志或游戏文件。

[构建与测试](docs/development.md) · [更新记录](CHANGELOG.md) · [第三方声明](THIRD-PARTY.md)

本项目按 [PolyForm Noncommercial 1.0.0](LICENSE) 提供，仅限非商业用途。第三方组件分别适用各自许可。
