# Runtime configuration

Set `runtime` in config or in a plan.

| Value | Behaviour |
|---|---|
| headless | Only headless |
| herdr | Only Herdr; fails if unavailable |
| auto | Herdr if `herdr.enabled` and `HERDR_ENV=1`, else headless |

```yaml
herdr:
  enabled: true          # user level only
  layout: split          # or tab
  start_timeout_ms: 60000
  settle_seconds: 45     # idle time without a result file before giving up
```
Behaviour: `runtimes/headless.md`, `runtimes/herdr.md`.
