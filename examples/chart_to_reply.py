"""Synthetic profile → observed pillars → GX ranking → chat facts. Runs entirely offline."""
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / name) for name in ("llm", "materials", "shape", "gx")]
import advisory
import lab_context
from run import rank


def example():
    zone = ZoneInfo("Asia/Shanghai")
    # A fixed clock keeps observation freshness reproducible on future runs.
    observed = datetime(2024, 4, 15, 4, 20, tzinfo=zone).astimezone(timezone.utc)
    profile = {"calendar": "solar", "hour_known": True, "gender": "female",
               "year": 2001, "month": 2, "day": 9, "hour": 11, "minute": 15,
               "birth_timezone": zone.key}
    pillars = lab_context.saved_pillars(profile)
    _, native_request, window = lab_context.chart_input(profile, pillars, "saved_profile", zone, observed)
    sample, = native_request["samples"]
    ranking = rank(json.dumps(native_request, ensure_ascii=False).encode("utf-8"))
    current, = ranking["timeline"]
    # Use the chat service's own normalizer, including validation of tied leaders and compatible directions.
    natal_view = advisory.row_info(ranking["natal"], ranking["algorithm_version"], include_excerpts=True)
    current_view = advisory.row_info(current, ranking["algorithm_version"], include_excerpts=True)
    text, citations = advisory.scoped_reading("compare", {"natal": natal_view, "current": current_view},
                                              window, observed, sample["pillars"]["hour"])
    if citations:
        raise RuntimeError("The offline run did not load a private evidence pack.")
    return {"example": "合成档案，固定观察时间", "pillars": pillars, "sample": sample,
            "algorithm": ranking["algorithm_version"], "source_mode": ranking["source_mode"],
            "baseline": current_view["baseline"],
            "leading_actions": [r for r in current_view["actions"] if r["rank"] == 1],
            "leading_directions": [r for r in current_view["directions"] if r["rank"] == 1],
            "deterministic_reply_facts": text, "citations": citations}


if __name__ == "__main__":
    print(json.dumps(example(), ensure_ascii=False, indent=2))
