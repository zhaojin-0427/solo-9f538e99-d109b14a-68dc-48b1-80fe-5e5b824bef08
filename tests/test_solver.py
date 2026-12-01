"""求解器单元测试。直接用 python3 -m unittest -v tests.test_solver 运行。"""

import unittest

from app.solver import (
    N_TIEUPS,
    TREADLE_COMBOS,
    int_to_matrix,
    matrix_to_int,
    solve,
)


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

    def test_deterministic_and_minimal(self):
        # 对随机输入，与独立的参考穷举实现交叉验证：可行性、最小代价、
        # 同代价下的最小编码挂法都必须一致。
        import random

        rng = random.Random(42)
        for _ in range(20):
            current = [[rng.randrange(2) for _ in range(4)] for _ in range(4)]
            n = rng.randrange(1, 9)
            picks = []
            for _ in range(n):
                k = rng.randrange(1, 4)
                picks.append(sorted(rng.sample(range(1, 5), k)))

            # 参考：独立全量扫描 65536 种挂法
            cur_code = matrix_to_int(current)
            masks = [sum(1 << (s - 1) for s in p) for p in picks]
            ref_best = None
            for code in range(N_TIEUPS):
                raised = [0] * 4
                for s in range(4):
                    for t in range(4):
                        if code & (1 << (s * 4 + t)):
                            raised[t] |= 1 << s
                ok = all(
                    any(_union(raised, combo) == m for combo in TREADLE_COMBOS)
                    for m in masks
                )
                if not ok:
                    continue
                cost = (code ^ cur_code).bit_count()
                key = (cost, code)
                if ref_best is None or key < ref_best[0]:
                    ref_best = (key, code)

            res = solve(current, picks)
            if ref_best is None:
                self.assertFalse(res["feasible"])
                continue
            self.assertTrue(res["feasible"])
            self.assertEqual(res["cost"], ref_best[0][0])
            self.assertEqual(res["tieup_code"], ref_best[1])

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
