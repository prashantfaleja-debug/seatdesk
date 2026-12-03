def merge_sorted(a, b, key=lambda x: x):
    """Merge two lists pre-sorted by key into one sorted list, preferring a on ties."""
    result = []
    i = 0
    j = 0
    while i < len(a) and j < len(b):
        if key(a[i]) <= key(b[j]):
            result.append(a[i])
            i += 1
        else:
            result.append(b[j])
            j += 1
    while i < len(a):
        result.append(a[i])
        i += 1
    while j < len(b):
        result.append(b[j])
        j += 1
    return result


def second_highest_fare(fares):
    """Return the second-largest distinct value in fares in one pass, or None."""
    highest = None
    second = None
    for fare in fares:
        if highest is None or fare > highest:
            if highest is not None and fare != highest:
                second = highest
            highest = fare
        elif fare != highest and (second is None or fare > second):
            second = fare
    return second


def duplicate_bookings(bookings):
    """Return sorted (passenger_id, trip_id) pairs occurring more than once."""
    counts = {}
    for booking in bookings:
        pair = (booking["passenger_id"], booking["trip_id"])
        counts[pair] = counts.get(pair, 0) + 1
    return sorted(pair for pair, count in counts.items() if count > 1)


def pairs_for_budget_nested(fares, budget):
    """Return (pairs, comparisons) for index pairs i < j summing to budget."""
    pairs = []
    comparisons = 0
    n = len(fares)
    for i in range(n):
        for j in range(i + 1, n):
            comparisons += 1
            if fares[i] + fares[j] == budget:
                pairs.append((i, j))
    return pairs, comparisons


def pairs_for_budget_hashed(fares, budget):
    """Return (pairs, lookups) for index pairs i < j summing to budget via hash map."""
    seen = {}
    pairs = []
    lookups = 0
    for j, fare in enumerate(fares):
        lookups += 1
        complement = budget - fare
        if complement in seen:
            for i in seen[complement]:
                pairs.append((i, j))
        seen.setdefault(fare, []).append(j)
    pairs.sort()
    return pairs, lookups


def cosine_similarity(a, b):
    """Compute cosine similarity between two vectors, returning 0.0 on zero magnitude."""
    dot = sum(x * y for x, y in zip(a, b))
    mag_a = sum(x * x for x in a) ** 0.5
    mag_b = sum(y * y for y in b) ** 0.5
    if mag_a == 0.0 or mag_b == 0.0:
        return 0.0
    return dot / (mag_a * mag_b)
