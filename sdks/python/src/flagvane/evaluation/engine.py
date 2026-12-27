"""The evaluation algorithm: off, prerequisites, targets, rules, then fallthrough."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from flagvane.evaluation.bucketing import bucket
from flagvane.evaluation.hashing import value_digest
from flagvane.evaluation.model import (
    ContextPart,
    Flag,
    Rollout,
    Segment,
    parse_context,
    parse_flag,
    parse_segment,
)
from flagvane.evaluation.operators import is_number
from flagvane.evaluation.result import EvaluationError, EvaluationResult, fail

if TYPE_CHECKING:
    from flagvane.evaluation.model import Clause, Prerequisite, Serve, Target
    from flagvane.evaluation.result import Reason


def evaluate(
    flag: Mapping[str, object],
    context: Mapping[str, object],
    segments: Mapping[str, Mapping[str, object]],
    flags_by_key: Mapping[str, Mapping[str, object]],
    hash_salt: str | None = None,
) -> EvaluationResult:
    """Evaluate a flag for a context.

    The flag and context are validated in full before evaluation. Segments and prerequisite
    flags are validated when evaluation first reaches them. Malformed input never raises: it
    yields an ``ERROR`` result carrying an error code, with a message naming any refused
    ``matches`` pattern.

    Args:
        flag: The flag config, shaped like ``FlagConfig``.
        context: The evaluation context, shaped like ``EvaluationContext``.
        segments: Segment configs keyed by segment key.
        flags_by_key: Flag configs keyed by flag key, used to resolve prerequisites.
        hash_salt: The snapshot's ``hash_salt``, which hashed targets and clauses are matched
            under; a hashed target or clause without one is malformed.

    Returns:
        The served value with its variation index, reason and, where applicable, rule id.
    """
    try:
        parsed_flag = parse_flag(flag, hash_salt)
        parsed_context = parse_context(context)
        if not isinstance(segments, Mapping):
            fail("MALFORMED_SEGMENT")
        if not isinstance(flags_by_key, Mapping):
            fail("MALFORMED_FLAG")
        evaluation = _Evaluation(parsed_context, segments, flags_by_key, hash_salt)
        return evaluation.flag(parsed_flag, (parsed_flag.key,))
    except EvaluationError as error:
        return EvaluationResult(
            value=None, variation_index=None, reason="ERROR", error_code=error.code, error_message=error.message
        )
    except RecursionError:
        return EvaluationResult(value=None, variation_index=None, reason="ERROR", error_code="GENERAL")


class _Evaluation:
    """State for one top-level evaluation: the context and the lookup tables."""

    def __init__(
        self,
        context: Mapping[str, ContextPart],
        segments: Mapping[str, object],
        flags_by_key: Mapping[str, object],
        hash_salt: str | None,
    ) -> None:
        """Create the evaluation.

        Args:
            context: The parsed context.
            segments: Raw segments keyed by segment key.
            flags_by_key: Raw flags keyed by flag key.
            hash_salt: The snapshot's ``hash_salt``, if it has one.
        """
        self._context = context
        self._segments = segments
        self._flags_by_key = flags_by_key
        self._hash_salt = hash_salt
        self._parsed_segments: dict[str, Segment] = {}

    def flag(self, flag: Flag, path: tuple[str, ...]) -> EvaluationResult:
        """Evaluate one flag.

        Args:
            flag: The flag.
            path: The keys of the flags whose prerequisites led here, this flag last.

        Returns:
            The result; never an ``ERROR`` result, since errors raise.

        Raises:
            EvaluationError: Evaluation failed.
        """
        if not flag.on:
            return self._off(flag, None)
        for prerequisite in flag.prerequisites:
            if not self._prerequisite_met(prerequisite, path):
                return self._off(flag, prerequisite.key)
        for target in flag.targets:
            part = self._context.get(target.context_kind)
            if part is not None and self._targeted(part.targeting_key, target):
                return self._serve_index(flag, target.variation, "TARGETING_MATCH", None)
        for rule in flag.rules:
            if self._all_match(rule.clauses, ()):
                return self._serve(flag, rule.serve, "TARGETING_MATCH", rule.id)
        static = not (flag.prerequisites or flag.targets or flag.rules)
        return self._serve(flag, flag.fallthrough, "STATIC" if static else "DEFAULT", None)

    def _targeted(self, targeting_key: str | None, target: Target) -> bool:
        """Report whether a targeting key is in a target list.

        Args:
            targeting_key: The context part's targeting key.
            target: The target list, of keys or of their digests.

        Returns:
            Whether the key, or its digest for a hashed list, is listed.
        """
        if targeting_key is None:
            return False
        if target.hashed:
            return value_digest(self._hash_salt or "", targeting_key) in target.values
        return targeting_key in target.values

    def _off(self, flag: Flag, prerequisite_key: str | None) -> EvaluationResult:
        """Serve the off variation.

        Args:
            flag: The flag.
            prerequisite_key: The unmet prerequisite, when one turned the flag off.

        Returns:
            A ``DISABLED`` result.
        """
        index = flag.off_variation
        return EvaluationResult(
            value=None if index is None else flag.variations[index],
            variation_index=index,
            reason="DISABLED",
            prerequisite_key=prerequisite_key,
        )

    def _prerequisite_met(self, prerequisite: Prerequisite, path: tuple[str, ...]) -> bool:
        """Report whether a prerequisite flag is on and serving the required variation.

        A missing prerequisite flag is unmet.

        Args:
            prerequisite: The prerequisite.
            path: The prerequisite chain so far.

        Returns:
            Whether the prerequisite is met.

        Raises:
            EvaluationError: ``PREREQUISITE_CYCLE`` when the chain revisits a flag, or the
                prerequisite flag's own evaluation failed.
        """
        if prerequisite.key in path:
            fail("PREREQUISITE_CYCLE")
        raw = self._flags_by_key.get(prerequisite.key)
        if raw is None:
            return False
        parsed = parse_flag(raw, self._hash_salt)
        if not parsed.on:
            return False
        result = self.flag(parsed, (*path, prerequisite.key))
        return result.variation_index == prerequisite.variation

    def _all_match(self, clauses: tuple[Clause, ...], segment_path: tuple[str, ...]) -> bool:
        """Report whether every clause matches; an empty list matches.

        Args:
            clauses: The clauses.
            segment_path: The segments being evaluated around these clauses.

        Returns:
            Whether all clauses match.
        """
        return all(self._clause_matches(clause, segment_path) for clause in clauses)

    def _clause_matches(self, clause: Clause, segment_path: tuple[str, ...]) -> bool:
        """Test one clause.

        A clause on a context kind or attribute the context lacks, or whose value is null,
        does not match even when negated. A list attribute matches when any element does.

        Args:
            clause: The clause.
            segment_path: The segments being evaluated around this clause.

        Returns:
            Whether the clause matches.
        """
        if clause.predicate is None:
            matched = any(self._in_segment(key, segment_path) for key in clause.segment_keys)
            return matched != clause.negate
        part = self._context.get(clause.context_kind)
        if part is None:
            return False
        value = part.lookup(clause.attribute)
        if value is None:
            return False
        candidates: list[object] = list(value) if isinstance(value, list) else [value]
        matched = any(clause.predicate(candidate) for candidate in candidates)
        return matched != clause.negate

    def _in_segment(self, key: str, segment_path: tuple[str, ...]) -> bool:
        """Report whether the context is in a segment; a missing segment contains no one.

        Included keys win over excluded keys, and excluded keys win over rules.

        Args:
            key: The segment key.
            segment_path: The segments already being evaluated.

        Returns:
            Whether the context is in the segment.

        Raises:
            EvaluationError: ``SEGMENT_CYCLE`` when segments reference each other in a loop,
                or ``MALFORMED_SEGMENT`` when the segment is invalid.
        """
        if key in segment_path:
            fail("SEGMENT_CYCLE")
        segment = self._segment(key)
        if segment is None:
            return False
        part = self._context.get(segment.context_kind)
        if part is None:
            return False
        if part.targeting_key is not None:
            if part.targeting_key in segment.included:
                return True
            if part.targeting_key in segment.excluded:
                return False
        nested = (*segment_path, key)
        return any(self._all_match(rule.clauses, nested) for rule in segment.rules)

    def _segment(self, key: str) -> Segment | None:
        """Look up and parse a segment once per evaluation.

        Args:
            key: The segment key.

        Returns:
            The segment, or ``None`` when it is not defined.
        """
        if key in self._parsed_segments:
            return self._parsed_segments[key]
        raw = self._segments.get(key)
        if raw is None:
            return None
        segment = parse_segment(raw, self._hash_salt)
        self._parsed_segments[key] = segment
        return segment

    def _serve(self, flag: Flag, serve: Serve, reason: Reason, rule_id: str | None) -> EvaluationResult:
        """Serve a fixed variation or a rollout.

        Args:
            flag: The flag.
            serve: What to serve.
            reason: The reason when a fixed variation is served; rollouts report ``SPLIT``.
            rule_id: The deciding rule, if any.

        Returns:
            The result.
        """
        if isinstance(serve, Rollout):
            return self._serve_index(flag, self._bucketed(flag, serve), "SPLIT", rule_id)
        return self._serve_index(flag, serve, reason, rule_id)

    def _serve_index(self, flag: Flag, index: int, reason: Reason, rule_id: str | None) -> EvaluationResult:
        """Build a result serving one variation.

        Args:
            flag: The flag.
            index: The variation index, already validated.
            reason: The reason.
            rule_id: The deciding rule, if any.

        Returns:
            The result.
        """
        return EvaluationResult(value=flag.variations[index], variation_index=index, reason=reason, rule_id=rule_id)

    def _bucketed(self, flag: Flag, rollout: Rollout) -> int:
        """Pick a rollout's variation for the context.

        Args:
            flag: The flag.
            rollout: The rollout.

        Returns:
            The variation index whose bucket range holds the context's bucket.

        Raises:
            EvaluationError: ``BUCKET_BY_MISSING`` when the context lacks the bucket-by value,
                or ``INVALID_CONTEXT`` when it is neither a string nor an integer.
        """
        part = self._context.get(rollout.context_kind)
        value = None if part is None else part.lookup(rollout.bucket_by)
        if value is None:
            fail("BUCKET_BY_MISSING")
        if isinstance(value, str):
            text = value
        elif is_number(value) and isinstance(value, int):
            text = str(value)
        else:
            fail("INVALID_CONTEXT")
        point = bucket(flag.key, flag.salt, text)
        upper = 0
        for weighted in rollout.variations:
            upper += weighted.weight
            if point < upper:
                return weighted.variation
        return rollout.variations[-1].variation
