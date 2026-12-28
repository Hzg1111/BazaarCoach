# 构建、测试与发布

## 代码结构

- `src/plugin` 是单个 BepInEx 5 插件。GUID 为 `local.bazaar.coach`，以 `BazaarPlusPlus` 为硬依赖。插件通过 BepInEx 确认 BPP 启用，尝试定位工具栏。不编译引用 BPP 私有类型，不给 BPP 打补丁。
- `src/engine` 包含 Python 标准库实现的候选站位、模拟调度和安装自检。`battle` 下的 C# 代码和 `vendor/AlphaBazaar` 中 9 个明确列出的源文件编译成独立战斗引擎。
- `scripts/installer` 提供用户安装入口。`scripts/release.py` 校验运行时、构建程序集并按白名单制作两个 ZIP。运行时缓存、游戏 DLL、数据库、个人记录和构建目录不进入源码包。

一次快捷键或点击请求只针对当前页面。Unity 主线程读取可见选项和己方状态，后台写入最新快照，写入完成后才允许启动 Python。每次会话用随机会话标识隔离。C# 和 Python 使用标准输入输出管道，Python 与独立战斗进程也使用本地管道。没有监听端口或控制游戏的指令。

手动模拟时隔 0.25 秒复读一次，连续两次牌位和属性一致才提交。窗口活动时每 0.6 秒检查牌面，保留同页变动前的结果。收起已完成的战报时停止采集，缓存最多 15 秒，重开时立即核对牌面。快照序号和时间戳只负责传输，恢复原牌面可重新使用原结果。退出事件、超时或子进程异常时释放会话。战斗进程以较低优先级运行，按逻辑处理器数量的四分之三向下取整并限制在 1 到 12 路。每份战报单独缓存卡牌定义，独立计算每个随机种子。检查安装时会主动运行一场本机测试，不需要玩家快照。

## 构建

在 Windows x64 上准备 Python 3.12、Steam 正式版 The Bazaar 和已可用的 BPP。发布包的玩家不需要自行安装这个开发用 Python。使用 **64 位** Python 运行，以下命令均在仓库根目录执行。

```powershell
$game = Read-Host '游戏目录'
python -B -X utf8 scripts/release.py --game $game --download
```

`--download` 只下载缺失的两个固定版本运行时，使用 [runtimes.lock.json](../scripts/runtimes.lock.json) 校验 SHA-256。离线构建可将两个已核实的原始归档放在同一目录，按清单键名分别命名为 `powershell.zip` 和 `python.tar.gz`，运行下列命令。

```powershell
$cache = Read-Host '归档目录'
python -B -X utf8 scripts/release.py --game $game --cache $cache
```

构建脚本使用随包 PowerShell 自带的 Roslyn，分别引用游戏目录中的 Mono 程序集和运行时中的 .NET 引用程序集。仅从游戏目录读入引用，输出到临时构建目录和 `dist/`。构建时的系统策略需允许运行已检查的本地脚本。将仓库放在短路径有助于兼容 Windows 文件名长度限制。

## 测试

无需游戏的检查可在 GitHub Actions 或本机运行。每个 C# 测试使用一个独立的 PowerShell 7 进程。

```powershell
python -B -X utf8 -m unittest discover -s tests/engine -v
pwsh -NoProfile -File tests/plugin/test.ps1
pwsh -NoProfile -File tests/plugin/test_size.ps1
pwsh -NoProfile -File tests/plugin/test_hud.ps1
pwsh -NoProfile -File tests/plugin/test_update_install.ps1
pwsh -NoProfile -File tests/plugin/test_transport.ps1 -Python python.exe
python -B -X utf8 scripts/release.py --source-only
```

界面测试用轻量替身执行实际战报代码，验证准备时窗口保持隐藏、提前开关和首次显示不再新建控件。它不能测出 Unity 渲染开销。测试真实首帧需重启客户端并在对局中第一次按 F9。BepInEx 日志的 `HUD prepared` 记录字体与最慢准备步骤，`First open` 记录快照、提交及界面调用的主线程毫秒数。这些数字不含后续渲染与后台模拟，需与游戏进程帧时间分别核对。

完整发布测试使用本地已安装的游戏和 BPP，将必要引用复制到临时目录，放置空的进程占位文件，使用合成的牌面验证两个模式。只对临时副本调用安装和卸载。测试首先刻意省略 BPP，应看到一次依赖错误。之后完成安装、检查、两种模式的初测与复测、卖牌后保留结果和卸载，最后打印 PASS。游戏更新如更改了测试物品名或预设，需要人工复核样例。

```powershell
python -B -X utf8 tests/release_smoke.py --game $game --zip dist/BazaarCoach-2.2.0-win-x64.zip
```

游戏内已安装同版插件时，以下命令可对照真实卡库检查野怪。也可以给命令追加 `--app <解压目录>/payload/BepInEx/BazaarCoach` 测试未安装的完整包。用例会额外启动本机计算进程，建议在没有战斗时执行。

```powershell
python -B -X utf8 tests/transform_combat.py --game $game
python -B -X utf8 tests/opponent_health_combat.py --game $game
python -B -X utf8 tests/tag_combat.py --game $game
python -B -X utf8 tests/aura_order_combat.py --game $game
python -B -X utf8 tests/ammo_combat.py --game $game
python -B -X utf8 tests/timing_combat.py --game $game
python -B -X utf8 tests/timeline_combat.py --game $game
python -B -X utf8 tests/control_combat.py --game $game
python -B -X utf8 tests/freeze_trigger_combat.py --game $game
python -B -X utf8 tests/stash_combat.py --game $game
python -B -X utf8 tests/count_combat.py --game $game
python -B -X utf8 tests/destruction_combat.py --game $game
python -B -X utf8 tests/monster_audit.py --game $game --samples 16
python -B -X utf8 tests/monster_audit.py --game $game --samples 64 --stress --json build/audit.json
```

全量检查以日程表和遭遇卡交叉核对，另测指定事件、教程及其他非禁用正等级预设。不同天数重复出现的预设分别运行。三套合成阵容用于触发存活时间、武器和异常状态相关效果。对照测试每次只改变一项，使用相同种子检查怪物的吸血、附魔、技能、累计值与预设属性是否改变结果。`--stress` 会对暴徒、仙女环与粗鲁机械师更换 8 组种子，每组每套再测 64 场。

生命值在开战光环首次结算后、开战伤害触发前读取。基础生命只用于构造敌人和核验预设，不能用开战数值再次叠加光环。用单发步枪分别造成 5759 和 5760 点伤害，检查暴徒的击杀阈值。发布前用 `--samples 64` 覆盖粗鲁机械师随机换出水银后的镜像分支，可加 `--json <路径>` 保存统计。版本更新如改变暴徒、发条爷爷或仙女环的模板，需要先核对客户端数据再更新测试预期。

标签回归测试从多个初始棋盘复测相同目标站位，比较钢琴相邻、移开及入仓后的加伤。先还原模板与附魔，自当前光环结算结果中识别临时标签，再拟合属性。对照组的永久额外伙伴标签在更换布局后仍应保留。

数量条件分两步验证。`tests/count_combat.py` 先检查 24 档能否生成符合条件的候选，再用战斗进程对比换阵前后的冷却、首击、暴击、生命值和伤害。预选按物品实例计数，分别检查当前品质、附魔、场上数量、相邻位置和技能授予的标签。每档保留原阵，达标的候选仍须通过同一组战斗测试才能获得推荐。

仓库测试用相同的持牌集合切换上阵物品，分别核对只数仓库和同时统计两区的效果。保留原仓库空隙，换下的物品优先填空，无法放下时才紧凑排列。战斗中仓库物品只能按模板参与被动效果，不能自行出手。冻结测试分别检查施放事件、实际增加的冻结时长和解除冻结后下一次出手时间。

站位搜索先保留原位，用上场实例、相邻和方向目标、格子效果以及可能改变结算的同帧顺序合并重复候选。优先保留同尺寸原格替换。变形或动态触发来源等无法确定目标的情况按完整站位区分。

战报以 `refresh <key> limit=N` 请求 24、64、128、256 或 512 个站位。切档只保存选择，点击模拟时才发请求。原始数字参数仍用于移动血线。回包中 `limit` 是请求上限，`tested` 是实际候选数，`rosters` 按上场模板及其数量去重。各档沿用较低档候选，按武器、直伤、灼烧与剧毒来源轮换组合。复测时单独给原阵换位留名额，仓库方案先比较不同输出来源，每种上场组合只取一个代表。

同日估血按 100%、125%、150%、175%、200% 五档评分。普通阵容用逐场曲线取首次达标时间，依赖敌方生命、治疗或护盾的阵容按各档实际击杀时间计算。每个种子只贡献一个五档均值，未达到的档位计 30 秒。调节血线只更新已展示的阵容，按原复测种子重算有联动的方案，回到估血时恢复五档评分。

初筛先验证原阵、直接替换、不同输出核心和武器路线。原阵对参考对手全胜且已有足够多种全胜方案时，落后的候选即使全胜也无法入围，才会跳过对应的参考战斗。血量联动初筛将未测试档位的耗时按零估算，只有这种最乐观情况也无法入围才会提前结束。所有同分方案继续比较。入围后使用独立种子复测。

在本机编译后，可用本地牌面核对加速路径与全量路径。脚本逐项比较入围方案、胜场、逐场轨迹、评分和战报。全量路径关闭缓存与提前结束。

```powershell
python -B -X utf8 tests/replay_compare.py --game $game --worker build/bin/CoachBattle.dll --limit 512 snapshot.json
```

推荐要求参考野怪胜场及主血线击杀数不下降。击杀数相等时，主血线允许的平均用时回退上限为 200 毫秒和原用时 2% 中的较大值。使用独立于初筛的同种子复测结果，对击杀次数、达标时间或未击杀时的伤害进行单侧配对符号检验，按复测候选数校正 5% 门槛。

CI 不包含游戏资源，只验证不依赖客户端的部分。发布前还应在目标版本中实际确认工具栏对齐、快捷键、手动复测、快速切换事件、关闭战报和帧率表现。

## 发布到 GitHub

1. 确认非商业许可、第三方声明和[游戏协议](https://store.steampowered.com/eula/1617400_eula_0)适用于拟发布用途。检查变更记录、VERSION、RuntimePaths.cs 和文档中的版本号一致。
2. 仅将源码仓库推送至 GitHub。不要将 `build/`、`dist/`、`.cache/` 或本地游戏目录加入 Git。不要将整个工作区上传。
3. 完整构建并验证最终 ZIP。源代码专用构建没有重新生成全套校验值，不可直接用其旧校验值发布。
4. 在 Hzg1111/BazaarCoach 创建草稿，标签用 `v2.2.0` 这样的三段版本号，上传 `dist/` 的 Windows 完整包、源码 ZIP 和 `SHA256SUMS.txt`。
5. 确认附件名为 `BazaarCoach-2.2.0-win-x64.zip`、GitHub 生成的 SHA-256 与本地值一致，再发布为最新正式版。更新器从 [GitHub Releases](https://docs.github.com/en/rest/releases/releases#get-the-latest-release) 读取正式版本号、文件名、大小和校验值，用户确认下载时会再查一次。

## 可选的 CNB 更新镜像

1. 在 [CNB](https://docs.cnb.cool/zh/guide/first-repo.html) 创建一个公开仓库，初始化 README。只用它存放更新包。默认分支使用 `main`，其他分支名在 GitHub Actions 仓库变量 `CNB_BRANCH` 中指定。
2. 将仓库路径（如 `my-team/BazaarCoach`）单独写入 [cnb_repo.txt](../src/engine/cnb_repo.txt)，再构建插件。文件留空时客户端仅连接 GitHub，同步任务跳过。
3. 在 [CNB 访问令牌](https://docs.cnb.cool/zh/guide/access-token.html) 中将写权限限定在该仓库的发行版（`repo-release:rw`），将令牌保存到 GitHub 仓库的 Actions Secret `CNB_TOKEN`。令牌只用于同步，切勿放进代码或安装包。
4. 在 GitHub Actions 手动执行 **Mirror stable release to CNB**，核对首次同步。之后发布正式版会自动同步 GitHub 的最新稳定版本。更新包传完并经公开链接回读校验后，任务才替换同一 CNB 发行版 `stable` 下的 `latest.json`。
5. 在可连接两个源的环境检查版本号、文件大小和 SHA-256，再分别断开一个源复测。客户端按本地网络选择先返回有效 ZIP 前缀的地址，下载失败时从另一源重新下载并独立核对同一摘要。两个源都可访问时优先采用 GitHub 的版本信息。GitHub 无响应时，客户端依赖配置的 CNB 仓库提供版本及摘要。请确保仓库始终由发布者控制。

已安装的旧客户端仍按旧版逻辑更新。首次迁移到带镜像地址的版本时，无法连接 GitHub 的用户可从 CNB 的 `stable` 发行版下载 Windows 包，手动安装一次。

[返回首页](../README.md)
