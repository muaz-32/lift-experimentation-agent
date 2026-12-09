"""Statistics for experiments. Deterministic code: the AI never computes these numbers."""

from .abtest import Arm, Comparison, compare
from .checks import SRM_THRESHOLD, SRMResult, benjamini_hochberg, srm_check
from .decision import Decision, GuardrailResult, Verdict, decide
from .power import duration_days, sample_size_per_arm, target_rate
from .revenue import MeanComparison, compare_means

__all__ = [
    "Arm", "Comparison", "compare", "SRM_THRESHOLD", "SRMResult", "benjamini_hochberg", "srm_check",
    "Decision", "GuardrailResult", "Verdict", "decide", "duration_days", "sample_size_per_arm", "target_rate",
    "MeanComparison", "compare_means",
]
