# MAS Empirical Evaluation Statistics Report

## Primary Experimental Metrics (Paired Permutation & Wilcoxon Tests, N=21 Tasks)

### System Reliability & Success Rate
- **MAS Success Rate**: 96.3% (105/109 official runs finished)
- **ChatDev Success Rate**: 89.6% (69/77 official runs finished)

### Hypothesis Testing Table
| Metric | MAS (Mean ± SD) | ChatDev (Mean ± SD) | Difference | % Gain | Cohen's d | Permutation p | Wilcoxon p | Sig? (α=0.05) |
|---|---|---|---|---|---|---|---|---|
| **Quality** | 0.458 ± 0.146 | 0.103 ± 0.096 | +0.355 | +344.5% | 2.158 | 0.0001 | 0.0001 | YES |
| **Quality / 1k Tokens** | 0.042 ± 0.021 | 0.003 ± 0.003 | +0.039 | +1507.7% | 1.852 | 0.0001 | 0.0001 | YES |

> **Note on Research Comparison**:
> MAS is compared directly against ChatDev under identical conditions and logging proxy token measurements.
> The comparison with iCoder is indirect and referenced only through published values in You et al. (2026).
