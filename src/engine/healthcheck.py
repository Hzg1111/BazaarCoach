"""Offline installation probe. Never opens the live snapshot or writes a report."""
import argparse
from pathlib import Path
import sys


def _check(game=None):
    # Exercise imports first, so a missing module is reported at install time.
    import card_stats
    if game is not None:
        # A staged engine has a different number of parents. Only the game
        # data and Managed assemblies come from the existing installation.
        card_stats._DATA = game.resolve() / "TheBazaar_Data"
        card_stats._ARCHIVE = card_stats._DATA / "StreamingAssets/GameData.db.zip"
    import battle_engine
    import opponents
    import pve_bridge

    battle_engine.dependencies()
    with card_stats._LOCK:
        db = card_stats._database()
    if db is None:
        raise ValueError("无法读取本地 GameData.db.zip，请检查游戏文件及随包 Python")
    warnings = []
    enemies = opponents._stress(1, 3, warnings)
    # Mirror one ordinary item from a local monster. This tests template
    # decoding with the player's actual game build and needs no run data.
    match = next(((enemy, item) for enemy in enemies if not enemy["unknown"]
                  for item in enemy["cards"] if item["type"] == "Item"), None)
    if not match:
        raise ValueError("无法载入客户端第 1 天的野怪和物品资料")
    enemy, item = match
    card = dict(item, id="probe", name="probe", owner="player", section="Hand", socket="Socket_3")
    sample = dict(run=dict(day=1, hour=1), state=dict(selection=[]), cards=[card],
                  player=dict(hero="Common", attributes=dict(HealthMax=300, Level=1)))
    packet = battle_engine.request(sample, [{"probe": 3}], [enemy], warnings)
    try:
        with battle_engine.worker(packet, warnings, timeout=25, diagnostics=print) as run:
            trial, = run(dict(pairs=[[0, 0]], samples=1, seed=41))
        if trial["errors"] or trial["outcomes"] not in {"W", "L", "D"}:
            raise ValueError("战斗测试失败，请检查当前游戏版本与模拟器的兼容性")
        if trial["unsupported"]:
            print("提示：测试用野怪含尚未覆盖的效果，实战中将标记为未核实。")
    finally:
        battle_engine.close_idle_worker()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--game", type=Path)
    try:
        _check(parser.parse_args().game)
    except ImportError as exc:
        print(f"缺少引擎模块 {exc.name}，请重新安装完整发布包。")
        sys.exit(1)
    except Exception as exc:
        reason = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
        print(reason)
        sys.exit(1)
    print("引擎自检通过，已读取本机游戏数据并完成一场离线测试。")
