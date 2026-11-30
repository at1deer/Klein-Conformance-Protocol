#!/usr/bin/env python3
"""TAE-009: local reversible placement and independent DMF-like simulation.

Standard library only. No physical device, reagent, or physical actuator model.
"""
from __future__ import annotations

import argparse
from collections import Counter, deque
from hashlib import sha256
from itertools import combinations
import json
import random
from time import perf_counter


def place(n, starts, allowable, gap, work):
    """Minimize monotone path transport cost with a minimum destination gap."""
    row = [None] * n
    for j in allowable:
        row[j] = (abs(starts[0] - j), (j,))
        work["finite_dp_cells"] += 1
    for x in starts[1:]:
        next_row = [None] * n
        prefix = None
        for j in range(n):
            work["dp_prefix_positions"] += 1
            if j >= gap and row[j - gap] is not None:
                candidate = row[j - gap]
                prefix = candidate if prefix is None else min(prefix, candidate)
            if j in allowable and prefix is not None:
                next_row[j] = (prefix[0] + abs(x - j), prefix[1] + (j,))
                work["finite_dp_cells"] += 1
        row = next_row
    return min((v for v in row if v is not None), default=None)


def best_cover(n, starts, basins, k, gap, work):
    """A fixed program budget: optimize over the unions (no claim of efficient union search)."""
    best = None
    for m in range(1, min(k, len(basins)) + 1):
        for names in combinations(sorted(basins), m):
            work["candidate_unions"] += 1
            allowed = set().union(*(basins[p] for p in names))
            result = place(n, starts, allowed, gap, work)
            if result is not None:
                candidate = (result[0], m, names, result[1])
                best = candidate if best is None else min(best, candidate)
    return best


def shortest_word(n, starts, goal):
    """Construct a shortest witness by descending transport distance; record every edge."""
    word = []
    state = set(starts)
    while tuple(sorted(state)) != goal:
        old = sum(abs(s - t) for s, t in zip(sorted(state), goal))
        for e in range(n - 1):
            if (e in state) == (e + 1 in state):
                continue
            new = state ^ {e, e + 1}
            if sum(abs(s - t) for s, t in zip(sorted(new), goal)) == old - 1:
                word.append(e)
                state = new
                break
        else:
            raise AssertionError("no decreasing local move")
    return tuple(word)


def oracle_graph(n, starts):
    """Independent unweighted BFS on bitboard states; no transport formula or DP."""
    b = sum(1 << j for j in starts)
    distances = {b: 0}
    queue = deque([b])
    while queue:
        s = queue.popleft()
        for e in range(n - 1):
            if ((s >> e) ^ (s >> (e + 1))) & 1:
                t = s ^ (3 << e)
                if t not in distances:
                    distances[t] = distances[s] + 1
                    queue.append(t)
    return distances


def oracle_cover(graph, n, basins, budget, gap):
    """Compare feasible unions from individual positions, not DP or prefix constraints."""
    best = None
    masks = []
    for p in basins:
        masks.append(sum(1 << s for s in basins[p]))
    for s, cost in graph.items():
        if best is not None and cost >= best:
            continue
        if any(s & (s >> d) for d in range(1, gap)):
            continue
        for k in range(1, min(len(masks), budget) + 1):
            for pieces in combinations(masks, k):
                union = 0
                for mask in pieces:
                    union |= mask
                if s & union == s:
                    best = cost
                    break
            if best == cost:
                break
    return best


def oracle_demo(graph, n, nominal_basins, shifts, require_examiner):
    """Independent demo optimization directly evaluating operational requirements.

    Enumerate graph configurations; no derived robust basins or destination gap.
    The private observation table must admit one common recovery command per site.
    """
    best = None
    checks = 0
    for configuration, distance in graph.items():
        observed = [j for j in range(n) if configuration & (1 << j)]
        for basin in nominal_basins.values():
            checks += 1
            needs = {}
            feasible = True
            for prepared in observed:
                for shift in shifts:
                    actual = prepared + shift
                    if actual not in basin:
                        feasible = False
                        break
                    if require_examiner:
                        commands = {
                            step for step in (-1, 0, 1)
                            if actual + step in basin and actual + step == prepared
                        }
                        needs[actual] = needs.get(actual, {-1, 0, 1}) & commands
                        if not needs[actual]:
                            feasible = False
                            break
                if not feasible:
                    break
            if feasible:
                best = distance if best is None else min(best, distance)
    return best, checks


def launch(n, starts, word):
    """Direct replay via a permutation of the entire material domain."""
    cells = list(range(n))
    for edge in word:
        cells[edge], cells[edge + 1] = cells[edge + 1], cells[edge]
    destination = {identity: index for index, identity in enumerate(cells)}
    return [destination[identity] for identity in starts]


def trials(n, identity_to_site, policies, nominal_basins, shifts, examine):
    """Independent scenario evaluation: run positions and enumerate information sets."""
    events = []
    for token, (site, command) in enumerate(zip(identity_to_site, policies)):
        for shift in shifts:
            actual = site + shift
            accepted = actual in nominal_basins[command] and 0 <= actual < n
            events.append({
                "initial_identity": token,
                "prepared_site": site,
                "program": command,
                "fault_shift_sites": shift,
                "observed_site": actual if 0 <= actual < n else None,
                "accepted": accepted,
            })
    buckets = {}
    for e in events:
        if e["accepted"]:
            site = e["observed_site"]
            buckets.setdefault(site, set()).add(e["prepared_site"] - site)
    ambiguous = sorted(site for site, opts in buckets.items() if len(opts) > 1)
    controller = {
        site: next(iter(opts)) for site, opts in sorted(buckets.items()) if len(opts) == 1
    }
    passed = [e for e in events if e["accepted"]]
    recovered = sum(
        e["observed_site"] in controller
        and e["observed_site"] + controller[e["observed_site"]] == e["prepared_site"]
        for e in passed
    )
    for e in events:
        e["examiner_action"] = (
            controller.get(e["observed_site"]) if examine and e["accepted"] else None
        )
    return {
        "trials": len(events),
        "primary_accepts": len(passed),
        "probe_recoverable_successful_trials": recovered,
        "ambiguous_examiner_sites": ambiguous,
        "protected_identity_count": len(set(e["initial_identity"] for e in events)),
        "fixed_fault_accepted_distinct_sites": {
            str(d): len({e["observed_site"] for e in passed if e["fault_shift_sites"] == d})
            for d in shifts
        },
        "independent_correction_guaranteed": examine and len(events) == recovered,
        "examiner_table": {str(s): a for s, a in controller.items()} if examine else None,
        "events": events,
    }


def check_cases():
    exact = 0
    rng = random.Random(9)
    for n in range(1, 7):
        for source in range(1, 1 << n):
            starts = tuple(j for j in range(n) if source & (1 << j))
            graph = oracle_graph(n, starts)
            for target in range(1 << n):
                basins = {"T": {j for j in range(n) if target & (1 << j)}}
                result = best_cover(n, starts, basins, 1, 1, Counter())
                assert oracle_cover(graph, n, basins, 1, 1) == (
                    result[0] if result else None
                )
                if result:
                    word = shortest_word(n, starts, result[3])
                    assert len(word) == result[0] and tuple(launch(n, starts, word)) == result[3]
                exact += 1
    for _ in range(300):
        n = rng.randint(2, 9)
        starts = tuple(sorted(rng.sample(range(n), rng.randint(1, n))))
        basins = {
            str(k): {j for j in range(n) if rng.randrange(2)}
            for k in range(rng.randint(1, 4))
        }
        gap = rng.randint(1, 4)
        k = rng.randint(0, 3)
        result = best_cover(n, starts, basins, k, gap, Counter())
        assert oracle_cover(oracle_graph(n, starts), n, basins, k, gap) == (
            result[0] if result else None
        )
        if result:
            word = shortest_word(n, starts, result[3])
            assert len(word) == result[0] and tuple(launch(n, starts, word)) == result[3]
    return {"exhaustive_single_basin_cases": exact, "seeded_multibasin_cases": 300}


def demonstration():
    n, starts = 20, (0, 1, 2, 3)
    basins = {"A": {0, 1}, "B": {2, 3}, "C": set(range(5, 18))}
    robust = {
        p: {s for s in range(n) if all(s + d in good for d in (-1, 0, 1))}
        for p, good in basins.items()
    }
    graph = oracle_graph(n, starts)
    report = {}
    for name, fault, examine in (
        ("external_rigid", False, False),
        ("assisted_nominal", False, False),
        ("assisted_faults", True, False),
        ("assisted_independent_correction", True, True),
    ):
        rigid = name == "external_rigid"
        shifts = (-1, 0, 1) if fault else (0,)
        work = Counter()
        if rigid:
            word = ()
            # Exhaust the subsets of programs at the original sites; this is
            # deliberately independent of the placement numerical optimization.
            exact = next(
                m for m in range(1, 4)
                if any(
                    all(any(s in basins[p] for p in ps) for s in starts)
                    for ps in combinations(sorted(basins), m)
                )
            )
            assert exact == 2
            policy = ["A", "A", "B", "B"]
            work["rigid_selector_table_entries"] = 2
            metric = {"minimum_material_steps": 0, "minimum_programs_under_zero_prep": exact}
        else:
            pools = robust if fault else basins
            gap = 3 if examine else 1
            plan = best_cover(n, starts, pools, 1, gap, work)
            assert plan is not None
            cost, _, programs, goal = plan
            assert cost == oracle_cover(graph, n, pools, 1, gap)
            direct_cost, checks = oracle_demo(graph, n, basins, shifts, examine)
            assert cost == direct_cost
            work["independent_configuration_program_checks"] = checks
            word = shortest_word(n, starts, goal)
            assert len(word) == cost
            policy = list(programs) * len(starts)
            metric = {"minimum_material_steps_for_one_program": cost}
        prep = launch(n, starts, word)
        result = trials(n, prep, policy, basins, shifts, examine)
        if examine:
            assert result["independent_correction_guaranteed"]
        result.update(metric)
        result.update({
            "prepared_sites": prep,
            "material_word_swap_left_edges": word,
            "material_unit_swaps": len(word),
            "primary_external_sensor_reads_per_trial": int(rigid),
            "primary_program_commands_per_trial": 1,
            "primary_program_menu_size": len(set(policy)),
            "primary_observation_alphabet_size": 2 if rigid else 1,
            "independent_observations_per_trial": int(examine),
            "independent_nonzero_interventions_worst_case": int(examine),
            "independent_nonzero_interventions_total": sum(
                e["examiner_action"] not in (None, 0) for e in result["events"]
            ),
            "worst_case_simulated_stage_ticks": len(word) + int(rigid) + 1 + 2 * int(examine),
            "planning_work_counters": dict(work),
        })
        report[name] = result
    # Negative control: deploy the nominal plan under the same declared faults,
    # rather than claiming fault tolerance from a non-faulted run.
    report["negative_control_nominal_plan_exposed_to_faults"] = trials(
        n, report["assisted_nominal"]["prepared_sites"], ["C"] * len(starts),
        basins, (-1, 0, 1), False,
    )
    assert report["negative_control_nominal_plan_exposed_to_faults"]["primary_accepts"] == 11
    assert report["assisted_faults"]["probe_recoverable_successful_trials"] < 12
    report["negative_control_rigid_plan_exposed_to_faults"] = trials(
        n, starts, ["A", "A", "B", "B"], basins, (-1, 0, 1), False,
    )
    assert report["negative_control_rigid_plan_exposed_to_faults"]["primary_accepts"] == 8
    return {
        "domain_sites": n,
        "initial_sites": starts,
        "successful_program_basins": {p: sorted(b) for p, b in basins.items()},
        "robust_program_basins": {p: sorted(b) for p, b in robust.items()},
        "independent_oracle_reached_configurations": len(graph),
        "condition_results": report,
    }


def main():
    if not __debug__:
        raise SystemExit("Run without -O: research cross-checks are assertions.")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--timings", action="store_true", help="nondeterministic wall-time counters")
    opts = ap.parse_args()
    start = perf_counter()
    check = check_cases()
    validated = perf_counter()
    report = {"schema": "tae-009.simulation/1", "comparisons": check, **demonstration()}
    evaluated = perf_counter()
    # Hash the deterministic payload, not the hash field or wall timings.
    report["payload_sha256"] = sha256(
        json.dumps(report, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    if opts.timings:
        report["wall_seconds_non_deterministic"] = {
            "oracle_regression": validated - start,
            "demonstration": evaluated - validated,
        }
    print(json.dumps(report, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
