# Klein design API v1

This is a planning API. A tool that calls it does not actuate hardware, and a
result does not prove physical execution.

## Version

`klein.design.api.v1`

The MCP server identifies itself as `klein` version `1.0.0a3` and protocol
`2025-06-18`. Tools:

- `list_profiles` lists the reference profile names.
- `plan_contract` plans one contract object and returns its status. The
  certificate itself is not returned by this summary.
- `revise_recovery` runs the declared recovery family through `run_design_loop`.
- `generate_design` applies admissible edits through `generate_design`. The
  caller may supply a contract. When it does not, the tool starts from the
  deficient shared-observation recovery model. The tool does not name a
  winning arrangement in advance.

`arm_hardware` and `energize` are not tools. A request for either is refused.

## Selection rule

An edit is kept only when the certificate status is `feasible` and
`second_recovery_status` is `feasible`. That is not an optimality proof.
`physical_execution_proved` stays false.
