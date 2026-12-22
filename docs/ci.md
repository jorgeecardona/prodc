# CI job

Copy this job into `.gitlab-ci.yml` to run `prodc lint` on every pipeline. It fails the pipeline
on a BROKEN proof. A need with no evidence is a warning.

## The job

1. Add the job. Pin the prodc version, so a new release cannot change your gate:

   ```yaml
   prodc:
     stage: test
     image: ghcr.io/astral-sh/uv:python3.12-bookworm-slim
     needs: [test]
     script:
       - uvx --from prodc==0.11.3 prodc lint
   ```

2. Make your test job write a junit report and keep it as an artifact:

   ```yaml
   test:
     stage: test
     image: ghcr.io/astral-sh/uv:python3.12-bookworm-slim
     script:
       - uv run pytest -q --junitxml=reports/junit.xml
     artifacts:
       when: always
       paths: [reports/junit.xml]
       reports:
         junit: reports/junit.xml
   ```

3. Point the proof adapter at that report in `prodc.toml`:

   ```toml
   [prodc]
   files = ["product/needs/*.yaml"]

   [proofs.test]
   kind = "pytest"
   root = "."
   results = "reports/junit.xml"
   ```

`needs: [test]` makes GitLab download the `test` job's artifacts before `prodc` runs. With
`results` set, a pytest proof is DELIVERED only when its test passed in that report. Without
`results`, DELIVERED means the test exists.

## Block a milestone

Run `prodc gate` in the job that ships. It exits 1 while the milestone cannot ship.
`release` is the older name for milestone, still works.

```bash
prodc gate R-1 --strict
```

After the milestone goes out, add `shipped:` to it. Later gates then fail if one of its needs
regresses.

```yaml
milestones:
- {id: R-1, text: First release., needs: [N-1, N-2], shipped: 2026-12-21}
```

## Options

- `prodc lint --strict` also fails on any warning.
- `prodc lint --baseline lint-baseline.txt` shows only the warnings that are not in the file.
  Write the file once with `prodc lint --write-baseline lint-baseline.txt` and commit it.
- Other adapters (`gherkin`, `vitest`, `playwright`) read `results` the same way. See
  [Config](config.md).
