"""Guard3 with an outsider bound consisting of score and occurrence tag."""
from heapq import nlargest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from plans import BOTTOM, Scan

EMPTY_BOUND = (0, 0)


class PairGuard(Scan):
    def __init__(self, window, meter=None):
        super().__init__(window, meter)
        self.winners = (BOTTOM, BOTTOM, BOTTOM)
        self.cap = EMPTY_BOUND

    def update(self, outgoing, incoming):
        rows = self.rows
        first, second, third = self.winners
        upper = self.cap
        affected = False
        if outgoing is not None:
            for path in outgoing[0]:
                prior = rows[path]
                if prior is first or prior is second or prior is third:
                    affected = True
                score = prior[0] - outgoing[1]
                if score:
                    rows[path] = (score, prior[1], path)
                else:
                    del rows[path]
        if affected:
            surviving = []
            for winner in self.winners:
                if winner is not BOTTOM and (row := rows.get(winner[2])) is not None:
                    surviving.append(row)
            surviving.sort(reverse=True)
            first, second, third = (surviving + [BOTTOM] * 3)[:3]

        paths, contribution, end = incoming
        for index, path in enumerate(paths):
            prior = rows.get(path)
            row = (prior[0] + contribution if prior else contribution, end - index, path)
            rows[path] = row
            if row <= third:
                upper = max(upper, row[:2])
                continue
            if prior is not first and prior is not second and prior is not third:
                upper = max(upper, third[:2])
            if row > first:
                if prior is not first:
                    if prior is not second:
                        third = second
                    second = first
                first = row
            elif row > second:
                if prior is not second:
                    third = second
                second = row
            else:
                third = row

        represented = 3 if third is not BOTTOM else (2 if second is not BOTTOM else 1)
        if len(rows) == represented:
            upper = EMPTY_BOUND
        elif third[:2] <= upper:
            if self.meter is not None:
                self.meter["equal_checks"] += third[:2] == upper
                self.meter["full_scans"] += 1
                self.meter["full_scan_rows"] += len(rows)
            best = nlargest(4, rows.values())
            first, second, third = (best + [BOTTOM] * 3)[:3]
            upper = best[3][:2] if len(best) > 3 else EMPTY_BOUND
        self.winners = (first, second, third)
        self.cap = upper
        return tuple(row[2] for row in self.winners if row is not BOTTOM)
