"""生成网页用的两份静态资料：
1. examples.json：示例按钮的提前跑好的结果（面试官点示例不调大模型，Key 额度用完也能看）
2. demo_logs.jsonl：模拟的 4 周使用日志，只用于演示效果页的指标怎么算，页面上标注“示例数据”

用法：python -m app.build_assets
"""
from __future__ import annotations

import json
import random
from datetime import datetime, timedelta
from pathlib import Path

from agent.graph import draft

HERE = Path(__file__).parent

EXAMPLES = {
    "beauty": [
        "上个月领了券没用、这周又来看过券能用的商品的人",
        "高价值会员里最近30天没来买过的",
        "去年买过、今年还没买的人，去掉员工",
        "近90天看过面霜，但近一年没买过面霜的人",
        "忠实客户有哪些",
        "最近买过面霜的人",
    ],
    "apparel": [
        "高价值客户里今年还没买过的",
        "最近7天加购了外套但没买外套的人",
        "去年消费超过2000、今年消费不到500的会员",
        "沉睡会员，排除员工",
        "帮我找优质会员",
        "职业是教师的会员",
    ],
}


def build_examples():
    out = {}
    for brand, qs in EXAMPLES.items():
        for q in qs:
            r = draft(q, brand, version="v4")
            keep = {k: r.get(k) for k in ("status", "source", "rule", "assumptions", "clarify", "tool_trace", "tokens", "seconds")}
            out[f"{brand}|{q}"] = keep
            print(brand, q, r["status"], r.get("count"))
    (HERE / "examples.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


def build_demo_logs():
    rnd = random.Random(7)
    start = datetime(2026, 11, 16)
    rows = []
    change_types = ["时间范围", "金额门槛", "品类", "增删条件", "且/或关系", "排除条件"]
    for i in range(640):
        t = start + timedelta(minutes=rnd.randint(0, 28 * 24 * 60))
        brand = rnd.choice(["beauty", "beauty", "apparel"])
        complex_q = rnd.random() < 0.3
        if rnd.random() < 0.22:
            src = "template"
        else:
            src = "agent"
        clarified = src == "agent" and rnd.random() < 0.18
        r = rnd.random()
        p_direct, p_one = (0.30, 0.20) if complex_q else (0.58, 0.18)
        if r < p_direct:
            outcome, n_changes = "直接保存", 0
        elif r < p_direct + p_one:
            outcome, n_changes = "改 1 处后保存", 1
        elif r < 0.9:
            outcome, n_changes = "改多处后保存", rnd.randint(2, 4)
        else:
            outcome, n_changes = "放弃，转手动", 0
        base = rnd.lognormvariate(1.9, 0.55) + n_changes * 1.8 + (1.5 if clarified else 0)
        rows.append({"time": t.strftime("%Y-%m-%d %H:%M"), "brand": brand, "source": src, "clarified": clarified,
                     "complex": complex_q, "outcome": outcome,
                     "changes": rnd.sample(change_types, min(n_changes, len(change_types))),
                     "minutes": round(base, 1) if outcome != "放弃，转手动" else None})
    # 对照：灰度前 4 周手工拼条件的配置耗时
    for i in range(420):
        t = start - timedelta(days=28) + timedelta(minutes=rnd.randint(0, 28 * 24 * 60))
        rows.append({"time": t.strftime("%Y-%m-%d %H:%M"), "brand": rnd.choice(["beauty", "apparel"]), "source": "manual_before",
                     "minutes": round(rnd.lognormvariate(3.2, 0.5), 1)})
    rows.sort(key=lambda x: x["time"])
    with open(HERE / "demo_logs.jsonl", "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    build_demo_logs()
    build_examples()
