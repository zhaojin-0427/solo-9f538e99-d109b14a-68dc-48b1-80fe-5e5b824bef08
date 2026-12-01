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

求解方式
--------
挂法总共只有 2^16 = 65536 种。原版对每种挂法都跑一遍踩法检查，最坏
一请求约 0.35 秒。这里把「哪些挂法能满足某梭口」预先算成 65536 位的
位图（Python 大整数），用 C 层的大整数按位运算一次筛出全部可行挂法，
再在可行集合里找与现有挂法汉明距离最小（同代价取编码最小）的挂法。
数学结果与原版逐位等价：

- 某挂法对某梭口可行 ⇔ 存在一种合法踩法（单板或两板），使每块被踩
  踏板所连综框的并集恰好等于该梭要求；
- 把「踏板 t 抬起综框 s」看作一个 65536 位的位平面 B[s][t]（索引即挂
  法整数编码），固定踩法组合 C 下「综框 s 被抬起」就是 C 中踏板对应
  位平面的按位或；要求为 1 取该或值，要求为 0 取反，四个综框全部满足
  即得该组合的可行位图，再对 10 种组合取按位或，得到该梭口的可行位图；
- 全部梭口与织工指定逐位与，剩下的位就是可行挂法集合。

提速用的常驻数据只有 16 个指数位平面（约 128 KiB）和最多 16 个按梭口
掩码缓存的可行位图（约 128 KiB），合计约 0.25 MiB，远低于 2 MiB 预算。
"""

from __future__ import annotations

import itertools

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

# 65536 个挂法编码的位平面。第 b 个平面的第 i 位 = 挂法编码 i 的二进制第 b 位。
_BIT_PLANES_BITS = SHAFTS * TREADLES
_ALL_TIEUPS = (1 << N_TIEUPS) - 1


def _build_bit_planes() -> tuple[int, ...]:
    """构造 16 个指数位平面（每个 65536 位）。

    第 b 位在编码序列里按 2^b 个 0、2^b 个 1 交替，故整张位图是一个
    重复的块，用整数除法/乘法直接生成，避免 65536 次 Python 循环。
    """
    planes = []
    for bit in range(_BIT_PLANES_BITS):
        run_bits = 1 << (bit + 1)
        block = ((1 << (1 << bit)) - 1) << (1 << bit)
        planes.append((_ALL_TIEUPS // ((1 << run_bits) - 1)) * block)
    return tuple(planes)


_BIT_PLANES = _build_bit_planes()

# 近距离异或掩码：代价 d 等价于挂法编码相差 d 个位。先在 d<=4 内找，
# 找得到时无需全表扫描。
_NEAR_XOR: list[list[int]] = [[] for _ in range(5)]
for _d in range(1, 5):
    for _bits in itertools.combinations(range(_BIT_PLANES_BITS), _d):
        _xor_mask = 0
        for _b in _bits:
            _xor_mask |= 1 << _b
        _NEAR_XOR[_d].append(_xor_mask)
del _d, _bits, _xor_mask, _b

# 可行位图缓存，键为梭口要求掩码（0..15）。最多 16 项。
_COVERAGE_CACHE: dict[int, int] = {}

# 可行挂法稀疏时直接遍历位集合；超过该阈值则顺序扫描 65536 个编码。
_SPARSE_SCAN_LIMIT = 1 << 14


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


def _combo_exact_plane(required: int, combo: int) -> int:
    """固定踩法组合下，恰好抬起 required 全部综框的挂法位图。

    对每个综框 s：把 combo 中各踏板对应的位平面按位或，得到“s 被抬起”
    的挂法集合；要求抬 s 则取该集合，要求不抬则取其补集；四综框交集即
    该组合的可行位图。
    """
    exact = _ALL_TIEUPS
    for s in range(SHAFTS):
        raised = 0
        for t in range(TREADLES):
            if combo & (1 << t):
                raised |= _BIT_PLANES[s * SHAFTS + t]
        if not (required >> s) & 1:
            raised ^= _ALL_TIEUPS
        exact &= raised
        if not exact:
            break
    return exact


def _coverage_plane(required: int) -> int:
    """所有合法踩法下能恰好抬起 required 的挂法位图（按梭口掩码缓存）。"""
    plane = _COVERAGE_CACHE.get(required)
    if plane is None:
        plane = 0
        for combo in TREADLE_COMBOS:
            plane |= _combo_exact_plane(required, combo)
        _COVERAGE_CACHE[required] = plane
    return plane


def _nearest_feasible(feasible: int, current: int) -> int | None:
    """在可行挂法位图里找与 current 汉明距离最小、同代价编码最小的挂法。"""
    if (feasible >> current) & 1:
        return current

    bitmap = feasible.to_bytes(N_TIEUPS // 8, "little")
    for masks in _NEAR_XOR[1:]:
        best = None
        for x in masks:
            candidate = current ^ x
            if (bitmap[candidate >> 3] >> (candidate & 7)) & 1:
                if best is None or candidate < best:
                    best = candidate
        if best is not None:
            return best

    best = None
    best_cost = _BIT_PLANES_BITS + 1
    if feasible.bit_count() <= _SPARSE_SCAN_LIMIT:
        bits = feasible
        while bits:
            low = bits & -bits
            candidate = low.bit_length() - 1
            cost = (candidate ^ current).bit_count()
            if cost < best_cost or (
                cost == best_cost and (best is None or candidate < best)
            ):
                best, best_cost = candidate, cost
            bits ^= low
        return best

    for candidate in range(N_TIEUPS):
        if not (bitmap[candidate >> 3] >> (candidate & 7)) & 1:
            continue
        cost = (candidate ^ current).bit_count()
        if cost < best_cost or (cost == best_cost and (best is None or candidate < best)):
            best, best_cost = candidate, cost
    return best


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

    # 先筛出满足全部梭口（及指定踩法）的可行挂法集合。
    feasible = _ALL_TIEUPS
    for required in dict.fromkeys(required_masks):
        feasible &= _coverage_plane(required)
        if not feasible:
            break
    if feasible:
        for i, combo in spec_map.items():
            if i >= len(required_masks):
                # 与逐梭检查一致：越界的指定不参与求解
                continue
            if combo == 0:
                if required_masks[i]:
                    feasible = 0
            else:
                feasible &= _combo_exact_plane(required_masks[i], combo)
            if not feasible:
                break

    tieup_code = _nearest_feasible(feasible, current) if feasible else None
    if tieup_code is None:
        reason = "不存在能满足全部梭口"
        if spec_map:
            reason += "与全部已指定踩法"
        reason += "的挂法"
        return {"feasible": False, "reason": reason}

    # 可行集合与逐梭检查等价；这里仍用逐梭函数生成踩法，保证自动踩法
    # 顺序、同价挂法取舍与回包格式和原版完全一致。
    raised = _treadle_raises(tieup_code)
    if spec_map:
        treadling = _treadling_with_specs(raised, required_masks, spec_map)
    else:
        treadling = _best_treadling(raised, required_masks)
    if treadling is None:  # 理论上不会发生；保守回退为无解
        return {"feasible": False, "reason": "不存在能满足全部梭口的挂法"}

    return {
        "feasible": True,
        "cost": _hamming(tieup_code, current),
        "added": _hamming(tieup_code & ~current, 0),
        "removed": _hamming(current & ~tieup_code, 0),
        "tieup": int_to_matrix(tieup_code),
        "tieup_code": tieup_code,
        "treadling": [
            [t + 1 for t in range(TREADLES) if combo & (1 << t)]
            for combo in treadling
        ],
    }


def resident_bytes() -> int:
    """提速常驻数据合计字节数（含位平面、可行位图缓存、异或掩码表）。"""
    import sys

    total = sys.getsizeof(_BIT_PLANES)
    total += sum(sys.getsizeof(plane) for plane in _BIT_PLANES)
    total += sys.getsizeof(_COVERAGE_CACHE)
    total += sum(
        sys.getsizeof(plane) for plane in _COVERAGE_CACHE.values()
    )
    total += sys.getsizeof(_NEAR_XOR)
    for masks in _NEAR_XOR:
        total += sys.getsizeof(masks)
        total += sum(sys.getsizeof(mask) for mask in masks)
    return total
