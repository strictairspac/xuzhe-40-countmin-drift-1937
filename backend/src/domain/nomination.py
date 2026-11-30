def review(candidates: list[dict], counts: dict[str, dict[str, int]], floor: int, growth: int) -> list[dict]:
    reviewed = []
    for item in candidates:
        reason = item["reason"]
        current, baseline = counts[reason]["current"], counts[reason]["baseline"]
        if item["estimated_current"] < current or item["estimated_baseline"] < baseline:
            raise RuntimeError("正计数草图不可低估真实次数")
        increase = current - baseline
        if current < floor:
            status = "sketch_collision"
        elif increase < growth:
            status = "increase_below_threshold"
        else:
            status = "send_to_maintenance"
        reviewed.append({
            **item, "current": current, "baseline": baseline,
            "increase": increase, "status": status,
        })
    return sorted(reviewed, key=lambda item: (-item["increase"], -item["current"], item["reason"]))
