<div align="center">
  <img src="docs/images/compass.png" width="108" height="108" alt="BazaarCoach compass and three item cards">
  <h1>BazaarCoach</h1>
  <p><strong>PvE combat simulator and item positioning for The Bazaar</strong></p>
  <p>
    <a href="https://github.com/Hzg1111/BazaarCoach/releases/latest"><img src="https://img.shields.io/github/v/release/Hzg1111/BazaarCoach?style=flat-square&amp;label=Release&amp;labelColor=243240&amp;color=107C76" alt="Latest release"></a>
    <a href="https://store.steampowered.com/app/1617400/"><img src="https://img.shields.io/badge/Steam-Windows%20x64-296692?style=flat-square&amp;labelColor=243240" alt="Steam · Windows x64"></a>
    <a href="LICENSE"><img src="https://img.shields.io/badge/License-PolyForm%20NC-705791?style=flat-square&amp;labelColor=243240" alt="PolyForm Noncommercial 1.0.0"></a>
  </p>
  <p><a href="README.md">简体中文</a> · <strong>English</strong>　 /　 <a href="#setup">Setup</a> · <a href="#reading-the-reports">Reports</a> · <a href="https://github.com/Hzg1111/BazaarCoach/issues/new?template=bug.yml">Report an issue</a></p>
</div>

BazaarCoach is an unofficial in-game plugin for **The Bazaar**. Press <kbd>F9</kbd> to compare your current board with other item placements, stash swaps and shop purchases. It simulates PvE encounters locally. You choose encounters, buy or sell items and move cards yourself.

> **For reference and study only.** [The Bazaar’s official mod policy](https://playthebazaar.com/mod-policy) prohibits calculating or simulating combat results. This includes the pre-fight win estimates shown here. Using these features may result in a temporary suspension or permanent account ban.

<p align="center">
  <a href="docs/images/pve.png"><img src="docs/images/pve.png" width="54%" align="top" alt="Day 3 PvE report with three encounters and an alternative board that won 250 of 256 simulated fights"></a>
  <a href="docs/images/formation.png"><img src="docs/images/formation.png" width="41.4%" align="top" alt="Day 4 positioning report comparing the current board, a rearrangement and a stash swap against a 1,000 HP target"></a>
</p>

<p align="center"><sub>PvE encounters on the left, board layouts and damage curves on the right. The in-game interface is in Chinese. Select either image to enlarge it.</sub></p>

## Reading the reports

**PvE encounters**<br>
In the left example, 原位 is the current board and 图中方案 is the layout shown below the results. Both face the same encounter with matching random seeds. The proposed layout won 250 of 256 trials in the third row, shown as 97.7%.

**Item positioning**<br>
In the right example, swapping in items from the stash reaches 1,000 damage in 8.21 seconds, 1.35 seconds faster than the original board. Drag across the graph to compare cumulative damage at the same instant. The target has no defenses, so its kill rate does not predict PvP wins.

**Shop comparisons**<br>
Set aside gold with 留金, then compare buying nothing, one item or a pair. Each option can draw from your stash. [View the shop example](docs/usage.md#比较商店方案)

<details>
<summary>Trials, search depth and repeat checks</summary>

- Each finalist gets 16 initial trials. Undefeated PvE options get 256 independent follow-up trials, starting with the third option when it qualifies. The report drops a recommended change if it wins no more fights than the current board.
- The bottom-left control limits the search to 24, 64, 128, 256 or 512 layouts. The highest setting checks all single swaps and insertions on the board. 单步微调 shows how many of these moves entered screening.
- Select a row marked 荐 to see the proposed layout. Slots start at 0 on the left. Hover over an item for its tier, position and opening stats.
- 调整前战报 marks an earlier board. Once the items settle, select 重新模拟 to refresh. Use 伤害图 to open the graph, − / + to change target HP and 显示全部 to compare all three curves.

</details>

## Setup

**Steam on Windows 10 or 11, x64.** Requires [BazaarPlusPlus (BPP)](https://bazaarplusplus.com/tutorial?lang=en) and BepInEx 5. The full package includes the simulation runtimes.

1. Confirm that BPP loads, then exit the game completely.
2. Choose the `BazaarCoach-<version>-win-x64.zip` asset from [GitHub Releases](https://github.com/Hzg1111/BazaarCoach/releases/latest) or the [CNB mirror](https://cnb.cool/Hzg1111/BazaarCoach/-/releases). Extract the entire archive, then run `Install.cmd`.
3. In a run, press <kbd>F9</kbd> once the items and choices appear. Use 更新 in the report to check for updates.

For diagnostics, run `Check.cmd`. To remove the plugin, exit the game and run `Uninstall.cmd`. When reporting issues, include your game, BPP, BazaarCoach and Windows versions. Share only redacted error excerpts. Keep full logs, snapshots and databases private.

[Detailed guide (中文)](docs/usage.md) · [Development (中文)](docs/development.md) · [Third-party notices](THIRD-PARTY.md) · [Noncommercial license](LICENSE)
