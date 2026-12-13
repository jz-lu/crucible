"""Worker stability rule shared by Crucible's publisher and website receiver.

Each of five processes times the same three operations over twenty fresh
exchanges. Worker positions are paired across operations within a setting.
Never sort two operations independently when comparing the same workers.
"""
OPERATIONS = ("keygen", "encapsulate", "decapsulate")


def standard_workers(evidence):
    """Identify the process layout on which this diagnostic is defined."""
    if not isinstance(evidence, dict) or evidence.get("status") != "measured":
        return False
    profile = evidence.get("profile")
    sampling = profile.get("sampling") if isinstance(profile, dict) else None
    return (isinstance(sampling, dict) and sampling.get("workers") == 5
            and sampling.get("trials") == 20)


def timing_issues(computation):
    """Return repeatability concerns. Malformed standard evidence is an error."""
    if not isinstance(computation, dict):
        raise ValueError("Missing timing evidence")
    times = {}
    unresolved = []
    for op in OPERATIONS:
        item = computation.get(op)
        if (not isinstance(item, dict) or item.get("complete") is not True
                or not isinstance(item.get("duration_ns"), dict)
                or any(x != 100 for x in (item["duration_ns"].get("n"), item.get("recorded"), item.get("planned")))):
            raise ValueError("Expected 100 measured calls per operation")
        workers = item.get("worker_medians_ns")
        if (not isinstance(workers, list) or len(workers) != 5
                or any(type(x) not in (int, float) or not 0 <= x <= 2**53 - 1
                       for x in [*workers, item["duration_ns"].get("median")])):
            raise ValueError("Expected five finite worker medians and a finite pooled median")
        pooled = item["duration_ns"]["median"]
        # The 50th and 51st order statistics together bracket a median
        # between the smallest and largest medians of equal-size groups.
        if not min(workers) <= pooled <= max(workers):
            raise ValueError("Pooled median is outside the range of worker medians")
        if 0 in workers or pooled == 0:
            unresolved.append(f"The timer did not resolve a positive median for {op}.")
        times[op] = workers
    if unresolved:
        return unresolved

    # A large slowdown in the same process across operations suggests a
    # change of conditions. Do not let a single variable-cost call trigger it.
    pairs = []
    for slow in range(5):
        for fast in range(5):
            affected = [op for op, values in times.items() if values[slow] >= 2 * values[fast]]
            if len(affected) >= 2:
                pairs.append((slow, fast, affected))
    issues = []
    if pairs:
        slow, fast, affected = max(pairs, key=lambda pair: len(pair[2]))
        issues.append(f"Worker {slow + 1} took at least twice as long as worker {fast + 1} "
                      f"for {', '.join(affected)}.")
    # Also catch a sustained shift confined to a single operation. Discarding
    # the two extremes here is diagnostic only. All 100 samples stay in the plot.
    for op, values in times.items():
        ordered = sorted(values)
        if ordered[3] >= 2 * ordered[1]:
            issues.append(f"Two workers took at least twice as long as two others for {op}.")
    return issues
