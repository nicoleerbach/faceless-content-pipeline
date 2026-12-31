from __future__ import annotations

from faceless_pipeline.scripting.domain.model import PlatformScript, WordBudget
from faceless_pipeline.shared_kernel.errors import InvariantViolation


class ScriptConstraintService:
    def validate(self, script: PlatformScript, budget: WordBudget, title_max: int) -> None:
        script.ensure_structure()
        if script.word_count() > budget.max_words:
            raise InvariantViolation(
                f"Script has {script.word_count()} words; max is {budget.max_words}"
            )
        if len(script.title) > title_max:
            raise InvariantViolation("Script title exceeds the platform title limit")
