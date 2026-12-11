"""Summarize complete batch evidence independently of per-pair details."""

import re
from collections import Counter


class Overview:
    def __init__(self):
        self.saving = False
        self.before = None
        self.after = None
        self.ndt_limit = None
        self.reasons = {}
        self.duplicates = set()

    def observe(self, n, line):
        if "mode=save_finalization" in line or "map saving to " in line:
            self.saving = True
        m = re.search(
            r"optimize finished, loops: (\d+), accepted: (\d+), active: (\d+)", line
        )
        if m:
            sample = {"line": n, "active": int(m[3]), "edges": int(m[1])}
            if self.saving:
                self.after = sample
            else:
                self.before = sample
        m = re.search(r"ndt_max_fitness=([0-9]+(?:\.[0-9]+)?)\b", line)
        if m:
            self.ndt_limit = float(m[1])
        m = re.search(r"loop_candidates kf=(\d+) result_counts=(.*)", line)
        if m:
            k = int(m[1])
            if k in self.reasons:
                self.duplicates.add(k)
            self.reasons[k] = Counter(
                {r: int(count) for r, count in re.findall(r"(\w+):(\d+)", m[2])}
            )

    def summarize(self, batches):
        counts = Counter()
        verified = 0
        for k, b in batches.items():
            if k not in self.reasons or k in self.duplicates:
                continue
            tally = self.reasons[k].copy()
            dup = tally.pop("resolved_pair_duplicate_before_match", 0)
            if (
                dup != b["total"] - b["entered"]
                or sum(tally.values()) != b["entered"] - b["accepted"]
            ):
                continue
            counts.update(tally)
            verified += 1
        return {
            "online": self.before,
            "save": self.after,
            "ndtLimit": self.ndt_limit,
            "counts": dict(counts.most_common()),
            "verified": verified,
        }
