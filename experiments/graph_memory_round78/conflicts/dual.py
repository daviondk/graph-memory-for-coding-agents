"""Conflicts and nearest feasible pin selections for a finite set of withdrawal witnesses."""


def bits(mask):
    while mask:
        bit = mask & -mask
        yield bit
        mask ^= bit


def order(mask):
    return mask.bit_count(), mask


def minimal(masks):
    result = []
    for mask in sorted(set(masks), key=order):
        if not any((old & mask) == old for old in result):
            result.append(mask)
    return result


def build_index(base, witnesses):
    """Project to selected axes; dominated witness traces impose no extra constraint."""
    traces = minimal(base & removed for removed in witnesses)
    if not traces:
        raise ValueError("At least one affordable witness is required")
    cores = [0]
    for trace in traces:
        # Either an old transversal hits this edge, or it needs one new element.
        candidates = set()
        for core in cores:
            if core & trace:
                candidates.add(core)
            else:
                candidates.update(core | bit for bit in bits(trace))
        cores = minimal(candidates)
    return traces, cores


def diagnose(pins, traces, cores):
    conflicts = [core for core in cores if (pins & core) == core]
    # One world suffices. For its trace E, exactly E & pins must be released.
    release = min((pins & trace for trace in traces), key=order)
    return conflicts, release
