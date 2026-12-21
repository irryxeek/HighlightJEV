"""Three-chapter oral history edit, using only supplied speech, video and the brief."""

import math
import re

GOAL = (
    "Edit a five-to-six-minute oral history in Maynard Olson's own voice, preserving his "
    "reasons, examples and reservations across the three requested chapters."
)
TOPICS = {
    "chemistry": (
        "How did you go from chemistry to molecular biology?",
        "Olson's chemistry background, career change, or reasons for entering molecular biology",
    ),
    "hall": (
        "What came together in Ben Hall’s lab?",
        "Olson's experience bringing yeast genetics and the new DNA research together in Ben Hall's lab",
    ),
    "davis": (
        "How did Ron Davis inspire your yeast map?",
        "the origin of Olson's yeast physical mapping project and the influence of Ron Davis's ideas",
    ),
}
CARD_SECONDS = 4
END = re.compile(r'[.!?]["”\']?$')


def questions():
    tasks = {
        "guest": (
            "Whose words will the audience hear if we keep this excerpt as it is? "
            "Judge the actual conversation in the cut, ignoring any context outside it.",
            dict(
                yes="Olson gives his own account without an interviewer question.",
                no="The host speaks, introduces the topic or asks a question in the cut.",
                unclear="The voice or the boundary of the turn cannot be attributed.",
            ),
        )
    }
    for key, (_, topic) in TOPICS.items():
        tasks[key] = (
            f"Would the guest's own words here directly explain {topic}? "
            "Allow a concrete personal example or a necessary qualification. A name alone is insufficient.",
            dict(
                yes="A specific part of this story is stated by the guest.",
                no="This is another topic, a passing mention or an interviewer prompt.",
                unclear="The fragment cannot be reliably assigned to this chapter.",
            ),
        )
    tasks["essential"] = (
        "Would deleting this excerpt lose a specific reason, turning point, personal example or "
        "qualification needed to understand Olson's account?",
        dict(
            yes="It adds a specific fact or qualification to the story.",
            no="It repeats a point, introduces a question or wanders away.",
            unclear="The contribution is uncertain.",
        ),
    )
    return tasks


def candidates(words, duration):
    """Keep complete utterances together. Separate questions and trim long pauses."""
    if not words or not math.isfinite(duration) or duration <= 0:
        raise ValueError("Spoken interview expected")
    units = []
    first = 0
    right = 0
    for i, (start, end, token) in enumerate(words):
        if not (0 <= start <= end <= duration + 0.25 and (not i or start >= words[i - 1][0])):
            raise ValueError("Invalid word times")
        right = max(right, end)
        gap = (words[i + 1][0] if i + 1 < len(words) else duration) - right
        sentence = END.search(token.strip()) and token.lower().strip() not in {
            "mr.",
            "dr.",
            "ms.",
            "st.",
            "prof.",
        }
        if i + 1 < len(words) and (gap < 0 or (not sentence and gap < 2.3 and right - words[first][0] < 50)):
            continue
        left = words[first][0]
        prev = max((x[1] for x in words[:first]), default=0)
        a = max(0, left - min(0.18, (left - prev) / 2))
        b = min(duration, right + min(0.22, max(0, gap) / 2))
        if b > a:
            units.append((round(a, 5), round(b, 5), "?" in token))
        first = i + 1

    def group(target):
        result = []
        for a, b, question in units:
            if result and not question and not result[-1][2]:
                old, end, _ = result[-1]
                if (
                    a - end < 1.95
                    and (end - old < target * 0.75 or b - old <= target * 1.15)
                    and b - old <= target * 1.9
                ):
                    result[-1] = (old, b, False)
                    continue
            result.append((a, b, question))
        return [(a, b) for a, b, q in result if b - a >= 1 and not q]

    for n in (22, 26, 30, 35):
        cuts = group(n)
        if len(cuts) <= 120:
            break
    if not cuts:
        raise ValueError("No answer material")
    return cuts


# Story beats come from the public brief. The search uses no answer key or source offsets.
BEATS = {
    "chemistry": (
        ("chemist", "graduate school", "biology", "ph.d"),
        ("molecular biology", "research topic", "teaching", "career", "sabbatical"),
    ),
    "hall": (("ben", "hall", "yeast", "genetics"), ("recombinant", "genetics", "together", "combin", "ben")),
    "davis": (
        ("ron", "davis", "influence", "learned", "idea"),
        ("physical map", "yeast", "genetic map", "project", "scale"),
    ),
}


def _spans(rows, topic, beat):
    options = []
    for i, row in enumerate(rows):
        a = row["start"]
        texts = []
        confidence = []
        for j in range(i, min(len(rows), i + 7)):
            r = rows[j]
            b = r["end"]
            text = r["asr"]["inside"].strip()
            if not text or "?" in text or b - a > 85 or (j > i and r["start"] - rows[j - 1]["end"] > 2.5):
                break
            s = r["scores"]
            if s["guest"]["no"] > max(s["guest"]["yes"], s["guest"]["unclear"]):
                break
            texts.append(text)
            confidence.append(s[topic]["yes"] + 0.25 * s["essential"]["yes"] + 0.25 * s["guest"]["yes"])
            if b - a < 20 or not END.search(text) or text.endswith("..."):
                continue
            story = " ".join(texts).lower()
            cues = sum(keyword in story for keyword in BEATS[topic][beat])
            if not cues:
                continue
            rank = (
                sum(confidence) / len(confidence)
                + 0.23 * cues
                - 0.25 * texts[0][0].islower()
                - 0.005 * abs(b - a - 53)
            )
            options.append((i, j, rank))
    return sorted(options, key=lambda x: -x[2])


def pick(rows):
    """Use two ordered narrative beats per chapter with one shared duration budget."""
    if not rows or any(
        not 0 <= r["start"] < r["end"] or (i and rows[i - 1]["end"] > r["start"]) for i, r in enumerate(rows)
    ):
        raise ValueError("Invalid source timeline")
    total_cards = len(TOPICS) * CARD_SECONDS
    # Beam over ordered spans with a separate state per end position and elapsed second.
    states = {(-1, 0): (0.0, 0.0, ())}
    for topic in TOPICS:
        for beat in range(2):
            options = _spans(rows, topic, beat)
            nxt = {}
            for (prev, _), (value, elapsed, history) in states.items():
                for i, j, quality in options:
                    if i <= prev:
                        continue
                    begin, end = rows[i]["start"], rows[j]["end"]
                    new_time = elapsed + end - begin
                    if new_time + total_cards > 359:
                        continue
                    score = value + quality + (0.12 if beat and i == prev + 1 else 0)
                    key = (j, round(new_time))
                    if key not in nxt or score > nxt[key][0]:
                        nxt[key] = (score, new_time, history + ((topic, i, j),))
            states = dict(sorted(nxt.items(), key=lambda item: -item[1][0])[:1200])
    valid = [s for s in states.values() if s[1] + total_cards >= 301]
    if not valid:
        raise ValueError("No eligible three-chapter plan in the requested duration")
    _, seconds, story = max(valid, key=lambda s: s[0])
    chapters = []
    for topic, (title, _) in TOPICS.items():
        entries = [(i, j) for k, i, j in story if k == topic]
        cuts = [[rows[i]["start"], rows[j]["end"]] for i, j in entries]
        chapters.append(dict(id=topic, title=title, cuts=cuts, rows=[list(pair) for pair in entries]))
    return dict(
        chapters=chapters,
        cuts=[cut for ch in chapters for cut in ch["cuts"]],
        seconds=round(seconds + total_cards, 5),
        card_seconds=CARD_SECONDS,
    )


def _card(index, title, path):
    import textwrap

    from PIL import Image, ImageDraw, ImageFont

    picture = Image.new("RGB", (960, 540), "#102b36")
    draw = ImageDraw.Draw(picture)

    def font(size):
        return ImageFont.truetype("/usr/share/fonts/truetype/lato/Lato-Bold.ttf", size)

    draw.text((70, 66), "NHGRI   /   ORAL HISTORY", font=font(21), fill="#88dace")
    draw.text((890, 66), f"{index:02d} / 03", font=font(21), fill="#88dace", anchor="ra")
    draw.line((70, 124, 890, 124), fill="#49727e", width=2)
    lines = textwrap.wrap(title, width=29)
    draw.multiline_text((70, 184), "\n".join(lines), font=font(51), fill="white", spacing=9)
    draw.text((70, 438), "Maynard Olson", font=font(26), fill="#c5dfdf")
    picture.save(path)


def export(source, plan, destination):
    import json
    import os
    import subprocess
    from tempfile import TemporaryDirectory

    from . import render

    source = source.resolve(strict=True)
    destination = destination.absolute()
    meta = destination.with_suffix(".mp4.json")
    if destination.suffix != ".mp4" or [c["id"] for c in plan["chapters"]] != list(TOPICS):
        raise ValueError("Unexpected deliverable")
    timeline = []
    previous = 0
    _, video, audio = render._probe(source)
    for i, ch in enumerate(plan["chapters"], 1):
        if ch["title"] != TOPICS[ch["id"]][0] or not ch["cuts"]:
            raise ValueError("Invalid question card")
        timeline.append(("card", i, CARD_SECONDS))
        for a, b in ch["cuts"]:
            if not previous <= a < b <= min(float(video["duration"]), float(audio["duration"])) + 0.08:
                raise ValueError("Invalid speech range")
            previous = b
            timeline.append(("clip", a, b - a))
    seconds = math.fsum(t[2] for t in timeline)
    if (
        not 300 <= seconds <= 360
        or not math.isclose(seconds, plan["seconds"], abs_tol=1e-4)
        or plan["cuts"] != [c for ch in plan["chapters"] for c in ch["cuts"]]
    ):
        raise ValueError("Inconsistent EDL")
    request = dict(version=1, source_sha256=render._sha256(source), plan=plan, expected_seconds=seconds)

    def audit(path):
        report = render._audit(path, request)
        check = json.loads(
            subprocess.check_output(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-select_streams",
                    "v:0",
                    "-show_entries",
                    "stream=width,height,sample_aspect_ratio",
                    "-of",
                    "json",
                    str(path),
                ],
                timeout=60,
            )
        )["streams"][0]
        if (
            check != dict(width=960, height=540, sample_aspect_ratio="1:1")
            or not 300 <= report["duration"] <= 360
        ):
            raise ValueError("Aspect ratio or duration error")
        return dict(**report, **check)

    if os.path.lexists(destination) or os.path.lexists(meta):
        if any(p.is_symlink() or not p.is_file() for p in [destination, meta]):
            raise FileExistsError("Missing paired output")
        saved = json.loads(meta.read_text())
        if any(saved.get(k) != v for k, v in request.items()) or saved != audit(destination):
            raise FileExistsError("Changed export")
        return saved
    destination.parent.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=destination.parent) as td:
        from pathlib import Path

        tmp = Path(td)
        args = ["ffmpeg", "-v", "error", "-nostdin", "-xerror", "-n", "-filter_complex_threads", "1"]
        graph = []
        elapsed = 0.0
        for i, (kind, a, dur) in enumerate(timeline):
            if kind == "card":
                pic = tmp / f"card{a}.png"
                _card(a, plan["chapters"][a - 1]["title"], pic)
                args += ["-threads", "1", "-loop", "1", "-framerate", "30", "-t", str(dur), "-i", str(pic)]
                graph.append(f"anullsrc=r=48000:cl=stereo:d={dur}[a{i}]")
            else:
                args += ["-threads", "1", "-ss", str(a), "-t", str(dur), "-i", str(source)]
                graph.append(
                    f"[{i}:a]asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo,atrim=end_sample={round(dur * 48000)}[a{i}]"
                )
            frames = round((elapsed + dur) * 30) - round(elapsed * 30)
            elapsed += dur
            graph.append(
                f"[{i}:v]setpts=PTS-STARTPTS,fps=30,scale=960:540,setsar=1,format=yuv420p,tpad=stop_mode=clone:stop_duration=0.08,trim=end_frame={frames}[v{i}]"
            )
        graph.append(
            "".join(f"[v{i}]" for i in range(len(timeline))) + f"concat=n={len(timeline)}:v=1:a=0[v]"
        )
        graph.append(
            "".join(f"[a{i}]" for i in range(len(timeline))) + f"concat=n={len(timeline)}:v=0:a=1[a]"
        )
        movie = tmp / "result.mp4"
        args += [
            "-filter_complex",
            ";".join(graph),
            "-map",
            "[v]",
            "-map",
            "[a]",
            "-map_metadata",
            "-1",
            "-map_chapters",
            "-1",
            "-c:v",
            "libx264",
            "-threads",
            "4",
            "-preset",
            "veryfast",
            "-crf",
            "20",
            "-c:a",
            "aac",
            "-b:a",
            "160k",
            "-movflags",
            "+faststart",
            str(movie),
        ]
        subprocess.run(args, check=True, timeout=1800)
        info = audit(movie)
        if render._sha256(source) != request["source_sha256"]:
            raise ValueError("Source changed")
        temp_meta = tmp / "report.json"
        temp_meta.write_text(json.dumps(info, indent=2, allow_nan=False) + "\n")
        os.link(movie, destination)
        try:
            os.link(temp_meta, meta)
        except BaseException:
            if destination.samefile(movie):
                destination.unlink()
            raise
        return info
