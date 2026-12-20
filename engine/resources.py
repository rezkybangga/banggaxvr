"""Admin-only, on-demand CPU sampling. Never read process arguments."""
import threading
import time

import psutil


def cpu_ticks():
    result = []
    for row in psutil.cpu_times(percpu=True):
        fields = row._asdict()
        total = sum(fields.get(k, 0) for k in (
            'user', 'nice', 'system', 'idle', 'iowait', 'irq', 'softirq', 'steal'))
        result.append((total, total - row.idle - fields.get('iowait', 0)))
    return result


def percent(value):
    return round(max(0, min(100, value)), 1)


def level(value):
    if value is None:
        return None
    return 'Tinggi' if value >= 80 else 'Standar' if value >= 50 else 'Normal'


class ResourceMonitor:
    def __init__(self):
        self.lock = threading.Lock()
        self.last = None
        self.cached = None

    def sample(self, engine):
        with self.lock:
            now = time.monotonic()
            if self.last and now - self.last[0] < 1:
                return self.cached
            ticks = cpu_ticks()
            count = len(ticks)
            previous = self.last
            ready = bool(previous and now - previous[0] < 8 and len(previous[1]) == count)
            cores = [None] * count
            cpu = None
            if ready:
                elapsed = now - previous[0]
                changes = [(a-c, b-d) for (a,b), (c,d) in zip(ticks, previous[1])]
                cores = [percent(100*b/a) if a > 0 else None for a,b in changes]
                total = sum(a for a,b in changes)
                if total > 0:
                    cpu = percent(100 * sum(b for a,b in changes) / total)

            processes = []
            times = {}
            used = 0
            complete = ready
            for camera, child in engine.ffmpeg_procs.copy().items():
                if child.poll() is not None:
                    continue
                usage = None
                try:
                    proc = psutil.Process(child.pid)
                    key = (child.pid, proc.create_time())
                    t = proc.cpu_times()
                    times[key] = t.user + t.system
                    if ready and key in previous[2]:
                        usage = 100 * (times[key] - previous[2][key]) / (elapsed * count)
                        used += max(0, usage)
                        usage = percent(usage)
                except psutil.Error:
                    pass
                if usage is None:
                    complete = False
                processes.append(dict(camera=camera, pid=child.pid, cpu=usage))

            memory = psutil.virtual_memory()
            self.last = (now, ticks, times)
            self.cached = dict(cpu=cpu, cores=cores, level=level(cpu),
                               ffmpeg=percent(used) if complete else None,
                               processes=processes, ram=memory.percent,
                               totalGiB=round(memory.total / 2**30, 1),
                               usedGiB=round((memory.total-memory.available) / 2**30, 1))
            return self.cached


monitor = ResourceMonitor()
