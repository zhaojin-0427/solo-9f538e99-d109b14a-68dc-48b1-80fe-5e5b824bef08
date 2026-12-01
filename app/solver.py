"""四综四踏板织机挂绳（tie-up）优化求解器。

领域约定
--------
- 4 个综框（shaft）编号 0..3，4 块踏板（treadle）编号 0..3。
- 挂绳矩阵 tieup[s][t] 为真表示综框 s 挂在踏板 t 上；踩下 t 会抬起
  所有与 t 相连的综框。
- 一梭可选 1..2 块踏板同时踩下，踏板抬起的框取并集，且并集必须
  **恰好**等于该梭要求抬起的框（不多也不少）。
- 一次重排的代价 = 新挂法相对现有挂法的加绳数 + 拆绳数
  （即两个 4x4 0/1 矩阵的汉明距离）。

求解方式：挂法总共只有 2^16 = 65536 种，直接穷举，取代价最小且
能完成全部梭口的挂法；同代价时以矩阵整数编码最小者为准，保证
结果确定、可复现。
"""

from __future__ import annotations

SHAFTS = 4
TREADLES = 4
N_TIEUPS = 1 << (SHAFTS * TREADLES)  # 65536
MAX_PICKS = 16
MAX_TREADLES_PER_PICK = 2

# 合法踩法：单踏板与两踏板组合，按整数位掩码升序排列。
# 位 t 为 1 表示踩下踏板 t（内部 0 基）。
TREADLE_COMBOS: list[int] = [
    1 << t for t in range(TREADLES)
] + [
    (1 << a) | (1 << b)
    for a in range(TREADLES)
    for b in range(a + 1, TREADLES)
]


def matrix_to_int(matrix: list[list[int]]) -> int:
    """4x4 挂绳矩阵转整数编码：位 s*4+t 表示 (s, t) 是否有绳。"""
    value = 0
    for s in range(SHAFTS):
        for t in range(TREADLES):
            if matrix[s][t]:
                value |= 1 << (s * SHAFTS + t)
    return value


def int_to_matrix(value: int) -> list[list[int]]:
    return [
        [1 if value & (1 << (s * SHAFTS + t)) else 0 for t in range(TREADLES)]
        for s in range(SHAFTS)
    ]


def _treadle_raises(tieup: int) -> list[int]:
    """每块踏板踩下时抬起的综框掩码（位 s 为 1 表示框 s 抬起）。"""
    raised = [0] * TREADLES
    for s in range(SHAFTS):
        row = (tieup >> (s * SHAFTS)) & 0b1111
        for t in range(TREADLES):
            if row & (1 << t):
                raised[t] |= 1 << s
    return raised


def _combo_raises(raised: list[int], combo: int) -> int:
    result = 0
    for t in range(TREADLES):
        if combo & (1 << t):
            result |= raised[t]
    return result


def _best_treadling(raised: list[int], required_masks: list[int]) -> list[int] | None:
    """给定挂法与各梭要求，返回每梭的踩法（踏板位掩码列表）。

    不可行返回 None。每梭在可行踩法中取 TREADLE_COMBOS 序最靠前者
    （优先单踏板，其次编号最小的两板组合），保证输出确定。
    """
    treadling: list[int] = []
    for required in required_masks:
        chosen = None
        for combo in TREADLE_COMBOS:
            if _combo_raises(raised, combo) == required:
                chosen = combo
                break
        if chosen is None:
            return None
        treadling.append(chosen)
    return treadling


def _treadling_with_specs(
    raised: list[int],
    required_masks: list[int],
    specs: dict[int, int],
) -> list[int] | None:
    """带织工指定的踩法安排：指定梭必须用指定踏板，其余梭自行选优。"""
    treadling: list[int] = []
    for i, required in enumerate(required_masks):
        if i in specs:
            combo = specs[i]
            if _combo_raises(raised, combo) != required:
                return None
            treadling.append(combo)
        else:
            chosen = None
            for combo in TREADLE_COMBOS:
                if _combo_raises(raised, combo) == required:
                    chosen = combo
                    break
            if chosen is None:
                return None
            treadling.append(chosen)
    return treadling


def _hamming(a: int, b: int) -> int:
    return (a ^ b).bit_count()


def solve(
    current_matrix: list[list[int]],
    picks: list[list[int]],
    specs: list[dict] | None = None,
) -> dict:
    """求加绳+拆绳总数最少的挂法。

    参数
    ----
    current_matrix: 现有挂绳，4x4 的 0/1 嵌套列表。
    picks: 每梭要求抬起的综框列表（1 基编号），长度 1..16，
           每梭 1..3 个综框。输入合法性由上层 API 校验。
    specs: 织工指定，形如 [{"pick": 1, "treadles": [1, 2]}]，
           pick 与 treadles 均为 1 基，每梭 1..2 块踏板。

    返回
    ----
    可行时::

        {"feasible": True, "cost": int, "added": int, "removed": int,
         "tieup": [[0/1]*4]*4, "treadling": [[treadle 1基...], ...],
         "tieup_code": int}

    无解时::

        {"feasible": False, "reason": str}
    """
    current = matrix_to_int(current_matrix)
    required_masks = [sum(1 << (s - 1) for s in pick) for pick in picks]

    spec_map: dict[int, int] = {}
    if specs:
        for item in specs:
            i = item["pick"] - 1
            spec_map[i] = sum(1 << (t - 1) for t in item["treadles"])

    best: tuple[int, int, list[int]] | None = None  # (代价, 挂法编码, 踩法)
    for candidate in range(N_TIEUPS):
        cost = _hamming(candidate, current)
        if best is not None and cost > best[0]:
            continue
        raised = _treadle_raises(candidate)
        if spec_map:
            treadling = _treadling_with_specs(raised, required_masks, spec_map)
        else:
            treadling = _best_treadling(raised, required_masks)
        if treadling is None:
            continue
        if best is None or cost < best[0] or (cost == best[0] and candidate < best[1]):
            best = (cost, candidate, treadling)

    if best is None:
        reason = "不存在能满足全部梭口"
        if spec_map:
            reason += "与全部已指定踩法"
        reason += "的挂法"
        return {"feasible": False, "reason": reason}

    cost, tieup_code, treadling = best
    added = _hamming(tieup_code & ~current, 0)
    removed = _hamming(current & ~tieup_code, 0)
    return {
        "feasible": True,
        "cost": cost,
        "added": added,
        "removed": removed,
        "tieup": int_to_matrix(tieup_code),
        "tieup_code": tieup_code,
        "treadling": [
            [t + 1 for t in range(TREADLES) if combo & (1 << t)]
            for combo in treadling
        ],
    }
