"""
Parallel benchmark runner for Pacman Capture the Flag.

Runs headless games with delay_step=0 across multiple CPU worker processes
so 100+ games finish in seconds instead of ~30-60 minutes.

Usage examples:
    python benchmark.py -r myTeam -b baselineTeam -n 100
    python benchmark.py -r myTeam -b baselineTeam -n 100 -w 6 --low-priority
    python benchmark.py -r myTeam -b heuristicTeam -n 40 -l RANDOM --swap
"""

from __future__ import annotations

import argparse
import contextlib
import ctypes
import io
import multiprocessing
import os
import random
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass

# Ensure local imports resolve regardless of current working directory
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)


@dataclass(frozen=True)
class MatchTask:
    """Configuration for a single benchmark game."""

    game_id: int
    red_team: str
    blue_team: str
    swapped: bool
    layout_spec: str
    seed: int
    max_moves: int
    catch_exceptions: bool


@dataclass(frozen=True)
class MatchResult:
    """Outcome of a single benchmark game."""

    game_id: int
    swapped: bool
    layout_name: str
    raw_score: int
    team_a_score: int
    moves: int
    crashed: bool
    timed_out: bool
    elapsed_sec: float


def _set_low_priority_windows() -> None:
    """Lower process priority on Windows so foreground apps (games/voice) keep priority."""
    if os.name != "nt":
        return
    try:
        BELOW_NORMAL_PRIORITY_CLASS = 0x00004000
        handle = ctypes.windll.kernel32.GetCurrentProcess()
        ctypes.windll.kernel32.SetPriorityClass(handle, BELOW_NORMAL_PRIORITY_CLASS)
    except Exception:
        pass


def _init_worker(low_priority: bool) -> None:
    """Worker initializer executed once per pool process."""
    if low_priority:
        _set_low_priority_windows()
    os.chdir(SCRIPT_DIR)
    if SCRIPT_DIR not in sys.path:
        sys.path.insert(0, SCRIPT_DIR)


def _resolve_layout(layout_spec: str, seed: int):
    """Load a named layout or generate a deterministic random capture layout."""
    import capture
    import layout

    if layout_spec == "RANDOM":
        return layout.Layout(capture.randomLayout(seed).split("\n")), f"RANDOM({seed})"
    if layout_spec.startswith("RANDOM"):
        fixed_seed = int(layout_spec[6:])
        return layout.Layout(capture.randomLayout(fixed_seed).split("\n")), layout_spec

    loaded = layout.getLayout(layout_spec)
    if loaded is None:
        raise ValueError(f"Layout '{layout_spec}' not found in layouts/")
    return loaded, layout_spec


def _run_single_match(task: MatchTask) -> MatchResult:
    """Run one headless game with delay_step=0 and return structured results."""
    import capture
    import textDisplay

    t0 = time.perf_counter()
    random.seed(task.seed)

    # Silence stdout/stderr noise from agent loading and CaptureRules prints
    sink = io.StringIO()
    with contextlib.redirect_stdout(sink):
        red_agents = capture.loadAgents(True, task.red_team, True, {})
        blue_agents = capture.loadAgents(False, task.blue_team, True, {})
        if None in red_agents or None in blue_agents:
            raise RuntimeError(
                f"Failed to load teams: red={task.red_team}, blue={task.blue_team}"
            )
        agents = sum([list(el) for el in zip(red_agents, blue_agents)], [])
        game_layout, layout_name = _resolve_layout(task.layout_spec, task.seed)

        games = capture.runGames(
            layouts=[game_layout],
            agents=agents,
            display=textDisplay.NullGraphics(),
            length=task.max_moves,
            numGames=1,
            record=False,
            numTraining=0,
            redTeamName=task.red_team,
            blueTeamName=task.blue_team,
            muteAgents=True,
            catchExceptions=task.catch_exceptions,
            delay_step=0,
        )

    g = games[0]
    raw_score = int(g.state.data.score)
    team_a_score = -raw_score if task.swapped else raw_score
    elapsed = time.perf_counter() - t0

    return MatchResult(
        game_id=task.game_id,
        swapped=task.swapped,
        layout_name=layout_name,
        raw_score=raw_score,
        team_a_score=team_a_score,
        moves=len(g.moveHistory),
        crashed=bool(getattr(g, "agentCrashed", False)),
        timed_out=bool(getattr(g, "agentTimeout", False)),
        elapsed_sec=elapsed,
    )


def _available_capture_layouts() -> list[str]:
    """Return all .lay capture layouts in the layouts directory."""
    layouts_dir = os.path.join(SCRIPT_DIR, "layouts")
    if not os.path.isdir(layouts_dir):
        return ["defaultCapture"]
    names = [
        f[:-4]
        for f in sorted(os.listdir(layouts_dir))
        if f.endswith(".lay") and "capture" in f.lower()
    ]
    return names or ["defaultCapture"]


def _build_tasks(args: argparse.Namespace) -> list[MatchTask]:
    """Create the list of match tasks with optional side-swapping and layout rotation."""
    if args.layout.upper() == "ALL":
        layout_pool = _available_capture_layouts()
    else:
        layout_pool = [s.strip() for s in args.layout.split(",") if s.strip()]

    tasks: list[MatchTask] = []
    for i in range(args.num_games):
        pair_idx = i // 2 if args.swap else i
        swapped = bool(args.swap and (i % 2 == 1))
        red_team = args.blue if swapped else args.red
        blue_team = args.red if swapped else args.blue
        layout_spec = layout_pool[pair_idx % len(layout_pool)]
        seed = args.seed + pair_idx

        tasks.append(
            MatchTask(
                game_id=i,
                red_team=red_team,
                blue_team=blue_team,
                swapped=swapped,
                layout_spec=layout_spec,
                seed=seed,
                max_moves=args.time,
                catch_exceptions=args.catch_exceptions,
            )
        )
    return tasks


def parse_args() -> argparse.Namespace:
    cpu_count = os.cpu_count() or 4
    parser = argparse.ArgumentParser(
        description="Parallel headless benchmark for Pacman Capture the Flag"
    )
    parser.add_argument("-r", "--red", default="myTeam", help="Primary team (default: myTeam)")
    parser.add_argument("-b", "--blue", default="baselineTeam", help="Opponent team (default: baselineTeam)")
    parser.add_argument("-n", "--num-games", type=int, default=20, help="Total number of games (default: 20)")
    parser.add_argument(
        "-l",
        "--layout",
        default="defaultCapture",
        help="Layout name, RANDOM, RANDOM<seed>, comma-separated list, or ALL (default: defaultCapture)",
    )
    parser.add_argument(
        "-w",
        "--workers",
        type=int,
        default=cpu_count,
        help=f"Parallel worker processes (default: {cpu_count}; use 4-6 while gaming)",
    )
    parser.add_argument(
        "--low-priority",
        action="store_true",
        help="Run workers at BELOW_NORMAL priority on Windows so foreground apps stay smooth",
    )
    parser.add_argument(
        "--swap",
        action="store_true",
        help="Alternate Red/Blue sides per seed pair for fair evaluation",
    )
    parser.add_argument("--seed", type=int, default=42, help="Base RNG seed (default: 42)")
    parser.add_argument("-i", "--time", type=int, default=1200, help="Max moves per game (default: 1200)")
    parser.add_argument(
        "-c",
        "--catch-exceptions",
        action="store_true",
        help="Enforce agent timeouts and exception catching",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    workers = max(1, min(args.workers, args.num_games))
    tasks = _build_tasks(args)

    print(
        f"Benchmark: {args.red} vs {args.blue} | games={args.num_games} | "
        f"workers={workers} | layout={args.layout} | swap={args.swap} | "
        f"low_priority={args.low_priority}"
    )

    t_start = time.perf_counter()
    results: list[MatchResult] = []
    ctx = multiprocessing.get_context("spawn")

    with ProcessPoolExecutor(
        max_workers=workers,
        mp_context=ctx,
        initializer=_init_worker,
        initargs=(args.low_priority,),
    ) as pool:
        futures = [pool.submit(_run_single_match, t) for t in tasks]
        total = len(futures)
        for idx, fut in enumerate(as_completed(futures), start=1):
            res = fut.result()
            results.append(res)
            wins = sum(1 for r in results if r.team_a_score > 0)
            losses = sum(1 for r in results if r.team_a_score < 0)
            ties = sum(1 for r in results if r.team_a_score == 0)
            print(
                f"\rProgress: {idx}/{total} | W-L-T ({args.red}): {wins}-{losses}-{ties}",
                end="",
                flush=True,
            )

    total_wall = time.perf_counter() - t_start
    print()

    scores = [r.team_a_score for r in results]
    wins = sum(1 for s in scores if s > 0)
    losses = sum(1 for s in scores if s < 0)
    ties = sum(1 for s in scores if s == 0)
    crashes = sum(1 for r in results if r.crashed)
    timeouts = sum(1 for r in results if r.timed_out)
    avg_score = sum(scores) / len(scores)
    avg_moves = sum(r.moves for r in results) / len(results)
    avg_game_cpu = sum(r.elapsed_sec for r in results) / len(results)

    print("-" * 64)
    print(f"Team        : {args.red} vs {args.blue}")
    print(f"Record      : {wins}W - {losses}L - {ties}T ({100.0 * wins / len(results):.1f}% winrate)")
    print(f"Score       : avg {avg_score:+.2f} | min {min(scores):+d} | max {max(scores):+d}")
    print(f"Avg moves   : {avg_moves:.1f} | Avg 1-game CPU time: {avg_game_cpu:.2f}s")
    print(f"Errors      : crashes={crashes}, timeouts={timeouts}")
    print(f"Wall time   : {total_wall:.2f}s ({len(results) / total_wall:.2f} games/sec)")
    print("-" * 64)


if __name__ == "__main__":
    main()
