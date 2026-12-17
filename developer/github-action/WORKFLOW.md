```yaml
on: {schedule: [{cron: '17 6 * * *'}], workflow_dispatch: {}}
jobs:
  guard:
    runs-on: ubuntu-latest
    steps:
      - uses: QuincyGB/verdict-row-adapters/developer/github-action@main
        with:
          url: 'https://your-service.example/v1/thing'
```
Unpaid default: passes on a 402 response status only (no deep validation).
Paid mode off by default, pre-signed header only, no wallet key in CI.
