<div align="center">
  <img src="docs/images/compass.png" width="200" height="200" alt="BazaarCoach compass and three item cards">
  <h1>BazaarCoach</h1>
  <p><strong>PvE combat simulator and item positioning for The Bazaar</strong></p>
  <p>
    <a href="https://github.com/Hzg1111/BazaarCoach/releases/latest"><img src="https://img.shields.io/github/v/release/Hzg1111/BazaarCoach?style=flat-square&amp;label=Release&amp;labelColor=243240&amp;color=107C76" alt="Latest release"></a>
    <a href="https://store.steampowered.com/app/1617400/"><img src="https://img.shields.io/badge/Steam-Windows%20x64-296692?style=flat-square&amp;labelColor=243240" alt="Steam · Windows x64"></a>
    <a href="LICENSE"><img src="https://img.shields.io/badge/License-PolyForm%20NC-705791?style=flat-square&amp;labelColor=243240" alt="PolyForm Noncommercial 1.0.0"></a>
  </p>
  <p><a href="README.md">简体中文</a> · <strong>English</strong>　 /　 <a href="#setup">Setup</a> · <a href="#reading-the-reports">Reports</a> · <a href="https://github.com/Hzg1111/BazaarCoach/issues/new?template=bug.yml">Report an issue</a></p>
</div>

BazaarCoach is an unofficial plugin for **The Bazaar**. Press <kbd>F9</kbd> to see a report based on your current board and stash. Simulations run locally. You choose encounters, trade items and arrange the board yourself. The in-game interface is in Chinese.

## Reading the reports

| Report | What it compares |
| --- | --- |
| [PvE encounters](docs/usage.md#野怪对战示例) | Win rates and average time to win for the current and proposed layouts, plus damage and XP progress in losses. |
| [Item positioning](docs/usage.md#站位优化示例) | Cumulative damage and time to reach a target HP threshold with the original board, a rearrangement or a stash swap. |
| [Shop purchases](docs/usage.md#比较商店方案) | The cost and damage output of buying nothing, one item or a pair while keeping a gold reserve. |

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
