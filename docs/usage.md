# 安装、兼容性与排障

## 运行条件

| 组件 | 来源 | 作用 |
| --- | --- | --- |
| 64 位 Windows 10/11、Windows PowerShell 5.1 | 玩家电脑 | 解压、安装、检测和卸载。需要游戏目录写权限 |
| The Bazaar Windows Steam 版 | 玩家自行安装 | 读取当前选项、已持有的物品与技能、游戏规则和怪物模板 |
| BepInEx 5、BazaarPlusPlus | [BPP 安装器](https://bazaarplusplus.com/download) | 加载游戏插件、提供局内工具栏位置 |
| Python 3.12、PowerShell 7、CoachBattle | 完整离线包 | 快照解析、阵容搜索和本机战斗。运行时在助手专用目录，保持系统 PATH 不变 |

构建和离线测试使用 Steam 客户端 1.0.13638、BepInEx 5.4.23.5 与 BPP 6.8.2。没有锁定 BPP 小版本。其他组合需要实测。暂未提供 macOS、Android、Proton 和其他加载器的发布包。

首次解压、安装和备份会占用额外磁盘空间，建议至少留出 1 GB。不要在 ZIP 内直接运行脚本。完整解压到短路径，避开云同步目录和目录链接。安装、检查和卸载脚本只操作本机文件。双击命令使用单次进程的 PowerShell 执行策略参数，不修改系统策略。请核实来源和下载校验值后再运行。

## 常用操作

- **检查更新**　按 F9，点标题栏的「更新」。选择「检查更新」，有新版时再点下载。看到「等待退出游戏」后，正常退出游戏，稍等片刻再启动。更新页会显示当前版本。
- **启动提醒**　默认关闭。开启后每次启动只检查一次，有新版时双剑旁会亮起小圆点。检查和下载访问 GitHub 的公开发布页，无需登录。模拟在本机运行，检查更新不发送牌面。
- **旧版升级或卸载**　2.1.3 及更早版本需手动升级一次。退出游戏、完整解压新版后双击 `Install.cmd`。卸载时双击解压目录中的 `Uninstall.cmd`。两者都会备份已识别的旧版助手。
- **更改快捷键**　首次启动后退出游戏，在 `BepInEx/config/local.bazaar.coach.cfg` 的 `[Controls]` 下修改 `ToggleKey = F9`，可选 F1 到 F12。
- **调整战报**　拖动标题栏移动窗口。点「− / +」缩放，点百分比恢复原大小。点「详情」展开说明。
- **校验下载**　在下载目录打开 PowerShell，运行 `Get-FileHash .\BazaarCoach-*-win-x64.zip`，将结果与[发布页](https://github.com/Hzg1111/BazaarCoach/releases/latest)的 `SHA256SUMS.txt` 中对应文件的值比较。

## 怎么读模拟结果

野怪的开战生命包含光环加成。初测 16 场全胜表示这 16 次模拟都赢了。胜负接近时可以点「复测 64 场」。同一页面换牌后，「调整前战报」仍显示之前的结果，点「重新模拟」才使用新阵容。

站位优化按天数估算靶子的生命，比较每套阵容在 30 秒内的击杀次数。击杀次数相同时再看用时，两套都打不倒靶子时比较伤害。用时只统计击杀场次，伤害包含溢出。这组数字衡量输出，不能用来预测真人胜率。

同一天所有阵容对着同一套模拟装备测试，第一天 4 件、第二天 5 件、之后 6 件。装备按冷却使用，可以被减速、冻结或摧毁，但不会攻击、防御或主动加速。依赖复制敌人物品、敌方加速的牌，实战收益可能不同。打野模拟直接使用对应野怪的装备和技能。

选中「仓库换阵」后，「下」和「上」分别表示移出和换入的物品。编号从左端第 0 格开始，多格物品只标最左一格。

## 安装位置

下列路径相对于 Steam 的游戏目录。

```text
BepInEx/
├─ plugins/BazaarCoach.dll                 局内界面与读取
├─ BazaarCoach/
│  ├─ VERSION                              配套版本
│  ├─ engine/battle/CoachBattle.dll          战斗引擎
│  ├─ engine/*.py                          模拟与自检
│  ├─ runtime/python/                      独立 Python
│  ├─ runtime/pwsh/                        独立 PowerShell
│  └─ .installed-sha256                    安装清单
├─ config/local.bazaar.coach.cfg            快捷键
└─ BazaarCoach-backups/                    按时间保存升级和卸载备份
```

游戏目录可从 Steam 的「管理 → 浏览本地文件」找到。如果有多个游戏库，在安装器提示时粘贴这个目录。也可以在已解压的发布包中手动指定目录，先在 PowerShell 中执行下列命令，再按需把 `Check` 改成 `Install` 或 `Uninstall`。

```powershell
$game = Read-Host '粘贴包含 TheBazaar.exe 的目录'
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1 -Action Check -Game $game -NonInteractive
```

## 常见问题

| 现象 | 处理方式 |
| --- | --- |
| 找不到 BPP、加载器或发现重复插件 | 先用 BPP 安装器修复并确认图鉴可用。退出后将重复的助手副本或旧的 CoachPve、CoachSnapshot 移出 plugins，保留备份 |
| 主菜单没有模拟入口 | 进入对局，等选项与物品显示完整。BPP 工具栏位置变化可能导致双剑隐藏，此时用快捷键 |
| 按 F9 没有反应 | 先点回游戏，检查 F 键模式与快捷键冲突。运行 Check.cmd，在 BepInEx/LogOutput.log 查找 BazaarCoach 和 BazaarPlusPlus 加载信息 |
| 缺少 DLL、配套版本不符、装包校验失败 | 重新下载并完整解压，确认安装目录未被其他工具改动。如有未知文件，先保留整个目录，确认来源再处理 |
| 游戏更新后无法模拟 | 运行 Check.cmd，检查 Steam 游戏文件和 BPP 版本。若数据格式不兼容，请记录版本并等候更新 |
| 站位改变后战报没更新 | 旧结果会保留。等物品落位再点「重新模拟」 |
| 野怪显示破折号或缺少推荐 | 当前预设、词条或效果未核实。即使有结果，少量样本或客户端与模拟器差异也会造成误差 |

## 备份、卸载与隐私

升级时只接管清单可验证的安装，或已知的单 DLL 版 2.0.0。卸载会把已验证的助手文件移至 `BepInEx/BazaarCoach-backups`，方便恢复。若安装中途失败，请看脚本的回滚结果。需要恢复时先退出游戏，在确认目标为空且版本配套后，将同一备份中的助手 DLL 放回 plugins，整套 BazaarCoach 文件夹放回 BepInEx。2.0.0 依赖旧版开发环境，只有原电脑能直接回退。

可在确认无需恢复后自行清理旧备份。设置与最新快照保留在原位置。不再使用时，可在退出游戏后另行清理 `BepInEx/config/local.bazaar.coach.cfg` 和 `%LOCALAPPDATA%\BazaarCoach\live\snapshot.json`。快照可能含英雄、生命、金币、物品与事件。问题反馈请仅提交脱敏的错误片段。

[返回首页](../README.md)
