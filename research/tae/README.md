# TAE-000 — The Last Equation

> **Historical research record:** [TAE-008F-RECOVERY.md](TAE-008F-RECOVERY.md) and [LEDGER.md](LEDGER.md) supersede any conflicting theorem scope, certificate status, numerical claims or novelty language here. Original drafts are retained in Git.

Status: **research baseline; not a replacement protocol or a new theorem of physics**.
Date: 2026-11-29. Baseline public KCP commit: 27250f902d526850a5ee09b711926698031c9b63.

## Problem

The original Transition Action Equation computes a scalar weighted path cost. Retain it as a bounded legacy planner, not a universal model of action. Replace its foundational role with a semantics of implementable material transitions, uncertainty, controller withdrawal and independent correction.

## Exact finite model

States carry the relevant material configuration, history and interface conditions. A transition table maps state and declared operation to a finite set of (observation, successor) pairs. Disabled operations fail. The controller may use only returned observations. Safety is checked at every visited state. Goals require all possible current states to satisfy the goal. Costs are nonnegative vectors (time, external actuation, external sensing), fixed per operation.

For each nonempty belief B, action a and possible observation o, B[a,o] contains all successors consistent with o. At horizon h, F_h(B) is the Pareto-minimal set of uniform componentwise worst-case budgets under which a common policy succeeds.

Boundary: F_h(B) = empty when B is unsafe, {zero} when safe and within the goal, and empty at h=0 otherwise. At a nonterminal state, take the union over operations enabled throughout B of the action-cost vector plus the componentwise maximum of one feasible child-budget vector per observation; then Pareto-prune. An empty child frontier invalidates that operation.

Proof: induction on h. Any successful policy has an enabled root action and successful continuation on every realizable observation. Conversely, assemble those child policies under their respective observations. Componentwise max and addition are monotone, so deleting dominated budgets preserves the upward-closed feasible set. This is an exact specialization of strong planning under partial observability; neither the recurrence nor Pareto filtering is claimed novel.

## Executed baseline

Run from repository root: python research/tae/tae000.py

Standalone executed on 2026-11-29; exact script blob verified against the executed local file. SHA-256 db8410781633d67f297ac1eadbdcb30409372be7df30de997e7963eb560a3f4c.

- 1,024 finite table/observation configurations; 46,080 horizon/belief/safety/goal frontier comparisons against explicit policy-tree enumeration; 24,324 policy certificates replayed. Zero mismatches.
- Additional seeded 300-case, three-state arbitrary observation-outcome stress check; 119 certificates; zero mismatches. Not exhaustive.
- Active alignment frontier: (2,1,1); stipulated passive alignment: (1,0,0); passive stalling fault: (2,1,1). Each tuple is (time, actuation, sensing). Per-state feasibility can coexist with no common blind policy.
- Shared policy incompatibility: binary horizon h, 2^h hidden backend models, each accepts every length-h word except one distinct word. All proper subsets have a common program; the entire family does not. Exact set-intersection construction; bitset witnesses checked through h=10. Only applies where a single common program is required and backend identity/observations cannot select different programs.
- Independent examiner: a fixed primary policy succeeds in both hidden modes but the redacted public observation leaves no common safe recovery. Sharing the decisive observation restores recovery; an independent probe restores it at two steps but not one; a stipulated passive repair restores it at one. The public-history partition is computed by explicit trace enumeration. This is a fixed-policy audit, not decentralized policy synthesis.
- Legacy A* three-node witness: old queue logic 2.002 Gm direct; actual minimum 1.4864091647322415 Gm. The repaired lower-bound coefficient gives the minimum in this witness. Standalone mathematical reproduction, not a full repository test.

## Interpretation and hostile gates

1. No novelty claim for belief-space strong planning, vector budgets, synchronization or morphology-assisted control. Compare Bertoli et al. (2006), DOI 10.1016/j.artint.2006.01.004; Füchslin et al. (2013), DOI 10.1162/ARTL_a_00079; interface automata and contract refinement.
2. A lower external command count is boundary-relative, not proof of actual morphological computation or energy savings. A concealed controller can produce the same transition table. The model must declare initialization, local controller, actuator, sensor, energy, and fault channels; evidence must independently test the actual boundary.
3. A budget frontier for one target is not a compositional summary of action. It can discard the identities of feasible policies. Preserve common-policy compatibility and protected continuation distinctions under subsequent constraints.
4. Independent recovery must be assessed using the examiner's available transcript, interfaces, and deadline; not the primary controller's private state.
5. No measured substrate dynamics, no hardware claim, no general algorithmic complexity advantage, no universal scalar, and no automatic promotion to KCP v1 conformance. No proof of physical execution from a policy certificate.

## Next gate

TAE-001: seek an exact, nontrivial compression/transport theorem for policy-compatible, independently recoverable transition contracts under explicit local material edits, conserved protected distinctions, and bounded observer/controller interfaces. Compare against ordinary strong planning on an augmented state, partial-observation games, interface theories, causal abstraction, and morphological control. Reject the proposal if it is just relabeling or if the apparatus supplies the advantage. Preserve the old public alpha as baseline until the research candidate earns replacement.

The TAE-000 branch includes a candidate legacy A* correction and a regression test. Full repository CI was not run in the local execution environment; the branch is not merged or released.
