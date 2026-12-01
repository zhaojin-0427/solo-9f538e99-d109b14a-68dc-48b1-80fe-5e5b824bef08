"""可复跑的加速对照：原版 solver 与新版 solver 的 CPU 耗时、结果一致性。

用法（仓库根目录）::

    python3 bench/compare.py             # 默认每组重复 3 次、32 个请求
    python3 bench/compare.py --reps 5
    python3 bench/compare.py --no-cold   # 跳过新进程冷启动计时

做法
----
1. 用 `git show <rev>:app/solver.py` 取出原版实现作为对照（默认 HEAD；
   可用 `--baseline 文件路径` 或环境变量 BASELINE_REV 指定）。
2. 生成 32 个互不相同的 16 梭请求，轮换：
   - 现有挂绳：空、满、单绳、对角、单板多绳、两板各挂两框等；
   - 梭口：单框循环、双框循环、三框循环、混合、以及超过踩法能力的冲突梭口；
   - 指定踩法：无、单板、两板合踩、同板冲突；
   - 必含「只有两板合踩才最优」的梭，以及「指定冲突导致整单无解」。
3. 同进程、同机、同输入，对每个请求各跑一遍原版与新版（取重复中的最小
   `time.process_time()`），并比较完整回包字段。
4. 另起全新解释器，从「导入求解器」开始计 CPU（含模块导入与常驻数据
   构建），比较两边同口径总耗时。
5. 打印逐请求耗时、总比值、最慢单请求和新版常驻数据字节数。

退出码：任一回包不一致，或总耗时比 > 0.5，返回 1。
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from app import solver as new_solver  # noqa: E402

EMPTY = [[0, 0, 0, 0] for _ in range(4)]
FULL = [[1, 1, 1, 1] for _ in range(4)]


def _load_module(path: str, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_baseline(path: str | None):
    if path:
        return _load_module(path, "baseline_solver")
    rev = os.environ.get("BASELINE_REV", "HEAD")
    src = subprocess.run(
        ["git", "-C", REPO_ROOT, "show", f"{rev}:app/solver.py"],
        check=True, capture_output=True, text=True,
    ).stdout
    with tempfile.TemporaryDirectory() as tmp:
        file_path = os.path.join(tmp, "baseline_solver.py")
        with open(file_path, "w", encoding="utf-8") as fh:
            fh.write(src)
        return _load_module(file_path, "baseline_solver")


def tieups() -> list[list[list[int]]]:
    out = [EMPTY, FULL]
    for t in range(4):  # 单绳在板 t
        m = [[0] * 4 for _ in range(4)]
        m[t][t] = 1
        out.append(m)
    for shift in range(1, 4):  # 对角轮换
        m = [[0] * 4 for _ in range(4)]
        for s in range(4):
            m[s][(s + shift) % 4] = 1
        out.append(m)
    for pos in (0, 3, 6, 9, 12):  # 单绳其他位置
        m = [[0] * 4 for _ in range(4)]
        m[pos // 4][pos % 4] = 1
        out.append(m)
    m = [[0] * 4 for _ in range(4)]  # 两板各挂两框 → 双板合踩最省
    m[0][0] = m[1][0] = m[2][1] = m[3][1] = 1
    out.append(m)
    m = [[0] * 4 for _ in range(4)]  # 单板三框
    m[0][0] = m[1][0] = m[2][0] = 1
    out.append(m)
    m = [[0] * 4 for _ in range(4)]  # 每板挂本框 + 框 4
    for t in range(4):
        m[t][t] = 1
        m[3][t] = 1
    out.append(m)
    m = [[0] * 4 for _ in range(4)]  # 需要拆一根、加一根
    m[0][0] = m[1][1] = 1
    out.append(m)
    m = [[0] * 4 for _ in range(4)]  # 三根散绳
    m[0][1] = m[1][2] = m[2][3] = 1
    out.append(m)
    return out


PICK_SETS = [
    [[1], [2], [3], [4]] * 4,
    [[1, 2], [1, 3], [1, 4], [2, 3], [2, 4], [3, 4]] * 2
    + [[1, 2], [2, 3], [3, 4], [1, 4]],
    [[1, 2, 3], [1, 2, 4], [1, 3, 4], [2, 3, 4]] * 4,
    [[1, 2], [3, 4], [1, 3], [2, 4], [1, 4], [2, 3], [1, 2], [3, 4],
     [1, 3], [2, 4], [1, 4], [2, 3], [1, 2, 3], [2, 3, 4], [1, 2, 4], [1, 3, 4]],
    [[1], [2, 3], [4], [1, 2], [3, 4], [1, 4], [2], [3], [1, 3], [2, 4],
     [1, 2, 3], [2, 3, 4], [1, 2, 4], [1, 3, 4], [1, 2], [3, 4]],
    [[1, 2], [1, 3], [1, 4], [2, 3], [2, 4], [3, 4], [1], [2], [3], [4],
     [1, 2, 3], [1, 2, 4], [1, 3, 4], [2, 3, 4], [1, 2], [2, 3]],
    [[1], [2], [3], [4], [1, 2], [3, 4], [1, 3], [2, 4], [1, 4], [2, 3],
     [1, 2, 3], [1, 2, 4], [1, 3, 4], [2, 3, 4], [4], [3]],
    [[1, 2, 3], [1, 2, 4], [1, 3, 4], [2, 3, 4], [1, 2], [1, 3], [1, 4],
     [2, 3], [2, 4], [3, 4], [1], [2], [3], [4], [1, 2, 3], [1, 2, 4]],
    # 只有两板合踩才可行：互异的双框梭口各出现多次，且不带三框梭口
    [[1, 2], [2, 3], [3, 4], [1, 4], [1, 3], [2, 4]] * 2
    + [[1, 2], [2, 3], [3, 4], [1, 4]],
    # 单框与双框混排，且每种都较省，便于出现代价 1..4 的可行解
    [[1], [1, 2], [2], [2, 3], [3], [3, 4], [4], [1, 4],
     [1, 2], [2, 3], [3, 4], [1, 4], [1], [2, 3], [3], [1, 4]],
]

# 15 种非空真子集 + 重复一种：超过 10 种踩法覆盖能力，整单无解
ALL_MASKS_INFEASIBLE = [
    [s + 1 for s in range(4) if mask & (1 << s)] for mask in range(1, 16)
] + [[1]]


def spec_sets() -> list[list[dict]]:
    return [
        [],
        [{"pick": 1, "treadles": [1]}],
        [{"pick": 1, "treadles": [1]}, {"pick": 2, "treadles": [2]}],
        [{"pick": 3, "treadles": [3]}],
        [{"pick": 3, "treadles": [1, 2]}, {"pick": 4, "treadles": [3]}],
        [{"pick": 5, "treadles": [1, 3]}, {"pick": 6, "treadles": [2, 4]},
         {"pick": 7, "treadles": [1, 4]}],
        [{"pick": i + 1, "treadles": [1]} for i in range(0, 16, 4)],
        [{"pick": i + 1, "treadles": [1, 2]} for i in range(0, 16, 5)],
        # 同一块板在两梭里要抬不同框：物理上不可能 → 无解
        [{"pick": 1, "treadles": [1]}, {"pick": 2, "treadles": [1]}],
        # 同一块板被两梭都指定，且要求不同的两板并集
        [{"pick": 1, "treadles": [1, 2]}, {"pick": 2, "treadles": [1]},
         {"pick": 3, "treadles": [2]}],
    ]


def _vary(tieup, picks, specs, salt: int):
    """在固定梭口/指定组合下轮换具体数值：把综框编号或踏板编号做确定性
    置换，使同一类请求出现代价 0..13 不等的不同实例。"""
    import random

    rng = random.Random(salt)
    if salt % 3 == 0:
        perm = list(range(1, 5))
        rng.shuffle(perm)
        picks = [[perm[s - 1] for s in pick] for pick in picks]
        specs = [{"pick": item["pick"],
                  "treadles": [perm[t - 1] for t in item["treadles"]]}
                 for item in specs]
    elif salt % 3 == 1:
        rows = list(range(4))
        rng.shuffle(rows)
        tieup = [tieup[rows[s]] for s in range(4)]
    return tieup, picks, specs


def build_cases(n: int = 32) -> list[dict]:
    fixed = [
        # 分开挂在两板上的两框：反复要求 {1,2}，只有两板合踩代价为 0
        {"tieup": [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]],
         "picks": [[1, 2]] * 16, "specs": []},
        # 两板合踩且指定，挂法保持不变即可
        {"tieup": [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]],
         "picks": [[1, 2]] * 16,
         "specs": [{"pick": i + 1, "treadles": [1, 2]} for i in range(16)]},
        # 指定冲突：同一块板要抬不同框 → 无解
        {"tieup": EMPTY, "picks": [[1], [1, 2]] * 8,
         "specs": [{"pick": 1, "treadles": [1]},
                   {"pick": 2, "treadles": [1]}]},
        # 现有挂法已满足全部梭口（代价 0 的基线）
        {"tieup": [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]],
         "picks": [[1], [2], [3], [4]] * 4, "specs": []},
        # 15 种互异梭口 → 超出踩法能力，无解
        {"tieup": EMPTY, "picks": ALL_MASKS_INFEASIBLE, "specs": []},
        # 三框梭口的指定迫使某梭用两块板：可行
        {"tieup": FULL, "picks": [[1, 2, 3]] * 16,
         "specs": [{"pick": 1, "treadles": [1, 2]}]},
        # 只踩两板的三框梭口：必须改挂法（代价 > 0）
        {"tieup": [[0, 0, 0, 1], [0, 0, 0, 0], [0, 0, 0, 0], [1, 0, 0, 0]],
         "picks": [[1, 2, 3]] * 16, "specs": []},
        # 分散挂绳、单双框混排：最优解需要拆 1 加 1
        {"tieup": [[1, 0, 0, 0], [0, 0, 1, 0], [0, 1, 0, 0], [0, 0, 0, 0]],
         "picks": [[1, 2], [2, 3], [3, 4], [1, 4]] * 4, "specs": []},
    ]
    cases = list(fixed)
    seen = {json.dumps(c, sort_keys=True) for c in cases}
    tie = tieups()
    picks_sets = PICK_SETS
    specs_sets = spec_sets()
    idx = 0
    while len(cases) < n:
        picks = picks_sets[idx % len(picks_sets)]
        specs = specs_sets[idx % len(specs_sets)]
        tieup = tie[(idx * 7 + idx // len(picks_sets)) % len(tie)]
        tieup, picks, specs = _vary(tieup, picks, specs, idx)
        case = {"tieup": tieup, "picks": picks, "specs": specs}
        key = json.dumps(case, sort_keys=True)
        if key not in seen:
            seen.add(key)
            cases.append(case)
        idx += 1
        if idx > 100000:
            raise RuntimeError("无法构造出足够多不同请求")
    return cases


def _run_one(solver, case: dict, reps: int) -> tuple[float, dict]:
    best = float("inf")
    result: dict = {}
    for _ in range(reps):
        start = time.process_time()
        result = solver.solve(case["tieup"], case["picks"], case["specs"])
        best = min(best, time.process_time() - start)
    return best, result


def _comparable(result: dict) -> dict:
    if not result["feasible"]:
        return {"feasible": False, "reason": result["reason"]}
    return {key: result[key] for key in
            ("feasible", "cost", "added", "removed", "tieup_code",
             "treadling", "tieup")}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--reps", type=int, default=3)
    parser.add_argument("--baseline", default=None, help="原版 solver.py 路径")
    parser.add_argument("--no-cold", action="store_true", help="跳过新进程冷启动计时")
    args = parser.parse_args()

    baseline = load_baseline(args.baseline)
    cases = build_cases(32)
    assert len(cases) == 32
    assert len({json.dumps(c, sort_keys=True) for c in cases}) == 32
    print(f"对照请求: {len(cases)} 个互不相同的 16 梭请求，每组重复 {args.reps} 次")

    total_base = total_new = 0.0
    max_base = max_new = 0.0
    mismatches = 0
    for i, case in enumerate(cases):
        tb, rb = _run_one(baseline, case, args.reps)
        tn, rn = _run_one(new_solver, case, args.reps)
        total_base += tb
        total_new += tn
        max_base = max(max_base, tb)
        max_new = max(max_new, tn)
        same = _comparable(rb) == _comparable(rn)
        mismatches += 0 if same else 1
        label = "可行" if rb["feasible"] else "无解"
        print(f"{i + 1:2d}. {label}  原版 {tb * 1000:7.2f} ms  "
              f"新版 {tn * 1000:6.2f} ms  加速 {tb / tn:8.1f}x  "
              f"{'一致' if same else '不一致!'}")

    ratio = total_new / total_base if total_base else 0.0
    print()
    print(f"进程内总 CPU: 原版 {total_base:.3f} s, 新版 {total_new:.3f} s, "
          f"比值 {ratio:.3f}（要求 <= 0.5）")
    print(f"最慢单请求: 原版 {max_base * 1000:.2f} ms, 新版 {max_new * 1000:.2f} ms")
    print(f"回包不一致: {mismatches} / {len(cases)}")

    cold_ratio = None
    if not args.no_cold:
        # 新进程冷启动：直接按文件路径载入求解器模块（不经 Flask 包），
        # 从载入开始计 CPU，到首次 solve 结束。
        py = sys.executable
        with tempfile.TemporaryDirectory() as tmp:
            src = subprocess.run(
                ["git", "-C", REPO_ROOT, "show",
                 f"{os.environ.get('BASELINE_REV', 'HEAD')}:app/solver.py"],
                check=True, capture_output=True, text=True,
            ).stdout
            base_path = os.path.join(tmp, "baseline_solver.py")
            with open(base_path, "w", encoding="utf-8") as fh:
                fh.write(src)
            new_path = os.path.join(REPO_ROOT, "app", "solver.py")
            driver = (
                "import time, json, sys, importlib.util\n"
                "start = time.process_time()\n"
                "spec = importlib.util.spec_from_file_location('solver', sys.argv[1])\n"
                "mod = importlib.util.module_from_spec(spec)\n"
                "spec.loader.exec_module(mod)\n"
                "payload = json.loads(sys.stdin.read())\n"
                "mod.solve(payload['tieup'], payload['picks'], payload['specs'])\n"
                "print(time.process_time() - start)\n"
            )
            sample = cases[:4]
            t_base = t_new = 0.0
            for case in sample:
                payload = json.dumps(case)
                base_times = [
                    float(subprocess.run([py, "-c", driver, base_path],
                                         input=payload, text=True,
                                         capture_output=True, check=True).stdout)
                    for _ in range(3)
                ]
                new_times = [
                    float(subprocess.run([py, "-c", driver, new_path],
                                         input=payload, text=True,
                                         capture_output=True, check=True).stdout)
                    for _ in range(3)
                ]
                t_base += min(base_times)
                t_new += min(new_times)
            cold_ratio = t_new / t_base if t_base else 0.0
            print(f"新进程冷启动（按文件载入求解器+首次求解，{len(sample)} 个请求）"
                  f"总 CPU: 原版 {t_base:.4f} s, 新版 {t_new:.4f} s, "
                  f"比值 {cold_ratio:.3f}）")

    resident = new_solver.resident_bytes()
    print(f"新版常驻提速数据: {resident} 字节 ({resident / 1048576:.3f} MiB，"
          "预算 2 MiB)")

    ok = (mismatches == 0 and ratio <= 0.5
          and (cold_ratio is None or cold_ratio <= 0.5)
          and resident <= 2 * 1024 * 1024)
    print("结果:", "通过" if ok else "未通过")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
