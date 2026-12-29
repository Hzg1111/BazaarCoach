<div align="center">
  <img src="docs/images/compass.png" width="108" height="108" alt="BazaarCoach 指南针与三张物品牌">
  <h1>BazaarCoach</h1>
  <p><strong>《大巴扎》战斗模拟器与站位优化插件</strong></p>
  <p>
    <a href="https://github.com/Hzg1111/BazaarCoach/releases/latest"><img src="https://img.shields.io/github/v/release/Hzg1111/BazaarCoach?style=flat-square&amp;label=Release&amp;labelColor=243240&amp;color=107C76" alt="最新版本"></a>
    <a href="https://store.steampowered.com/app/1617400/"><img src="https://img.shields.io/badge/Steam-Windows%20x64-296692?style=flat-square&amp;labelColor=243240" alt="Steam · Windows x64"></a>
    <a href="LICENSE"><img src="https://img.shields.io/badge/License-PolyForm%20NC-705791?style=flat-square&amp;labelColor=243240" alt="PolyForm Noncommercial 1.0.0"></a>
  </p>
  <p><strong>简体中文</strong> · <a href="README.en.md">English</a>　 /　 <a href="#安装与更新">安装与更新</a> · <a href="docs/usage.md">使用说明</a> · <a href="https://github.com/Hzg1111/BazaarCoach/issues/new?template=bug.yml">问题反馈</a></p>
</div>

BazaarCoach 是《大巴扎》（The Bazaar）的非官方局内插件。按 <kbd>F9</kbd>，用当前装备、技能和仓库物品估算野怪胜率，比较不同站位和购买方案。模拟在本机完成，买卖、换位和选怪都由玩家手动操作。

> **仅供参考学习使用。** [游戏官方插件政策](https://playthebazaar.com/mod-policy)明确禁止计算或模拟战斗结果。选怪前的胜率模拟属于此类功能，使用这项功能可能导致账号被暂时或永久封禁。

<p align="center">
  <a href="docs/images/pve.png"><img src="docs/images/pve.png" width="54%" align="top" alt="第 3 天野怪战报，展示三个遭遇和飞车暴徒的换阵方案，图中方案验证 250 胜 6 负"></a>
  <a href="docs/images/formation.png"><img src="docs/images/formation.png" width="41.4%" align="top" alt="第 4 天站位优化，对照原位、仅换位、仓库换阵三条累计伤害曲线，目标血量 1,000"></a>
</p>

<p align="center"><sub>左图为野怪对战，右图为站位与伤害曲线。点击图片查看大图。</sub></p>

## 怎么读战报

**选野怪**　左图中，飞车暴徒这一行的「原位」是当前摆法，「图中方案」对应下方的卡牌排列。两套摆法使用同一批随机数对战。图中方案赢了 250 场、输了 6 场，显示为 97.7%。

**调站位**　右图中，仓库换阵打到 1,000 血用时 8.21 秒，比原位快 1.35 秒。拖动伤害曲线可以比较同一时刻的输出。这里测的是无防御靶，达标比例不能当作 PvP 胜率。

**逛商店**　设好留金，比较不买、单买和双买，查看新商品和仓库物品怎样搭配。[商店配阵图解](docs/usage.md#比较商店方案)

<details>
<summary>模拟次数、站位档位和重新验证</summary>

- 首轮每套入围方案测试 16 场。初测全胜的野怪会自动追加 256 场独立验证，优先验证第 3 项。换阵没有多赢时，战报会撤回换阵建议。
- 左下角可选最多 24、64、128、256 或 512 个候选站位。极限档会检查场上的单次互换和插位。「单步微调」显示进入初筛的数量和总数。
- 点击带「荐」的方案查看最终摆法，最左边为第 0 格。悬停查看物品、品质和开场属性变化。
- 换牌后若显示「调整前战报」，等物品落位再点「重新模拟」。点「伤害图」后可用「− / +」调整血线，或点「显示全部」查看三条曲线。

</details>

## 安装与更新

适用于 **Windows 10 / 11 x64 · Steam 版**，依赖 [BazaarPlusPlus（BPP / 巴扎加加）](https://bazaarplusplus.com/tutorial) 和 BepInEx 5。完整包自带模拟运行环境。

1. 确认 BPP 能正常加载，完全退出游戏。
2. 从 [GitHub Releases](https://github.com/Hzg1111/BazaarCoach/releases/latest) 或 [国内镜像 CNB](https://cnb.cool/Hzg1111/BazaarCoach/-/releases) 选择 `BazaarCoach-版本号-win-x64.zip`。完整解压后双击 `Install.cmd`。
3. 进入对局，等选项和物品显示完整后按 <kbd>F9</kbd>。已安装版本可在战报的「更新」页检查新版。

[安装排障与卸载](docs/usage.md#常见问题) · [开发与测试](docs/development.md) · [第三方组件](THIRD-PARTY.md) · [非商业许可](LICENSE)

反馈问题时请写明游戏、BPP、助手和 Windows 版本。只附脱敏的报错片段，请勿上传完整日志、快照或数据库。
