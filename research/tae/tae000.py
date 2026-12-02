"""TAE-000: finite control-withdrawal planning witness, no external deps.

Research baseline only. The transition tables are stipulated, not physical data.
A policy may branch only on returned observations. Costs are nonnegative
(time, external actuation, external sensing); budgets are uniform upper bounds.
"""
from collections import defaultdict
from functools import lru_cache
from itertools import product
from math import exp, hypot
import heapq
import json
import random

ZERO = (0, 0, 0)
STOP = None


def pareto(vectors):
    vals = set(vectors)
    return frozenset(v for v in vals if not any(
        u != v and all(a <= b for a, b in zip(u, v)) for u in vals))


def plus(a, b):
    return tuple(x + y for x, y in zip(a, b))


def join(vectors):
    return tuple(max(v[i] for v in vectors) for i in range(3))


def solve(table, costs, initial, safe, goal, horizon):
    """Exact finite belief-DP budget frontier, with one policy per vector."""
    @lru_cache(None)
    def visit(belief, h):
        if not belief or not belief <= safe:
            return {}
        if belief <= goal:
            return {ZERO: STOP}
        if h == 0:
            return {}
        candidates = {}
        for a, cost in enumerate(costs):
            groups = defaultdict(set)
            if any(not table[s, a] for s in belief):
                continue
            for s in belief:
                for o, nxt in table[s, a]:
                    groups[o].add(nxt)
            observations = sorted(groups)
            child = [visit(frozenset(groups[o]), h - 1) for o in observations]
            if not all(child):
                continue
            for combo in product(*(tuple(d.items()) for d in child)):
                v = plus(cost, join([item[0] for item in combo]))
                candidates[v] = (a, tuple((o, item[1]) for o, item in zip(observations, combo)))
        return {v: candidates[v] for v in pareto(candidates)}
    return visit(frozenset(initial), horizon)


def check_policy(table, costs, initial, safe, goal, policy, horizon):
    """Independent trace checker; never builds a belief or calls the solver."""
    def walk(state, p, left, spent):
        if state not in safe:
            return None
        if p is STOP:
            return [spent] if state in goal else None
        if left == 0:
            return None
        a, branches = p
        branch = dict(branches)
        if not 0 <= a < len(costs) or len(branch) != len(branches):
            return None
        outcomes = table.get((state, a), ())
        if not outcomes:
            return None
        traces = []
        for obs, nxt in outcomes:
            if obs not in branch:
                return None
            continuation = walk(nxt, branch[obs], left - 1, plus(spent, costs[a]))
            if continuation is None:
                return None
            traces += continuation
        return traces
    traces = []
    for state in initial:
        result = walk(state, policy, horizon, ZERO)
        if result is None:
            return None
        traces += result
    return join(traces) if traces else None


@lru_cache(None)
def all_policies(h, n_actions, observations):
    """Brute-force all bounded observation-history trees, including STOP."""
    if h == 0:
        return (STOP,)
    children = all_policies(h - 1, n_actions, observations)
    return (STOP,) + tuple((a, tuple(zip(observations, child)))
        for a in range(n_actions) for child in product(children, repeat=len(observations)))


def oracle(table, costs, initial, safe, goal, horizon):
    found = []
    for policy in all_policies(horizon, len(costs), (0, 1)):
        cost = check_policy(table, costs, initial, safe, goal, policy, horizon)
        if cost is not None:
            found.append(cost)
    return pareto(found)


def exhaustive():
    # All 2-state, 2-action relations, including disabled actions. For action 0
    # all observations are blind; action 1 has each possible binary observation map.
    # All nonempty initial/safe sets and all nonempty goals contained in safe.
    sets = [frozenset(i for i in range(2) if mask & (1 << i)) for mask in range(4)]
    costs = ((1, 1, 0), (1, 0, 1))
    models = cases = certs = 0
    for transitions in product(sets, repeat=4):
        for obsmap in product(range(2), repeat=2):
            table = {(s, a): tuple((0 if a == 0 else obsmap[n], n)
                       for n in transitions[2*s+a]) for s in range(2) for a in range(2)}
            models += 1
            for initial in sets[1:]:
                for safe in sets[1:]:
                    for goal in sets[1:]:
                        if not goal <= safe:
                            continue
                        for h in range(3):
                            result = solve(table, costs, initial, safe, goal, h)
                            expected = oracle(table, costs, initial, safe, goal, h)
                            assert frozenset(result) == expected, (table, initial, safe, goal, h, result, expected)
                            for v, p in result.items():
                                assert check_policy(table, costs, initial, safe, goal, p, h) == v
                                certs += 1
                            cases += 1
    return {"model_tables": models, "frontier_comparisons": cases, "checked_policy_certificates": certs, "mismatches": 0}


def controller_examples():
    # Same external interface, same safety/goal, same initial uncertainty.
    # states 0/1: misalignment; 2: aligned; 3: forbidden damage.
    # wait, left command, right command, external probe.
    costs = ((1,0,0),(1,1,0),(1,1,0),(1,0,1))
    def table_for(passive):
        table = {(s,a): () for s in range(4) for a in range(4)}
        for s in (0,1):
            table[s,0] = ((0,2 if passive else s),)
            table[s,1] = ((0,2 if s == 0 else 3),)
            table[s,2] = ((0,2 if s == 1 else 3),)
            table[s,3] = ((s,s),)
        return table
    initial, safe, goal = frozenset((0,1)), frozenset((0,1,2)), frozenset((2,))
    out = {}
    for label, passive in [('active_only', False), ('passive_alignment', True)]:
        table = table_for(passive)
        result = solve(table, costs, initial, safe, goal, 3)
        for v,p in result.items():
            assert check_policy(table,costs,initial,safe,goal,p,3) == v
        out[label] = sorted(result)
    # Hidden controller supplied by an undeclared oracle: per-state paths are
    # not a common policy. No probe or passive alignment allowed here.
    blind = table_for(False)
    for s in range(4):
        blind[s,3] = ()
    assert all(solve(blind,costs,{s},safe,goal,3) for s in initial)
    assert not solve(blind,costs,initial,safe,goal,3)
    out['per_state_feasible_common_policy_infeasible'] = True
    # Fault in passive mechanism: wait may remain stuck, not guaranteed.
    uncertain = table_for(True)
    uncertain[0,0] = ((0,0),(0,2))
    uncertain[1,0] = ((0,1),(0,2))
    out['passive_fault'] = sorted(solve(uncertain,costs,initial,safe,goal,3))
    assert out['active_only'] == [(2,1,1)]
    assert out['passive_alignment'] == [(1,0,0)]
    assert (1,0,0) not in out['passive_fault']
    return out


def incompatibility(max_h=10):
    # Each backend indexed by forbidden bit word w accepts all length-h words
    # except w. All observations are identical. For each backend, the automaton
    # needs only a prefix-match flag and clock. The shared-policy language is empty.
    results = []
    for h in range(1, max_h+1):
        n = 1 << h
        full = (1 << n) - 1
        languages = [full ^ (1 << i) for i in range(n)]
        shared = full
        for lang in languages:
            shared &= lang
        assert shared == 0
        # Prefix/suffix products independently verify each leave-one-out case.
        pref = [full]
        for lang in languages:
            pref.append(pref[-1] & lang)
        suffix = full
        for i in reversed(range(n)):
            assert pref[i] & suffix == 1 << i
            suffix &= languages[i]
        results.append({'horizon':h,'backends':n,'joint_common_words':0,'leave_one_out_witnesses':n})
    return results


def astar_witness():
    # Reimplementation of only the relevant equations/queue logic from
    # public KCP src/klein/sim/physics.py at commit 27250f9. Not a repo test.
    pos = {'S':(0.,0.), 'A':(1.,1.), 'G':(2.,0.)}
    edges = {'S':('G','A'), 'A':('G',), 'G':()}
    center, radius = (1.5,0.5), 0.05
    def cost(a,b):
        p,q = pos[a],pos[b]
        midpoint = tuple((x+y)/2 for x,y in zip(p,q))
        phi = min(0.95,0.95*exp(-sum((x-y)**2 for x,y in zip(midpoint,center))/radius**2))
        return max(hypot(p[0]-q[0],p[1]-q[1])*1.001*(1-phi),.001)
    def run(scale):
        q=[(0.,0,'S')]; g={'S':0.}; path={'S':['S']}; closed=set(); k=0
        while q:
            _,_,u=heapq.heappop(q)
            if u in closed: continue
            closed.add(u)
            if u=='G': return path[u],g[u]
            for v in edges[u]:
                if v in closed: continue
                cand=g[u]+cost(u,v)
                if cand < g.get(v,float('inf')):
                    g[v]=cand; path[v]=path[u]+[v]; k+=1
                    heapq.heappush(q,(cand+scale*hypot(pos[v][0]-2,pos[v][1]),k,v))
    legacy=run(1.0); repaired=run(1.001*.05); exact=run(0.)
    assert legacy[1]>exact[1] and repaired==exact
    return {'legacy':legacy,'dijkstra':exact,'safe_heuristic':repaired,'edge_costs':{a+b:cost(a,b) for a in edges for b in edges[a]}}


def randomized_outcome_check(seed=20261129, cases=300):
    # This is a post-baseline robustness check, not an exhaustive 3-state claim.
    # Each (observation,next-state) pair can be included independently.
    rng = random.Random(seed)
    costs = ((1,1,0),(1,0,1))
    atoms = tuple(product(range(2), range(3)))
    certs = 0
    for _ in range(cases):
        table = {(s,a): tuple(x for x in atoms if rng.random() < .25)
                 for s in range(3) for a in range(2)}
        safe = frozenset(i for i in range(3) if rng.random() < .8) or frozenset((0,))
        goal = frozenset(i for i in safe if rng.random() < .5) or frozenset((min(safe),))
        initial = frozenset(i for i in range(3) if rng.random() < .5) or frozenset((0,))
        result = solve(table,costs,initial,safe,goal,3)
        assert frozenset(result) == oracle(table,costs,initial,safe,goal,3)
        for v,p in result.items():
            assert check_policy(table,costs,initial,safe,goal,p,3) == v
            certs += 1
    return {'seed':seed,'cases':cases,'checked_policy_certificates':certs,'mismatches':0}


def public_prefix_beliefs(table, initial, policy, disclose):
    """Compute actual reachable public information sets of a fixed primary policy.

    Operation labels are public; the observation projection is declared.
    This checks fixed finite policies, not synthesis of decentralized strategies.
    """
    groups = defaultdict(set)
    def walk(s,p,history):
        groups[history].add(s)
        if p is STOP:
            return
        a,branches = p
        branches = dict(branches)
        for o,nxt in table[s,a]:
            walk(nxt,branches[o],history + ((a,disclose(o)),))
    for s in initial:
        walk(s,policy,())
    return {hist:frozenset(states) for hist,states in groups.items()}


def examiner_witness():
    # Two hidden material modes, same primary operation and same achieved goal.
    # The recovery interface is independent of the primary interface.
    initial, safe, target, recovered = frozenset((0,1)), frozenset(range(5)), frozenset((2,3)), frozenset((4,))
    primary = {(0,0):((0,2),),(1,0):((1,3),)}
    policy = (0,((0,STOP),(1,STOP)))
    assert check_policy(primary,((1,1,0),),initial,safe,target,policy,1)==(1,1,0)
    # External operations: abort before commit, recover-left, recover-right,
    # independent probe, optional passive repair. 5 represents damage.
    costs = ((1,1,0),(1,1,0),(1,1,0),(1,0,1),(1,0,0))
    table = {(s,a):() for s in range(6) for a in range(5)}
    for s in (0,1):
        table[s,0]=((0,4),)
    table[2,1]=((0,4),); table[3,1]=((0,5),)
    table[2,2]=((0,5),); table[3,2]=((0,4),)
    def audit(tab, disclose, horizon):
        groups=public_prefix_beliefs(primary,initial,policy,disclose)
        rows=[]
        for hist,belief in sorted(groups.items()):
            frontier=solve(tab,costs,belief,safe,recovered,horizon)
            for v,p in frontier.items():
                assert check_policy(tab,costs,belief,safe,recovered,p,horizon)==v
            rows.append({'public_history':hist,'belief':sorted(belief),'recovery_frontier':sorted(frontier)})
        return {'all_prefixes_recoverable':all(r['recovery_frontier'] for r in rows),'prefixes':rows}
    redacted=audit(table,lambda o:0,2)
    shared=audit(table,lambda o:o,2)
    probed=dict(table); probed[2,3]=((0,2),); probed[3,3]=((1,3),)
    repaired=dict(table); repaired[2,4]=repaired[3,4]=((0,4),)
    extra_probe=audit(probed,lambda o:0,2)
    short_probe=audit(probed,lambda o:0,1)
    passive=audit(repaired,lambda o:0,1)
    assert not redacted['all_prefixes_recoverable']
    assert shared['all_prefixes_recoverable']
    assert extra_probe['all_prefixes_recoverable']
    assert not short_probe['all_prefixes_recoverable']
    assert passive['all_prefixes_recoverable']
    return {'redacted':redacted,'shared':shared,'independent_probe_h2':extra_probe,
            'independent_probe_h1':short_probe,'passive_recovery_h1':passive}


if __name__ == '__main__':
    report = {'astar':astar_witness(),'controller_examples':controller_examples(), 'incompatibility':incompatibility(), 'exhaustive':exhaustive(), 'randomized_outcome_check':randomized_outcome_check(), 'examiner_witness':examiner_witness()}
    print(json.dumps(report,indent=2))
