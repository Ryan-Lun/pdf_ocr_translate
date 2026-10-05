# PDF High-Confidence Auto Merge Resolution

Status: accepted

PDF translation responses that do not map one-to-one to expected segment IDs are handled by a confidence-based resolution policy. A same-page, contiguous group with one uniquely attributable merged translation may be resolved automatically. The first segment in the group becomes the Canonical Segment and owns the final translation and original bounding box; the remaining segments become Reserved Segments and cannot be filled by later output.

If the response is ambiguous, spans pages, contains unknown or duplicate IDs, or cannot be uniquely aligned, the system retries only the affected segments individually. Content-quality anomalies do not fail the job when the API and system are healthy. The job may complete with warnings and expose the unresolved content in the editor. External-service retry exhaustion and system failures retain the existing failure and alert boundaries.

Stage 1 mapping is completed before Stage 2 post-edit. Stage 2 may revise only the canonical translation and must not change the segment mapping. The canonical translation map is the sole source for translated cache, lifecycle artifacts, debug artifacts, and final PDF writeback.

Existing jobs already waiting in `awaiting_merge_review` keep the legacy manual review behavior. The new policy applies only to newly created PDF translation jobs.

**Consequences**

- High-confidence same-page merges no longer pause for manual grouping.
- Low-confidence content remains editable instead of becoming a failed job.
- Mapping, reserved positions, and unmapped output must be recorded in job artifacts and warnings.
- User-edited results do not automatically enter Translation Memory; they require the existing Approved Translation flow.
