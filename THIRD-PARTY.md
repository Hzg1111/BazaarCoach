# 第三方组件

原始许可按下表随源码或运行时提供。项目适用于非商业用途。请保留各组件的版权声明和许可。

2.4.1 修改了 AlphaBazaar 的 `CardInstance.cs`、`Combatant.cs`、`CombatEngine.cs`、`ActionExecutor.cs` 和 `CombatRules.cs`。改动包括永久标签、格位校验、开战准备、死亡与摧毁触发、强制使用、周期结算、多重施放排队和未覆盖效果识别。

2.4.0 修改了 AlphaBazaar 的 `CardInstance.cs` 和 `CombatEngine.cs`。战斗中更换附魔时，原本使用弹药的物品保留剩余发数，开战和主动装填仍按原规则处理。野怪验证会记录生命损失的最高值和比例，供战报估算经验。

自 2.1.1 起，随附的 AlphaBazaar 沙盒源码中 `CombatRules.cs`、`CombatEngine.cs` 与 `ActionExecutor.cs` 有本地修改，用于区分胜负与战后奖励、记录开战生命及支持变形附魔和镜像复制。2.1.4 补充了摧毁事件的目标和归属判断。2.1.5 优化了触发器匹配，合并只有冷却推进的空帧，支持训练靶首次击杀后的累计伤害记录，并调整了仓库被动效果、冻结触发与解除冻结的处理。2.2.0 调整了 `RunContext.cs` 与 `CombatEngine.cs`，校准商店牌面时使用无对手环境，并优化批量战斗中的触发器查找。上游版本号仅指基础源码。

| 组件 | 来源与用途 | 许可位置 |
| --- | --- | --- |
| AlphaBazaar | [dgyzmyx649/AlphaBazaar · f438bf0](https://github.com/dgyzmyx649/AlphaBazaar/tree/f438bf0ecc63cc53903480962fc424397c77f9c4/bridge/sandbox)，使用 9 个沙盒战斗引擎 C# 文件，编入 CoachBattle.dll | [PolyForm Noncommercial 1.0.0](https://polyformproject.org/licenses/noncommercial/1.0.0/)，源码 `vendor/AlphaBazaar/LICENSE`，安装后 `licenses/AlphaBazaar.txt` |
| CPython 3.12.16 x64 | [Astral python-build-standalone](https://github.com/astral-sh/python-build-standalone/releases/tag/20261215)，离线计算环境，打包时略去调试符号和字节码缓存 | 安装后 `runtime/python/LICENSE.txt` 及随附组件许可 |
| PowerShell 7.6.11 x64 | [Microsoft PowerShell](https://github.com/PowerShell/PowerShell/releases/tag/v7.6.11)，独立战斗进程和 .NET 运行环境，含 Newtonsoft.Json 与编译工具 | 安装后 `runtime/pwsh/LICENSE.txt`、`runtime/pwsh/ThirdPartyNotices.txt` 和各模块许可 |

两个运行时的下载地址及 SHA-256 固定在源码 `scripts/runtimes.lock.json` 与安装后的 `licenses/runtimes.lock.json`。安装后路径均相对于 `BepInEx/BazaarCoach/`。

玩家单独安装 [The Bazaar](https://store.steampowered.com/app/1617400/)、[BazaarPlusPlus](https://github.com/BazaarPlusPlus/BazaarPlusPlus) 及其 [BepInEx](https://github.com/BepInEx/BepInEx) 加载器。发行包不包含这些项目的程序集、游戏数据库、翻译文件、玩家对局或模型权重。相关名称和商标归各自权利人所有。
