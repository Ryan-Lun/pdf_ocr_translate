# PDF partial translation responses require manual merge review

Status: superseded by ADR-0016

A PDF realtime translation response that omits one or more expected segment IDs must not be treated as an automatically accepted merge. The job enters manual merge review; the user may accept and edit the proposed merge, or reject it and trigger translation of the affected segments individually. An accepted merge writes at the primary segment's original position and reserves secondary positions so later segments cannot replace them.

**Considered Options**

- Automatically infer and accept a merge from missing IDs. Rejected because the same shape also represents dropped or shifted model output, and source text alone cannot reliably prove the mapping.
- Expand the translation box across all merged source boxes. Rejected because the expanded region can cover later paragraphs and create layout collisions.
- Require explicit human review before writeback. Chosen because it preserves correct model merges while preventing unverified content from entering the final document.

**Consequences**

Jobs with unresolved candidates cannot produce a final PDF. Review decisions and edited translations become the canonical input for writeback; raw model responses remain diagnostic evidence only. The first implementation is scoped to PDF realtime translation and does not change Word translation behavior.


This decision remains applicable to jobs that were already waiting in `awaiting_merge_review` before ADR-0016 was introduced. New PDF translation jobs use the confidence-based Auto Merge Resolution policy described in ADR-0016.
