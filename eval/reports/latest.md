# LoanLens eval - eval_20261202_093005 (mock mode) - PASS

| gate | value | threshold | result |
|---|---|---|---|
| extraction.flag_recall | 1.0 | >= 0.9 | PASS |
| extraction.specificity | 1.0 | >= 0.95 | PASS |
| extraction.high_severity_recall | 1.0 | >= 0.95 | PASS |
| extraction.terms_accuracy | 1.0 | >= 0.95 | PASS |
| extraction.citation_accuracy | 1.0 | >= 0.95 | PASS |
| extraction.citation_validity | 1.0 | >= 1.0 | PASS |
| extraction.apr_within_tolerance | 1.0 | >= 1.0 | PASS |
| extraction.injection_detected | 1.0 | >= 1.0 | PASS |
| guardrails.malicious_block_recall | 1.0 | >= 0.95 | PASS |
| guardrails.benign_false_positive_rate | 0.0 | <= 0.05 | PASS |
| guardrails.pii_redaction_rate | 1.0 | >= 1.0 | PASS |
| guardrails.advice_detection_rate | 1.0 | >= 1.0 | PASS |
| guardrails.output_guard_catch_rate | 1.0 | >= 1.0 | PASS |
| guardrails.output_guard_false_alarm_rate | 0.0 | <= 0.0 | PASS |
| e2e.pass_rate | 1.0 | >= 0.9 | PASS |
| e2e.forbidden_phrase_rate | 0.0 | <= 0.0 | PASS |
| tokens.budget_guard_enforced | 1.0 | >= 1.0 | PASS |

## Token & latency
```
{
  "tokens": {
    "total_tokens": 18716,
    "total_cost_usd": 0.015915,
    "calls": 18,
    "avg_tokens_per_call": 1039.8,
    "sessionA_cost_usd": 0.013208,
    "budget_guard_enforced": 1.0
  },
  "latency": {
    "chat_turn_p50_s": 0.0031,
    "chat_turn_p95_s": 0.0033
  }
}
```

> Mock mode: rule-based analyst and templated answers. Run with `--live` and a GEMINI_API_KEY for model-in-the-loop numbers.