"""Separate order-dependent and order-averaged probability differences without recutting."""

from statistics import mean

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest

from . import story_replace as task
from . import story_replace_ask as ask
from .local_p01_arms import check_time


def separate(pair):
    direct, reverse = (row["scores"] for row in pair)
    # Positive values favor the alternative in either layout.
    x = direct["second"] - direct["first"]
    y = reverse["first"] - reverse["second"]
    return dict(forward=x, reverse=y, common=(x + y) / 2, second=(x - y) / 2)


def summarize(values):
    return dict(
        n=len(values),
        common_abs=mean(abs(v["common"]) for v in values),
        second_abs=mean(abs(v["second"]) for v in values),
        second_mean=mean(v["second"] for v in values),
        flipped=sum(v["forward"] * v["reverse"] < 0 for v in values),
    )


def run():
    report = {}
    for code in task.prev.CODES:
        check_time()
        folder = task.ROOT / code
        items = read(folder / "record.json")
        impact = read(folder / "impact.json")
        plans = read(folder / "plans.json")
        if plans["record"] != digest({k: v for k, v in items.items() if k != "seal"}) or impact[
            "seal"
        ] != digest(plans):
            raise ValueError("Incorrect archive")
        data = {}
        for kind in ask.QUESTIONS:
            flips = {}
            unique = {}
            for k, row in items["records"].items():
                vals = separate(row[kind])
                key = tuple(z["key"] for z in row[kind])
                unique[key] = vals
                flips[k] = vals
                if abs(vals["common"]) == abs(vals["second"]):
                    continue
                if (abs(vals["common"]) < abs(vals["second"])) != (vals["forward"] * vals["reverse"] < 0):
                    raise ValueError("Order arithmetic drift")
            stats = summarize(list(flips.values()))
            data[kind] = dict(stats=stats, unique=summarize(list(unique.values())), rows=flips)
            print(code, kind, stats)
        report[code] = dict(posthoc=True, impact=digest(impact), summary=data)
    save(task.ROOT / "order.json", report)


if __name__ == "__main__":
    run()
