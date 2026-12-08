"""Picos de demanda consultables desde cualquier instante de la reproducción."""

from bisect import bisect_right
from operator import itemgetter

from bicentenario.model.algorithms.critical_pipes import CriticalPipe, classify_utilization
from bicentenario.model.ordering import natural_key


class PeakTimeline:
    def __init__(self, history):
        self._records = {}
        for frame in history:
            for pipe_id, state in frame.pipes.items():
                records = self._records.setdefault(pipe_id, [])
                if not records or state.demand_pct > records[-1][1]:
                    records.append((frame.step, state.demand_pct))

    def at(self, step):
        rows = []
        for pipe_id, records in self._records.items():
            index = bisect_right(records, step, key=itemgetter(0)) - 1
            if index >= 0:
                peak_step, demand = records[index]
                level = classify_utilization(demand)
                rows.append(CriticalPipe(pipe_id, demand, peak_step, level == "exceeded", level))
        rows.sort(key=lambda row: (-row.max_utilization_pct, natural_key(row.pipe_id)))
        return rows
