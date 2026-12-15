"""Reconstruct attempts, retaining the difference between matching and graph decisions."""

import math
import re
from collections import defaultdict

from core.model import Recording
from plugins.loop_closure.summary import Overview

PAIR = re.compile(r"\b(?:kf_)?pair=(\d+)\s*->\s*(\d+)")
FIELDS = re.compile(r"(\w+)=([^,\s]+)")
BATCH = re.compile(r"loop_candidates kf=(\d+) total=(\d+) entered=(\d+) accepted=(\d+)")
TRACE = re.compile(r"\blc0529 (search|budget|match) ")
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
    searches = {}
    budgets = {}

    def matching_metrics(fields, stages):
        metrics = {}
        hits, _, total = fields.get("hit", fields.get("precheck_hits", "")).partition("/")
        if number(hits) is not None and (number(total) or 0) > 0:
            metrics["precheck"] = number(fields.get("pre", fields.get("precheck_overlap_ratio")))
        if any(key in stages for key in ("surfel", "normal_gated_surfel", "normal_gated_fast_gicp")):
            for key, name in (("ov", "overlap"), ("pr", "precision"), ("p95", "p95")):
                value = number(fields.get(key))
                if value is not None:
                    metrics[name] = value
        return metrics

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
            if "loop_match pair=" in entry and "stage" in values:
                details = {
                    key: value for key in ("valid", "dot", "rmse", "p95", "src", "tgt")
                    if (value := number(values.get(key))) is not None
                }
                stages[values["stage"]] = {
                    "score": number(values.get("score")),
                    "converged": None if "converged" not in values else values["converged"] == "1",
                    "ms": number(values.get("time_ms")),
                    "metrics": details,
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
            "matchingMetrics": matching_metrics(fields, stages),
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
        trace = TRACE.search(line)
        if trace and fields.get("source_kf", "").isdigit():
            new = int(fields["source_kf"])
            kind = trace[1]
            if kind == "search":
                keep = re.search(r"\bids=([0-9,]*)", line)
                pool = re.search(r"\bpool=([0-9,]*)", line)
                searches[new] = {
                    "line": n,
                    "status": fields.get("status", ""),
                    "reason": fields.get("reason", ""),
                    "eligible": number(fields.get("eligible")),
                    "kept": number(fields.get("kept")),
                    "ids": [int(v) for v in keep[1].split(",") if v] if keep else [],
                    "pool": [int(v) for v in pool[1].split(",") if v] if pool else [],
                }
            elif kind == "budget":
                index = number(fields.get("stop_at_index"))
                if index is not None:
                    budgets[new] = (index, fields.get("reason", ""), n)
            elif fields.get("target", "").isdigit():
                key = int(fields["target"]), new
                result = fields.get("result")
                reason = fields.get("reason", "")
                if reason == DUP:
                    if key in grouped:
                        grouped[key]["duplicates"] += 1
                        grouped[key]["lines"].append(n)
                    return
                entered = fields.get("entered") == "1"
                score = number(fields.get("score")) if entered else None
                event = complete(key, "online", n, {"reason": reason}, {
                    "accept": True, "reject": False
                }.get(result) if entered else None)
                event["entered"] = entered
                event["score"] = score
                event["threshold"] = number(fields.get("threshold")) if score is not None else None
                heading = number(fields.get("fov_deg"))
                if heading is not None and 0 <= heading <= 180:
                    event["heading"] = heading
                event["onlineYaw"] = number(fields.get("yaw_deg"))
                event["distance"] = number(fields.get("xy_m"))
                event["heightDifference"] = number(fields.get("dz_m"))
                event["traced"] = True
                if new in searches:
                    event["lines"].append(searches[new]["line"])
                if not entered:
                    event["status"] = "precheck" if result == "reject" else "unattempted"
                    index = number(fields.get("index"))
                    if result == "unresolved" and new in budgets and index is not None and index >= budgets[new][0]:
                        _, event["reason"], budget_line = budgets[new]
                        event["lines"].append(budget_line)
                elif result not in ("accept", "reject"):
                    event["status"] = "incomplete"
                grouped[key] = event
        elif batch:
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
                    if not grouped[pair].get("traced"):
                        grouped[pair]["duplicates"] += 1
                    grouped[pair]["lines"].append(n)
            elif pair in grouped and grouped[pair].get("traced"):
                event = grouped[pair]
                event["lines"].append(n)
                event["hit"] = fields.get("hit")
                event["matchingMetrics"].update(matching_metrics(fields, event["stages"]))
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
                        "lc0529 search ",
                        "lc0529 budget ",
                        "lc0529 match ",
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
        e.pop("traced", None)
        e["id"] = i
        e["lines"].sort()
        a, b = frames.get(e["old"]), frames.get(e["new"])
        e["yaw"] = round(abs((a.yaw - b.yaw + 180) % 360 - 180), 3) if a and b else None
    return {
        "overview": overview.summarize(batches),
        "events": events,
        "batches": batches,
        "searches": searches,
        "log": recording.log.name if recording.log else None,
    }, raw
