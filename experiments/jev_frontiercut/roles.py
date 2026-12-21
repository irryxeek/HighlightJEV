"""Attribution and choice order check on two already seen local examples."""

import argparse

from sv_jev_direct.measure import trace_summary
from sv_jev_direct.run import Cache
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest
from highlightjev.joint_edit.direct import question

from . import briefs, local, render

ATTRIBUTION = {
    "interview": (
        0,
        "Who provides an account of how the dog was at the beginning of this case? "
        "Use only the current excerpt. Distinguish an answer from the host's lead-in.",
        "The person taking care of the dog describes her initial expectations, first encounter, "
        "condition on arrival or first examination in her own words.",
        "The presenter introduces the situation or asks about it without the caregiver giving "
        "a first-hand account of how it began here.",
    ),
    "ceremony": (
        2,
        "Which connection across generations is actually described in this excerpt?",
        "Students or graduates from different classes are linked by tradition, shared experiences "
        "or an activity between older and younger graduates.",
        "The generations are linked by family history or by handing down a job, without explaining "
        "a connection between cohorts of graduates.",
    ),
}


def queries(name):
    _, prompt, wanted, other = ATTRIBUTION[name]
    result = {}
    for key, y, n in [("target", wanted, other), ("other", other, wanted)]:
        for order in [0, 1]:
            result[key + "_" + str(order)] = question(
                prompt,
                {
                    "yes": y,
                    "no": n,
                    "unclear": "Neither account is given or there is too little information.",
                },
                bool(order),
            )
    return result


def run(cache, name, export):
    base = local.ROOT / name
    old = read(local.HERE / (name + "_local_v2.json"))
    rows = read(base / "decisions.json")
    brief = briefs.BRIEFS[name]
    media = local.DATA / (brief["source"] + ".mp4")
    items, sig = local.observations(media, brief, base)
    if (
        digest(rows) != old["decisions"]
        or old["inputs"] != sig
        or cache.model != old["model"]
        or file_digest(briefs.__file__) != old["policy"]
        or file_digest(local.__file__) != old["code"]
    ):
        raise ValueError("Baseline has changed")
    role = "part" + str(ATTRIBUTION[name][0])
    results = []
    traces = []
    changes = []
    for item, baseline in zip(items, rows, strict=True):
        ans, tr = local.ask(
            cache, local.state(brief, item["asr"], item["frames"]), item["frames"], queries(name)
        )
        traces.append(tr)
        results.append(dict(**ans, key=tr["key"]))
        changes.append(dict(baseline, verdict={**baseline["verdict"], role: ans["target"]}))
    out = briefs.plan(changes, brief)
    out["seconds"] = round(sum(b - a for a, b in out["cuts"]), 4)
    out["duration_ok"] = 0 < out["seconds"] <= brief["cap"] and out["seconds"] >= brief.get("minimum", 0)
    if out["cuts"] and export:
        out["delivery"] = render.render(
            media, [tuple(z) for z in out["cuts"]], base / "attributed" / "result.mp4"
        )
    save(base / "attribution.json", results)
    summary = dict(
        benchmark_score=None,
        dataset="TVSum local exercise only",
        role=role,
        max_position_difference=max(abs(z["target"]["p"]["yes"] - z["other"]["p"]["no"]) for z in results),
        seal=digest(old),
        control=digest(results),
        protocol=file_digest(local.HERE / "roles.md"),
        code=file_digest(__file__),
        plan=out,
        cost=trace_summary(traces),
    )
    save(local.HERE / (name + ("_attributed_export" if export else "_attributed") + ".json"), summary)
    print(name, out["assignments"], out["cuts"], out["seconds"], flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--measure", action="store_true")
    p.add_argument("--render", action="store_true")
    args = p.parse_args()
    cache = Cache(args.measure)
    for tag in ATTRIBUTION:
        run(cache, tag, args.render)
