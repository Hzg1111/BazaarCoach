# BazaarCoach

《大巴扎》局内插件，帮你估算打野胜率、优化站位。推荐阵容时也会考虑仓库里的牌。

**[GitHub 下载](https://github.com/Hzg1111/BazaarCoach/releases/latest)** · **[国内下载（CNB）](https://cnb.cool/Hzg1111/BazaarCoach/-/releases)** · Windows 10 / 11 x64 · Steam 版

已安装 **2.1.4 或更高版本**，按 **F9 → 更新 → 检查更新** 即可升级。2.2.1 起会自动选择下载源。如果旧版连不上 GitHub，从国内下载最新版，按下方步骤安装一次。

<p align="center">
  <a href="docs/images/pve.png"><img src="docs/images/pve.png" width="54%" align="top" alt="野怪战报示例，飞车暴徒的模拟胜率从原位 37.5% 提升到换阵后的 97.7%，下方显示最终站位"></a>
  <a href="docs/images/formation.png"><img src="docs/images/formation.png" width="41.4%" align="top" alt="站位优化示例，对比原位、仅换位和仓库换阵的击杀时间与累计伤害曲线"></a>
</p>

<details>
<summary>查看商店配阵示例</summary>

<a href="docs/images/shop.png"><img src="docs/images/shop.png" width="100%" alt="商店配阵示例，留 6 金，花 4 金买独角鲸，换上仓库里的锁匣，五档平均比不买快 0.51 秒"></a>

</details>

## 首次安装

1. 先装好 [BazaarPlusPlus（BPP）](https://bazaarplusplus.com/tutorial)，然后退出游戏。
2. 在发布页下载版本号最新的 `BazaarCoach-版本号-win-x64.zip`，解压后双击 `Install.cmd`。
3. 进入对局，按 **F9** 或点 BPP 工具栏旁的**双剑**打开战报。

## 局内使用

- **选野怪**　初测 16 场全胜后，自动追加验证 256 场，优先看第 3 项。换阵没多赢就保留原位。发现败局可点「找全胜阵容」，验证全胜可点「再次验证」。
- **看收益**　每只野怪下方显示平均击杀时间。没打过的场次会标出最多打掉多少血、最多拿几格经验。
- **调站位**　点带「荐」的方案，按卡图从左到右摆牌。最左边是第 **0** 格，鼠标移到卡图上可看牌名、品质和目标格。
- **看微调**　极限 512 档会检查原阵容所有单次互换和插位。卡图上方的「单步微调」是已初筛数和总数，效果相同的站位合并计算。悬停看开场冷却和伤害的变化。
- **逛商店**　有足够金币和仓库空位时，按 F9 对比不买、单买和双买。点商品筛选，调「留金」限制花费。图中「店」是新买的牌，「仓」是从仓库换上的牌。拖动面板边框切换布局，双击复位。
- **看伤害**　点「伤害图」对比原位和所选方案。按住曲线拖动查看同一时刻的伤害差，点「显示全部」查看三条曲线。点「− / +」调整血量。
- **切档位**　点战报左下角，选择最多试算 24、64、128、256 或 512 个站位。想多试几套仓库搭配就升档。
- **换牌后**　点「重新模拟」更新战报。只想试试站位，可以摆回原样继续看上次的结果。
- **更新提醒**　点战报顶部的「更新」，可开启「启动时检查更新」。有新版时双剑旁会亮起小圆点。点下载后，等面板显示「等待退出游戏」，再正常退出游戏，约 30 秒后重新启动。

[常见问题与卸载](docs/usage.md) · [反馈问题](https://github.com/Hzg1111/BazaarCoach/issues/new?template=bug.yml) · [更新记录](CHANGELOG.md)

选怪前模拟可能带来账号风险，详见[游戏用户协议第 3 节](https://store.steampowered.com/eula/1617400_eula_0)。
