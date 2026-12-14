# Verification, evidence and acceptance

Modified and condensed from upstream 1.11.0 testing and evidence-progression guidance for Vision (2026-12-14). See [provenance](../UPSTREAM.md).

Use Vision's [development process](../../../../docs/process/DEVELOPMENT.md) and [agent rules](../../../../AGENTS.md). A skill is not a permission grant. Identify the authorized scope, test environment, intended behavior, measurable acceptance criteria and stop condition before testing. Keep private evidence outside Git.

## Separate verification claims

The following adapted L0-L6 vocabulary describes the evidence obtained; it is not a replacement for Vision's approval process.

| Level | Evidence | Limitation |
| --- | --- | --- |
| L0 | Static review of files, source and documented versions | No runtime claim |
| L1 | Isolated unit tests | No complete graph or physical behavior |
| L2 | Build and isolated non-actuating launch/configuration checks | No proven end-to-end execution |
| L3 | Isolated mock/simulation runtime and interface checks | No real-robot acceptance |
| L4 | Authorized powered hardware observation with actuation excluded | No motion-response evidence |
| L5 | Separately approved and supervised physical acceptance | Only the tested envelope |
| L6 | Separately approved supervised operation with recorded evidence | Untested conditions remain unknown |

Use existing repository tests, mock hardware, simulation, and CI where relevant. Keep test harness problems distinct from product failures. Record exact inputs, versions, test results and limitations; missing, skipped or unexecuted tests are not PASS. A documentation-only change can be reviewed at L0. Codex discovery and activation require a separate client observation; a correctly shaped SKILL.md does not prove either.

Do not conduct actuator tests, fault injection, physical motion, service changes or recovery experiments under a documentation or general software task. Use the approved operator-led hardware acceptance procedure, including independent stopping and its existing protective conditions. Do not relax gates, replay stale commands, assume a stop from zero command/SDK acknowledgment, or infer readiness from green CI.

For a new diagnostic, establish what it measures and whether positive/negative controls support its conclusions. Preserve failed as well as successful results; explain deviations and distinguish observations from hypotheses. Report acceptance as PASS, FAIL, BLOCKED or NOT TESTED with scope and evidence, not by upgrading a verification level from user approval alone.
