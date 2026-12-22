"""一键跑分。

用法：
  python -m eval.run_eval                  # 跑 v1-v4 全部
  python -m eval.run_eval --versions v4    # 只跑 v4
  python -m eval.run_eval --set blind      # 跑盲测题

输出：eval/results/<题集>_<版本>.jsonl（逐题明细）和 eval/results/summary_<题集>.md（成绩表）
"""
from __future__ import annotations

import argparse
import json
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from agent.graph import draft
from agent.rules import load_catalog, run_rule

OUT = Path(__file__).parent / "results"


def judge(case: dict, res: dict, gold_ids: set | None) -> tuple[bool, str]:
    st = res.get("status")
    if case["expect"] == "clarify":
        if st == "clarify":
            return True, ""
        return False, "该追问却硬出结果" if st in ("ok", "template") else "生成失败"
    if st == "clarify":
        return False, "该出结果却追问"
    if st not in ("ok", "template") or "members" not in res:
        return False, "生成失败（检查不过或 SQL 报错）"
    if res["members"] == gold_ids:
        return True, ""
    return False, "人群不一致"


def run_case(case: dict, version: str) -> dict:
    cat = load_catalog(case["brand"])
    gold_ids = run_rule(case["gold"], cat) if case["gold"] else None
    try:
        res = draft(case["query"], case["brand"], version=version)
    except Exception as e:  # noqa: BLE001
        res = {"status": "error", "errors": [repr(e)]}
    ok, why = judge(case, res, gold_ids)
    row = {"id": case["id"], "type": case["type"], "brand": case["brand"], "query": case["query"],
           "version": version, "correct": ok, "error_type": why, "status": res.get("status"),
           "source": res.get("source"), "rule": res.get("rule"), "sql": res.get("sql") if version == "v1" else None,
           "clarify": res.get("clarify"), "assumptions": res.get("assumptions"), "errors": res.get("errors"),
           "count": res.get("count"), "gold_count": len(gold_ids) if gold_ids is not None else None,
           "gold": case["gold"], "tokens": res.get("tokens"), "seconds": res.get("seconds")}
    if gold_ids is not None and "members" in res:
        m = res["members"]
        row["overlap"] = len(m & gold_ids)
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--versions", default="v1,v2,v3,v4")
    ap.add_argument("--set", default="main", choices=["main", "blind"])
    ap.add_argument("--workers", type=int, default=6)
    args = ap.parse_args()
    if args.set == "main":
        from eval.cases import CASES
    else:
        from eval.blind_cases import CASES  # type: ignore
    OUT.mkdir(exist_ok=True)
    summary = {}
    for v in args.versions.split(","):
        t0 = time.time()
        with ThreadPoolExecutor(args.workers) as ex:
            rows = list(ex.map(lambda c: run_case(c, v), CASES))
        with open(OUT / f"{args.set}_{v}.jsonl", "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        acc = sum(r["correct"] for r in rows) / len(rows)
        by_type = defaultdict(list)
        for r in rows:
            by_type[r["type"]].append(r["correct"])
        summary[v] = {"acc": acc, "by_type": {k: sum(x) / len(x) for k, x in by_type.items()},
                      "errors": Counter(r["error_type"] for r in rows if not r["correct"]),
                      "template_share": sum(1 for r in rows if r["status"] == "template") / len(rows),
                      "avg_seconds": sum(r["seconds"] or 0 for r in rows) / len(rows),
                      "avg_tokens": sum(r["tokens"] or 0 for r in rows) / len(rows)}
        print(f"{v}: 准确率 {acc:.1%}，用时 {time.time() - t0:.0f} 秒，错误 {dict(summary[v]['errors'])}")
    write_summary(args.set, summary)


def write_summary(name: str, summary: dict):
    types = list(next(iter(summary.values()))["by_type"])
    lines = [f"# 跑分结果（{name}）", "", "| 版本 | 准确率 | " + " | ".join(types) + " | 平均耗时 | 平均 token |",
             "|---" * (len(types) + 4) + "|"]
    for v, s in summary.items():
        lines.append(f"| {v} | **{s['acc']:.0%}** | " + " | ".join(f"{s['by_type'][t]:.0%}" for t in types)
                     + f" | {s['avg_seconds']:.1f} 秒 | {s['avg_tokens']:.0f} |")
    lines += ["", "## 错误类型", ""]
    for v, s in summary.items():
        lines.append(f"- {v}：" + "；".join(f"{k} {n}" for k, n in s["errors"].most_common()))
    (OUT / f"summary_{name}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
