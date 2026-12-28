# BazaarCoach

《大巴扎》局内插件，帮你估算打野胜率、优化站位。推荐阵容时也会考虑仓库里的牌。

**[GitHub 下载](https://github.com/Hzg1111/BazaarCoach/releases/latest)** · **[国内下载（CNB）](https://cnb.cool/Hzg1111/BazaarCoach/-/releases)** · Windows 10 / 11 x64 · Steam 版

已安装 **2.1.4 或更高版本**，按 **F9 → 更新 → 检查更新** 即可升级。2.2.1 起会自动选择下载源。如果旧版连不上 GitHub，从国内下载最新版，按下方步骤安装一次。

<p>
  <img src="https://raw.githubusercontent.com/Hzg1111/BazaarCoach/main/docs/images/pve.png" width="48%" align="top" alt="野怪对战，比较三只野怪的模拟胜率">
  <img src="https://raw.githubusercontent.com/Hzg1111/BazaarCoach/main/docs/images/formation.png" width="48%" align="top" alt="站位优化，比较原位、仅换位和仓库换阵">
</p>

## 首次安装

1. 先装好 [BazaarPlusPlus（BPP）](https://bazaarplusplus.com/tutorial)，然后退出游戏。
2. 在发布页下载版本号最新的 `BazaarCoach-版本号-win-x64.zip`，解压后双击 `Install.cmd`。
3. 进入对局，按 **F9** 或点 BPP 工具栏旁的**双剑**打开战报。

## 局内使用

- **选野怪**　先看「原位」，再看「图中方案」。点选野怪后，没全胜时点「找全胜阵容」，全胜时点「验证此阵」固定站位再跑 256 场。100% 表示已测场次全胜。
- **调站位**　点带「荐」的方案，按卡图从左到右摆牌。最左边是第 **0** 格，鼠标移到卡图上可看牌名、品质和目标格。
- **看伤害**　点「伤害图」对比原位和所选方案。按住曲线拖动查看同一时刻的伤害差，点「显示全部」查看三条曲线。点「− / +」调整血量。
- **切档位**　点战报左下角，选择最多试算 24、64、128、256 或 512 个站位。想多试几套仓库搭配就升档。
- **换牌后**　点「重新模拟」更新战报。只想试试站位，可以摆回原样继续看上次的结果。
- **更新提醒**　点战报顶部的「更新」，可开启「启动时检查更新」。有新版时双剑旁会亮起小圆点。点下载后，等面板显示「等待退出游戏」，再正常退出游戏，约 30 秒后重新启动。

[常见问题与卸载](docs/usage.md) · [反馈问题](https://github.com/Hzg1111/BazaarCoach/issues/new?template=bug.yml) · [更新记录](CHANGELOG.md)

选怪前模拟可能带来账号风险，详见[游戏用户协议第 3 节](https://store.steampowered.com/eula/1617400_eula_0)。
