# TDDAgents

TDDAgents is a research prototype (UFF / SBES 2026) that turns a natural-language request into **tested code, in any language**, by driving the Red–Green–Refactor phases of Test-Driven Development. The TDD cycle is enforced by the system rather than left to the model's good will.

## What it does

You describe what you want. TDDAgents plans it with you, then develops the approved plan item by item, writing the tests first and the production code second. The end result is a project folder with the code and its test suite, a clean-copy test run that proves the suite passes on its own, and reports of the whole session.

## How it works

![TDDAgents flow](assets/fluxo-tddagents.png)

1. **Request and planning.** The user states a request in natural language. In *plan* mode the agent gathers requirements, may ask clarifying questions (`AskUserQuestion`), and writes a plan with numbered items plus the project configuration (how to set up and run the tests).
2. **Plan approval.** The user reviews the plan through `ExitPlanMode`. They can approve it or ask for adjustments, which sends the agent back to planning. The approved configuration is saved as `project.json`.
3. **Red → Green → Refactor, per plan item.**
   - **Red:** the agent writes the item's tests.
   - **Green:** after the tests are written and run, it writes the production code until all tests pass. A wrong test sends the item back to Red.
   - **Refactor:** it cleans up the code while the suite keeps passing.
4. **Phase ledger.** Every phase transition is checked by a ledger that only `RunTests` can write. Together with a *permission tier* (Red writes only tests, Green only production code) and a *stop hook* (the agent cannot end an incomplete cycle), it makes the TDD cycle something the model's output cannot fake.
5. **Plan advance.** When a cycle is complete, the item is marked done and the next one starts at Red.
6. **Final run.** When all items are done, the project is copied to a clean folder, and `setup` plus the full test suite run there.
7. **Session directory.** The result is the generated code and tests in `project/` and the reports in `metrics_and_logging/`.
