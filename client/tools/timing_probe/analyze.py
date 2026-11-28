"""Summarises TimingProbe.exe output files against the client's S-TIMER model (docs/client/SEMANTICS.md #13).

Usage: python -I client/tools/timing_probe/analyze.py <probe output>... [--markdown]
For each phase and source: the count, the mean and median interval (ms), the 1st and 99th percentiles, and the
events per second; for the sleeps, how long each Sleep(n) lasted. The model's figures are printed beside them.
"""

import argparse
import statistics
import sys

# The model (SEMANTICS.md #13): XP's clock interrupt is 64 Hz (15.625 ms) by default and 1024 Hz (0.9765625 ms) while
# a process holds timeBeginPeriod(1), as timeSetEvent does. The multimedia timer keeps its own 12 ms schedule;
# WM_TIMER fires on the first interrupt at or after its due time; Sleep(n) wakes on the first interrupt at or after n.
MODEL = {
    ("ttimer", "ttimer"): "15.625 (1 interrupt of 15.625 ms)",
    ("mm", "mm"): "12.000",
    ("client", "mm"): "12.000",
    ("client", "ttimer"): "12.695 (13 interrupts of 0.9765625 ms)",
    ("client", "sleep1"): "1 to 2 (0.977 to 1.953)",
    ("intro", "mm"): "12.000",
    ("intro", "sleep10"): "10 to 11 (10.742 typical: 11 interrupts)",
}


def percentile(values, fraction):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, round(fraction * (len(ordered) - 1))))]


def load(path):
    header = {}
    events = {}
    with open(path, encoding="ascii") as file:
        for line in file:
            if line.startswith("#"):
                key, _, value = line[2:].strip().partition(" ")
                header[key] = value
                continue
            phase, source, count = line.split()
            events.setdefault((phase, source), []).append(int(count))
    return header, events


def summarise(path, markdown):
    header, events = load(path)
    frequency = int(header["qpc_frequency"])
    to_ms = 1000.0 / frequency
    print(f"== {path}")
    for key, value in header.items():
        print(f"   {key}: {value}")
    rows = []
    for phase in ("ttimer", "mm", "client", "intro"):
        for source in ("mm", "ttimer"):
            counts = events.get((phase, source), [])
            if len(counts) < 3:
                continue
            gaps = [(b - a) * to_ms for a, b in zip(counts, counts[1:])]
            span_s = (counts[-1] - counts[0]) * to_ms / 1000.0
            rows.append((phase, source, len(counts), statistics.fmean(gaps), statistics.median(gaps),
                         percentile(gaps, 0.01), percentile(gaps, 0.99), (len(counts) - 1) / span_s,
                         MODEL.get((phase, source), "")))
        for sleep in ("sleep1", "sleep10"):
            begins = events.get((phase, sleep + "_begin"), [])
            ends = events.get((phase, sleep + "_end"), [])
            durations = [(e - b) * to_ms for b, e in zip(begins, ends)]
            if len(durations) < 3:
                continue
            rows.append((phase, sleep, len(durations), statistics.fmean(durations), statistics.median(durations),
                         percentile(durations, 0.01), percentile(durations, 0.99), None,
                         MODEL.get((phase, sleep), "")))
    if markdown:
        print("| phase | source | n | mean ms | median ms | p1 ms | p99 ms | per s | model (ms) |")
        print("|---|---|---:|---:|---:|---:|---:|---:|---|")
        for phase, source, n, mean, median, p1, p99, rate, model in rows:
            rate_text = f"{rate:.2f}" if rate else ""
            print(f"| {phase} | {source} | {n} | {mean:.4f} | {median:.4f} | {p1:.4f} | {p99:.4f} | {rate_text} | "
                  f"{model} |")
    else:
        for phase, source, n, mean, median, p1, p99, rate, model in rows:
            rate_text = f"{rate:8.2f}/s" if rate else " " * 10
            print(f"   {phase:7} {source:8} n={n:6} mean={mean:9.4f} median={median:9.4f} p1={p1:9.4f} "
                  f"p99={p99:9.4f} {rate_text}  model {model}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("files", nargs="+")
    parser.add_argument("--markdown", action="store_true")
    args = parser.parse_args()
    for path in args.files:
        summarise(path, args.markdown)
    return 0


if __name__ == "__main__":
    sys.exit(main())
