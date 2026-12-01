"""Flask 配绳网页：四综四踏板织机挂绳优化。

页面与 API 均为无状态：前端保存“当前已接受的方案”，新指定导致无解时
不把它发给后端覆盖旧状态，因此原挂法、踩法和已接受指定自然保留。
"""

from __future__ import annotations

from flask import Flask, jsonify, render_template, request

from .solver import MAX_PICKS, MAX_TREADLES_PER_PICK, SHAFTS, TREADLES, solve


def create_app() -> Flask:
    app = Flask(__name__)

    @app.get("/")
    def index():
        return render_template(
            "index.html",
            shafts=SHAFTS,
            treadles=TREADLES,
            max_picks=MAX_PICKS,
            max_treadles=MAX_TREADLES_PER_PICK,
        )

    @app.post("/api/solve")
    def api_solve():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"ok": False, "errors": ["请求体必须是 JSON 对象"]}), 400

        errors = _validate(payload)
        if errors:
            return jsonify({"ok": False, "errors": errors}), 400

        result = solve(
            payload["tieup"],
            payload["picks"],
            payload.get("specs") or [],
        )
        return jsonify({"ok": True, "result": result})

    return app


def _validate(payload: dict) -> list[str]:
    """校验入参，返回错误信息列表（空列表表示通过）。"""
    errors: list[str] = []

    tieup = payload.get("tieup")
    if not isinstance(tieup, list) or len(tieup) != SHAFTS or any(
        not isinstance(row, list)
        or len(row) != TREADLES
        or any(cell not in (0, 1, False, True) for cell in row)
        for row in tieup
    ):
        errors.append(f"tieup 必须是 {SHAFTS}x{TREADLES} 的 0/1 矩阵")
        tieup = None

    picks = payload.get("picks")
    if not isinstance(picks, list) or not 1 <= len(picks) <= MAX_PICKS:
        errors.append(f"picks 必须含 1..{MAX_PICKS} 梭")
        picks = []
    for i, pick in enumerate(picks):
        if (
            not isinstance(pick, list)
            or not 1 <= len(pick) <= SHAFTS - 1
            or any(
                not isinstance(s, int)
                or isinstance(s, bool)
                or not 1 <= s <= SHAFTS
                for s in pick
            )
            or len(set(pick)) != len(pick)
        ):
            errors.append(f"第 {i + 1} 梭必须选 1..{SHAFTS - 1} 个互不相同的综框（1..{SHAFTS}）")

    specs = payload.get("specs") or []
    if not isinstance(specs, list):
        errors.append("specs 必须是数组")
        specs = []
    seen_picks: set[int] = set()
    for item in specs:
        if not isinstance(item, dict):
            errors.append("指定项必须是对象")
            continue
        pick_no = item.get("pick")
        treadles = item.get("treadles")
        if (
            not isinstance(pick_no, int)
            or isinstance(pick_no, bool)
            or not 1 <= pick_no <= len(picks)
        ):
            errors.append(f"指定的梭号 pick 必须在 1..{len(picks) or MAX_PICKS} 之间且与梭数匹配")
            continue
        if pick_no in seen_picks:
            errors.append(f"第 {pick_no} 梭有重复指定")
            continue
        if (
            not isinstance(treadles, list)
            or not 1 <= len(treadles) <= MAX_TREADLES_PER_PICK
            or any(
                not isinstance(t, int)
                or isinstance(t, bool)
                or not 1 <= t <= TREADLES
                for t in treadles
            )
            or len(set(treadles)) != len(treadles)
        ):
            errors.append(
                f"第 {pick_no} 梭的 treadles 必须是 1..{MAX_TREADLES_PER_PICK} 个"
                f"互不相同的踏板（1..{TREADLES}）"
            )
            continue
        seen_picks.add(pick_no)

    return errors
