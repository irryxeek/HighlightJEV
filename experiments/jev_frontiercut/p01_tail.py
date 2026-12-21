"""Frozen target and outcome question, controlled changes to display after a shot."""

import argparse
from copy import deepcopy
import time
from pathlib import Path

from sv_jev_direct.measure import trace_summary
from sv_jev_direct.run import Cache
from sv_jev_position import api
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p01_restart as old

ROOT = old.ROOT.parent / "tail"
PROTOCOL = Path(__file__).with_name("p01_tail_1221.md")
MODES = {"reverse": (4, 3, 2, 1, 0), "first": (0,) * 5, "last": (4,) * 5, "single": (4,)}


def present(obs, i, order):
    state, frames = old.flank.observe(obs, i, "trail")
    content = state["messages"][0]["content"]
    if (
        len(frames) != 15
        or content[-6].get("text") != "AFTER"
        or [x["image_url"]["url"] for x in content[-5:]] != [x["path"] for x in frames[-5:]]
        or order not in MODES.values()
    ):
        raise ValueError("Different presentation or unregistered order")
    # The compiler rewrites each image block. Repeated frames need separate objects.
    content[-5:] = [deepcopy(content[-5 + j]) for j in order]
    return state, frames[:10] + [frames[10 + j] for j in order]


def prepare():
    source, obs, banks, meta, _ = old.prepare()
    initial = read(old.ROOT / "answers.json")
    if initial["inputs"] != digest(meta):
        raise ValueError("Changed controls")
    tasks = meta["tasks"]["result"]
    cache = Cache(False)
    keys = {mode: {} for mode in MODES}
    for key in meta["donors"]:
        i = int(key)
        original, frames = old.flank.observe(obs, i, "trail")
        identifier = api.request_key(cache.tag, original, frames, tasks)
        if initial["runs"]["result_trail"]["table"][key]["key"] != identifier:
            raise ValueError("True tail no longer matches original evidence")
        for mode, order in MODES.items():
            state, actual = present(obs, i, order)
            if state["messages"][0]["content"][: -len(order)] != original["messages"][0]["content"][:-5]:
                raise ValueError("Target text or images changed")
            keys[mode][key] = api.request_key(cache.tag, state, actual, tasks)
    if len(meta["donors"]) != 111:
        raise ValueError("Wrong number of basketball targets")
    lock = dict(
        inputs=digest(meta),
        source=meta["source"],
        original=digest(initial),
        groups=meta["groups"],
        tasks=tasks,
        keys=keys,
        protocol=file_digest(PROTOCOL),
        implementation=file_digest(__file__),
    )
    save(ROOT / "inputs.json", lock)
    return source, obs, banks, lock


def collect(obs, lock, measure):
    if measure:
        old.check_resource()
        old.verify_device()
    cache = Cache(measure)
    data = {}
    last = 0.0
    for mode, order in MODES.items():
        table = {}
        traces = []
        for key, expected in lock["keys"][mode].items():
            old.flank.check_time()
            if time.monotonic() - last > 6:
                old.check_resource()
                last = time.monotonic()
            state, images = present(obs, int(key), order)
            ans, stamp = api.call(cache, state, images, lock["tasks"])
            if stamp["key"] != expected:
                raise ValueError("Changed follow-up request")
            p = old.pilot.combine(ans, old.QUESTIONS["result"])["outcome"]
            old.eq.margin(p)
            table[key] = dict(p=p, key=stamp["key"])
            traces.append(stamp)
            if len(table) % 40 == 0:
                print(mode, len(table), cache.added, flush=True)
        data[mode] = dict(table=table, cost=trace_summary(traces))
    if cache.added > 444 or (not measure and cache.added):
        raise ValueError("Unexpected expense")
    answers = dict(inputs=digest(lock), runs=data)
    save(ROOT / "answers.json", answers)
    print("new", cache.added, flush=True)
    return answers


def select(obs, banks, lock, answers):
    old.check_resource()
    if answers["inputs"] != digest(lock) or set(answers["runs"]) != set(MODES):
        raise ValueError("Incomplete responses")
    cache = old.eq.p01_budget.previous()
    for previous in (old.eq.p01_budget.ROOT, old.eq.ROOT, old.ROOT):
        for tag, recipe in read(previous / "plans.json")["plans"].items():
            cache.setdefault(digest(recipe["cuts"]), [previous.name, tag])
    scores, plans, aliases, details = {}, {}, {}, {}
    for group, bank in banks.items():
        for mode, rec in answers["runs"].items():
            arm = group + "_" + mode
            scores[arm] = old.rescore(bank, lock["groups"][group], rec["table"])
            for k in old.eq.BUDGETS:
                recipe, diag = old.eq.choose(obs, scores[arm], k)
                tag = arm + "_" + str(k)
                h = digest(recipe["cuts"])
                if h in cache:
                    aliases[tag] = cache[h]
                else:
                    plans[tag] = recipe
                    cache[h] = [ROOT.name, tag]
                details[tag] = dict(signature=h, **diag)
    result = dict(answers=digest(answers), scores=scores, plans=plans, aliases=aliases, details=details)
    save(ROOT / "plans.json", result)
    print("new reels", len(plans), "reuse", len(aliases), flush=True)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "measure", "replay", "export"))
    cmd = parser.parse_args().action
    s, obs, bank, lock = prepare()
    if cmd != "prepare":
        answers = read(ROOT / "answers.json") if cmd == "export" else collect(obs, lock, cmd == "measure")
        grid = select(obs, bank, lock, answers)
        if cmd == "export" and grid["plans"]:
            old.eq.rev.export(s, grid["plans"], ROOT, workers=2)
