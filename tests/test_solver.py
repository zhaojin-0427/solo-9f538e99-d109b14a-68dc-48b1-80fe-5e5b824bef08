"""求解器单元测试。直接用 python3 -m unittest -v tests.test_solver 运行。"""

import unittest

from app.solver import (
    N_TIEUPS,
    TREADLE_COMBOS,
    int_to_matrix,
    matrix_to_int,
    resident_bytes,
    solve as _solve,
)
from app import solver as solver_mod


def solve(*args, **kwargs):
    """每个用例都从空缓存开始，顺带覆盖「常驻数据”冷启动路径。"""
    solver_mod._COVERAGE_CACHE.clear()
    return _solve(*args, **kwargs)


def zero_tieup():
    return [[0] * 4 for _ in range(4)]


class TestEncoding(unittest.TestCase):
    def test_roundtrip(self):
        for code in (0, 1, 0b1010_0001_1111_0010, N_TIEUPS - 1):
            self.assertEqual(matrix_to_int(int_to_matrix(code)), code)

    def test_combo_count(self):
        # C(4,1) + C(4,2) = 10 种合法踩法
        self.assertEqual(len(TREADLE_COMBOS), 10)
        # 单踏板排在两板组合之前
        self.assertEqual(TREADLE_COMBOS[:4], [1, 2, 4, 8])


class TestSolve(unittest.TestCase):
    def test_empty_tieup_single_pick_prefers_one_treadle(self):
        # 从零挂绳开始，抬 1、2 框：最优是在一块板上挂两根绳，代价 2
        res = solve(zero_tieup(), [[1, 2]])
        self.assertTrue(res["feasible"])
        self.assertEqual(res["cost"], 2)
        self.assertEqual(res["added"], 2)
        self.assertEqual(res["removed"], 0)
        # 单板即可，不需要两板合踩
        self.assertEqual(len(res["treadling"][0]), 1)

    def test_two_treadle_combo_is_used_when_it_saves_cords(self):
        # 现状：板1 挂框1，板2 挂框2（改动它们代价高）。
        # 要抬 {1,2}：保留旧绳、两板合踩代价 0；改成单板双绳要加 1 拆 0。
        current = [
            [1, 0, 0, 0],
            [0, 1, 0, 0],
            [0, 0, 0, 0],
            [0, 0, 0, 0],
        ]
        res = solve(current, [[1, 2]])
        self.assertTrue(res["feasible"])
        self.assertEqual(res["cost"], 0)
        self.assertEqual(res["treadling"][0], [1, 2])

    def test_exact_union_no_extra_shafts(self):
        # 板1 同时挂了框 1、2、3；只要求抬框 1 时，单板 1 不可行（多抬），
        # 必须改挂法，且任何踩法的并集都不能多出框。
        current = [
            [1, 0, 0, 0],
            [1, 0, 0, 0],
            [1, 0, 0, 0],
            [0, 0, 0, 0],
        ]
        res = solve(current, [[1]])
        self.assertTrue(res["feasible"])
        # 旧挂法本身不可用（踩板1 会多抬框2、框3）。最优解会利用空闲板
        # 另挂一根框1 的绳（代价 1），至少也要改动 1 处。
        self.assertGreaterEqual(res["cost"], 1)
        treadles = res["treadling"][0]
        raised = set()
        for t in treadles:
            for s in range(4):
                if res["tieup"][s][t - 1]:
                    raised.add(s + 1)
        self.assertEqual(raised, {1})

    def test_spec_forces_treadle_choice(self):
        # 现状板1挂框1、板2挂框2；要求抬 {1,2}，自由解是两板合踩（代价0）。
        # 指定只踩板3：板3 需新挂框1、框2 两根绳，代价 2。
        current = [
            [1, 0, 0, 0],
            [0, 1, 0, 0],
            [0, 0, 0, 0],
            [0, 0, 0, 0],
        ]
        free = solve(current, [[1, 2]])
        self.assertEqual(free["treadling"][0], [1, 2])
        forced = solve(current, [[1, 2]], [{"pick": 1, "treadles": [3]}])
        self.assertTrue(forced["feasible"])
        self.assertEqual(forced["treadling"][0], [3])
        self.assertEqual(forced["cost"], 2)

    def test_conflicting_specs_rejected(self):
        # 同一挂绳矩阵下，板1 在两梭里要分别单独抬起 {1} 和 {1,2}，
        # 物理上不可能（一块板抬起的框固定），判定无解。
        current = zero_tieup()
        res = solve(
            current,
            [[1], [1, 2]],
            [
                {"pick": 1, "treadles": [1]},
                {"pick": 2, "treadles": [1]},
            ],
        )
        self.assertFalse(res["feasible"])
        self.assertIn("挂法", res["reason"])

    def test_infeasible_without_specs_too_many_distinct_picks(self):
        # 4 块板、每梭最多两块，只有 C(4,1)+C(4,2)=10 种踩法；
        # 枚举全部 14 种非空真子集梭口（掩码 1..14），超过 10 种必然无解。
        picks = []
        for mask in range(1, 0b1111):  # 1..14，跳过 0 与 15（全抬不允许）
            picks.append([s + 1 for s in range(4) if mask & (1 << s)])
        self.assertEqual(len(picks), 14)
        res = solve(zero_tieup(), picks)
        self.assertFalse(res["feasible"])

    def test_equivalent_to_reference_bruteforce(self):
        # 对随机（同时带指定与不带指定）的输入，与独立的参考穷举实现交叉
        # 验证：可行性、最小代价、同代价下的最小编码挂法、每梭踩法都必须
        # 与参考逐字段一致。参考实现只用组合踩法表，不依赖位图实现。
        import random

        rng = random.Random(2026)
        for _ in range(30):
            current = [[rng.randrange(2) for _ in range(4)] for _ in range(4)]
            n = rng.randrange(1, 17)
            picks = []
            for _ in range(n):
                k = rng.randrange(1, 4)
                picks.append(sorted(rng.sample(range(1, 5), k)))

            specs = None
            if rng.random() < 0.7:
                specs = []
                for pick_no in rng.sample(range(1, n + 1), rng.randrange(1, min(6, n) + 1)):
                    treadles = [rng.randrange(1, 5)]
                    second = rng.randrange(1, 5)
                    if second != treadles[0]:
                        treadles.append(second)
                    specs.append({"pick": pick_no, "treadles": treadles})

            ref = self._reference_solve(current, picks, specs)
            res = solve(current, picks, specs)
            if ref is None:
                self.assertFalse(res["feasible"])
                continue
            self.assertTrue(res["feasible"])
            self.assertEqual(res["cost"], ref["cost"])
            self.assertEqual(res["tieup_code"], ref["tieup_code"])
            self.assertEqual(res["tieup"], ref["tieup"])
            self.assertEqual(res["treadling"], ref["treadling"])
            self.assertEqual(res["added"], ref["added"])
            self.assertEqual(res["removed"], ref["removed"])

    def _reference_solve(self, current, picks, specs):
        """独立参考实现：对 65536 种挂法逐个按 10 种踩法检查。"""
        cur_code = matrix_to_int(current)
        masks = [sum(1 << (s - 1) for s in p) for p in picks]
        spec_map = {}
        if specs:
            for item in specs:
                spec_map[item["pick"] - 1] = sum(1 << (t - 1) for t in item["treadles"])

        best = None  # ((cost, code), bestributes...)
        best_key = None
        for code in range(N_TIEUPS):
            raised = [0] * 4
            for s in range(4):
                for t in range(4):
                    if code & (1 << (s * 4 + t)):
                        raised[t] |= 1 << s
            treadling = []
            ok = True
            for i, mask in enumerate(masks):
                chosen = None
                if i in spec_map:
                    combo = spec_map[i]
                    if _union(raised, combo) == mask:
                        chosen = combo
                else:
                    for combo in TREADLE_COMBOS:
                        if _union(raised, combo) == mask:
                            chosen = combo
                            break
                if chosen is None:
                    ok = False
                    break
                treadling.append([t + 1 for t in range(4) if chosen & (1 << t)])
            if not ok:
                continue
            key = ((code ^ cur_code).bit_count(), code)
            if best_key is None or key < best_key:
                best_key = key
                best = {
                    "cost": key[0],
                    "tieup_code": code,
                    "tieup": int_to_matrix(code),
                    "treadling": treadling,
                    "added": (code & ~cur_code).bit_count(),
                    "removed": (cur_code & ~code).bit_count(),
                }
        return best

    def test_covering_pairs_need_two_treadles(self):
        # 现有挂绳把四框各挂一块踏板；要求每梭抬相邻两框。只踩单板必须
        # 拆掉一些绳，最省的是保留 4 根、两板合踩，代价 0。
        current = [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]
        picks = [[1, 2], [2, 3], [3, 4], [1, 4]] * 4
        res = solve(current, picks, [])
        self.assertTrue(res["feasible"])
        self.assertEqual(res["cost"], 0)
        self.assertTrue(all(len(combo) == 2 for combo in res["treadling"]))

    def test_same_shafts_on_two_picks_keep_own_specs(self):
        # 两梭要求同一组综框，但各自指定不同踏板：两个指定都必须满足，
        # 不能因为“抬框相同”就合并。
        current = zero_tieup()
        res = solve(
            current,
            [[1, 2], [1, 2]],
            [
                {"pick": 1, "treadles": [1, 2]},
                {"pick": 2, "treadles": [3, 4]},
            ],
        )
        self.assertTrue(res["feasible"])
        self.assertEqual(res["treadling"], [[1, 2], [3, 4]])
        # 两块板上各挂框 1、框 2 的两根绳，共 4 根
        self.assertEqual(res["cost"], 4)

    def test_spec_on_pick_with_identical_neighbour_is_mandatory(self):
        # 第 1 梭自由、第 2 梭指定板 3；两梭要抬同样的框。自动踩法对第 1
        # 梭取序最靠前的组合，第 2 梭必须用指定，二者互不影响。
        current = zero_tieup()
        res = solve(current, [[1, 2], [1, 2]], [{"pick": 2, "treadles": [3]}])
        self.assertTrue(res["feasible"])
        self.assertEqual(res["treadling"][1], [3])
        self.assertEqual(res["treadling"][0], [3])  # 最省挂法让板 3 抬两框

    def test_sparse_feasible_set_enumerates_bits(self):
        # 可行挂法很少时（6 种三框梭口取交集，只剩几十种），会走「逐位
        # 枚举可行挂法」分支；结果仍须与参考穷举一致。
        picks = [[1, 2, 3], [1, 3, 4], [2, 3, 4]] * 5 + [[1, 2, 4]]
        res = solve(zero_tieup(), picks, [])
        ref = self._reference_solve(zero_tieup(), picks, None)
        self.assertTrue(res["feasible"])
        self.assertEqual(res["tieup_code"], ref["tieup_code"])
        self.assertEqual(res["cost"], ref["cost"])
        self.assertEqual(len(res["treadling"]), 16)
        feasible = solver_mod._ALL_TIEUPS
        for mask in (0b0111, 0b1101, 0b1110, 0b1011):
            feasible &= solver_mod._coverage_plane(mask)
        self.assertLessEqual(feasible.bit_count(), solver_mod._SPARSE_SCAN_LIMIT)

    def test_resident_data_under_2mib(self):
        # 常驻提速数据（位平面 + 可行位图缓存）不超过 2 MiB
        for mask in range(1, 16):
            solve(zero_tieup(), [[s + 1 for s in range(4) if mask & (1 << s)]])
        self.assertLessEqual(resident_bytes(), 2 * 1024 * 1024)
        self.assertGreater(resident_bytes(), 0)

    def test_full_workflow_sixteen_picks(self):
        # 16 梭上限可正常求解
        picks = ([[1], [2], [3], [4]] * 4)[:16]
        res = solve(zero_tieup(), picks)
        self.assertTrue(res["feasible"])
        self.assertEqual(len(res["treadling"]), 16)
        self.assertEqual(res["cost"], 4)  # 每块板挂一根绳即可


def _union(raised, combo):
    out = 0
    for t in range(4):
        if combo & (1 << t):
            out |= raised[t]
    return out


if __name__ == "__main__":
    unittest.main()
