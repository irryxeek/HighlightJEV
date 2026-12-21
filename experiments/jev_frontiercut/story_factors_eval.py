"""Evaluate all eight sealed prompt variants. Keep diagnostic coverage separate from official rewards."""

from statistics import mean

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_cues, story_evidence, story_recheck
from . import story_factors as exp
from .local_p01_arms import check_time

FACTORS = ("goal", "stem", "answers")


def rows_for(code):
    mod, obs, cfg, _ = exp.load(code)
    data = {}
    for arm in exp.ARMS:
        check_time()
        root = exp.ROOT / code / arm
        proof = read(root / "inputs.json")
        result = read(root / "scores.json")
        plans = read(root / "plans.json")
        content = {k: v for k, v in result.items() if k != "seal"}
        if (
            proof["base"] != digest(cfg)
            or proof["protocol"] != file_digest(exp.PROTOCOL)
            or proof["code"] != code
            or proof["arm"] != arm
            or proof["observations"] != digest(obs)
            or proof["request"] != exp.mix(arm, cfg)
            or proof["picker"] != file_digest(mod.__file__)
            or result["seal"] != digest(proof)
            or plans["scores"] != digest(content)
            or content["order"] != proof["request"]["order"]
            or len(obs) != len(content["rows"])
            or content["cost"]["calls"] != len(obs)
        ):
            raise ValueError("Question or evidence drift")
        rebuilt = {"original": story_recheck.decide(mod, result["rows"])}
        if code == "P05":
            rebuilt["none"] = story_cues.editor("none")(result["rows"])
        if rebuilt != plans["plans"]:
            raise ValueError("Unexpected edit")
        data[arm] = dict(cost=content["cost"], plans=rebuilt, seal=digest(plans))
    return data


def metrics(code, plan, marks):
    if not plan:
        return dict(hits=[], whole=0, valid=False, seconds=0)
    if code == "P05":
        v = story_cues.measure(plan, marks)
        return dict(
            hits=sorted(key for p in v["chapters"] for key in p["complete"]),
            whole=v["whole"],
            content=v["fraction"],
            paired=v["paired"],
            valid=True,
            seconds=v["seconds"],
        )
    hits = story_evidence.trace(plan["cuts"], marks)["complete"]
    return dict(hits=hits, whole=len(hits), valid=True, seconds=plan["duration"])


def difference(data, key):
    if set(data) != set(exp.ARMS):
        raise ValueError("Incomplete factorial")
    effects = {}
    for j, tag in enumerate(FACTORS):
        pairs = {}
        for baseline in exp.ARMS:
            if baseline[j] != "a":
                continue
            treatment = baseline[:j] + "m" + baseline[j + 1 :]
            pairs[baseline + "_" + treatment] = data[treatment][key] - data[baseline][key]
        values = list(pairs.values())
        effects[tag] = dict(
            pairs=pairs,
            mean=mean(values),
            consistent=bool(min(values) >= 0 and max(values) > 0 or max(values) <= 0 and min(values) < 0),
        )
    return effects


def evaluate():
    all_inputs = {code: rows_for(code) for code in exp.FIELDS}
    marks = {code: story_evidence.examples(code) for code in exp.FIELDS}
    report = {}
    for code, raw in all_inputs.items():
        for setting in raw["mmm"]["plans"]:
            check_time()
            rows = {
                arm: dict(**metrics(code, v["plans"][setting], marks[code]), cost=v["cost"])
                for arm, v in raw.items()
            }
            keys = ("whole",)
            if code == "P05" and all(t["valid"] for t in rows.values()):
                keys += ("paired", "content")
            effects = {k: difference(rows, k) for k in keys}
            report[code + "_" + setting] = dict(results=rows, effects=effects)
            print(code, setting, [(a, v["whole"]) for a, v in rows.items()], flush=True)
            print(effects["whole"], flush=True)
    save(
        exp.ROOT / "diagnosis.json",
        dict(
            official=False,
            scope="known development material, timing only",
            inputs=digest(all_inputs),
            marks=digest(marks),
            results=report,
        ),
    )


if __name__ == "__main__":
    evaluate()
