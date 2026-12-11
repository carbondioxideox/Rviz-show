"""Reconstruct attempts, retaining the difference between matching and graph decisions."""

import math
import re
from collections import defaultdict

from core.model import Recording
from plugins.loop_closure.summary import Overview

PAIR = re.compile(r"\b(?:kf_)?pair=(\d+)\s*->\s*(\d+)")
FIELDS = re.compile(r"(\w+)=([^,\s]+)")
BATCH = re.compile(r"loop_candidates kf=(\d+) total=(\d+) entered=(\d+) accepted=(\d+)")
EDGE = {
    "append arbitrated loop edge": "pending",
    "loop edge promoted to active": "active",
    "loop edge suspended": "suspended",
    "loop edge quarantined": "quarantined",
    "loop edge restored as pending review": "restored",
}
DUP = "resolved_pair_duplicate_before_match"


def number(value):
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except (TypeError, ValueError):
        return None


def analyze(recording: Recording):
    frames = {f.id: f for f in recording.frames}
    events, batches, raw = [], {}, {}
    pending, decisions = defaultdict(list), defaultdict(list)
    grouped = {}
    overview = Overview()
    trial_lines = defaultdict(list)

    def complete(pair, phase, n, fields, accepted):
        old, new = pair
        lines = pending.pop(pair, [])
        lines.append(n)
        shifts, stages = [], {}
        heading = center_distance = None
        for idx in lines:
            entry = raw[idx]
            values = dict(FIELDS.findall(entry))
            if "apply adaptive fov target shift" in entry:
                shifts.append(int(values["detected_target_kf"]))
                heading = number(values.get("heading_diff_deg"))
                center_distance = number(values.get("center_distance_after_m"))
            if "loop_match pair=" in entry:
                stages[values["stage"]] = {
                    "score": number(values.get("score")),
                    "converged": values.get("converged") == "1",
                    "ms": number(values.get("time_ms")),
                }
        reason = fields.get("fail_reason", fields.get("reason", ""))
        score, _, gate = fields.get("score", fields.get("match_score", "")).partition(
            "/"
        )
        event = {
            "old": old,
            "new": new,
            "line": n,
            "phase": phase,
            "lines": lines,
            "shifts": shifts,
            "duplicates": 0,
            "heading": heading,
            "centerDistance": center_distance,
            "stages": stages,
            "reason": reason,
            "match": accepted,
            "status": "passed" if accepted else "rejected",
            "score": None if reason.startswith("ndt_") else number(score),
            "threshold": number(gate),
            "hit": fields.get("hit", fields.get("precheck_hits")),
            "history": [],
        }
        events.append(event)
        return event

    def read(n, line):
        overview.observe(n, line)
        saving = overview.saving
        raw[n] = line
        fields = dict(FIELDS.findall(line))
        m = PAIR.search(line)
        pair = (int(m[1]), int(m[2])) if m else None
        batch = BATCH.search(line)
        if batch:
            new, total, entered, accepted = map(int, batch.groups())
            batches[new] = {
                "total": total,
                "entered": entered,
                "accepted": accepted,
                "line": n,
            }
            # Some versions only print a subset of individual candidate summaries.
            # A recorded NDT attempt still exists. Never invent a per-pair reason.
            for key in list(pending):
                if key[1] == new and any(
                    "loop_match pair=" in raw[k] for k in pending[key]
                ):
                    partial = complete(
                        key, "online", n, {}, False if accepted == 0 else None
                    )
                    partial["status"] = "incomplete"
                    partial["reason"] = "missing_candidate_summary"
            for key in list(grouped):
                if key[1] == new:
                    grouped[key]["lines"].append(n)
                    del grouped[key]
        elif "apply adaptive fov target shift" in line:
            pending[int(fields["shifted_target_kf"]), int(fields["source_kf"])].append(
                n
            )
        elif "skip loop candidate before matching" in line and "target_kf" in fields:
            pending[int(fields["target_kf"]), int(fields["source_kf"])].append(n)
        elif pair and any(
            x in line for x in ("loop_match pair=", "loop_z pair=", "loop_pose pair=")
        ):
            pending[pair].append(n)
        elif pair and "candi pair=" in line:
            if fields.get("reason") == DUP:
                if pair in grouped:
                    grouped[pair]["duplicates"] += 1
                    grouped[pair]["lines"].append(n)
            else:
                grouped[pair] = complete(
                    pair, "online", n, fields, fields["result"] == "accept"
                )
        elif "[LoopCoverageAudit]" in line and re.search(
            r"\] (accepted|rejected) relation=", line
        ):
            old, new = int(fields["older_kf"]), int(fields["newer_kf"])
            # Rejection summaries can name the pre-FOV target. Follow the explicit shift.
            targets = [
                p[0]
                for p, ids in pending.items()
                if p[1] == new
                and any(
                    re.search(rf"\bdetected_target_kf={old}\b", raw[i]) for i in ids
                )
            ]
            target = int(
                fields.get(
                    "matched_target_kf", targets[0] if len(targets) == 1 else old
                )
            )
            phase = "save" if fields.get("mode") == "save_finalization" else "audit"
            complete((target, new), phase, n, fields, "] accepted " in line)
        elif "suppress overlapping loop candidate" in line:
            key = int(fields["target_kf"]), int(fields["source_kf"])
            decisions[key].append(
                {
                    "line": n,
                    "status": "suppressed",
                    "kept": int(fields["kept_target_kf"]),
                    "save": saving,
                }
            )
        elif pair and (
            "loop trial strong evaluation" in line
            or "loop_pending pair=" in line
            or "loop arbitration decision" in line
        ):
            trial_lines[pair].append(n)
        elif pair and "kf_pair=" in line:
            for token, state in EDGE.items():
                if token in line:
                    decisions[pair].append(
                        {
                            "line": n,
                            "status": state,
                            "reason": fields.get("reason"),
                            "save": saving,
                        }
                    )
                    break
        else:
            del raw[n]

    if recording.log:
        with recording.log.open(errors="replace") as stream:
            for n, line in enumerate(stream, 1):
                if any(
                    mark in line
                    for mark in (
                        "pair=",
                        "target_kf=",
                        "loop_candidates kf=",
                        "[LoopCoverageAudit]",
                        "map saving to ",
                        "optimize finished, loops:",
                        "ndt_max_fitness=",
                    )
                ):
                    read(n, line.rstrip())

    # Save audits may log an append and promotion before their final summary.
    passed = defaultdict(list)
    for e in events:
        if e["match"]:
            passed[e["old"], e["new"]].append(e)
    for pair in decisions.keys() | recording.edges.keys():
        if not passed[pair]:
            old, new = pair
            e = {
                "old": old,
                "new": new,
                "phase": "graph",
                "line": None,
                "lines": [],
                "shifts": [],
                "duplicates": 0,
                "heading": None,
                "stages": {},
                "reason": "",
                "match": None,
                "status": "unknown",
                "score": None,
                "threshold": None,
                "hit": None,
                "history": [],
            }
            events.append(e)
            passed[pair].append(e)
        for step in decisions[pair]:
            options = [
                e for e in passed[pair] if min(e["lines"] or [0]) <= step["line"]
            ]
            e = (options or passed[pair])[-1]
            e["history"].append(step)
            e["status"] = step["status"]
            e["lines"].append(step["line"])
        for n in trial_lines[pair]:
            matches = [e for e in passed[pair] if min(e["lines"] or [0]) <= n]
            (matches or passed[pair])[-1]["lines"].append(n)
        if pair in recording.edges:
            passed[pair][-1]["level"] = recording.edges[pair]
    for i, e in enumerate(events):
        e["id"] = i
        e["lines"].sort()
        a, b = frames.get(e["old"]), frames.get(e["new"])
        e["yaw"] = round(abs((a.yaw - b.yaw + 180) % 360 - 180), 3) if a and b else None
    return {
        "overview": overview.summarize(batches),
        "events": events,
        "batches": batches,
        "log": recording.log.name if recording.log else None,
    }, raw
