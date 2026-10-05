# PDF OCR Translate

This context defines the operational language used by the PDF OCR translation system. It keeps domain terms stable across code, operations, and architecture discussions.

## Language

**Alert**:
A runtime operational signal sent to administrators when a system-level error or external-service retry exhaustion needs attention. Alerts are distinct from normal user-facing job status updates.
_Avoid_: Notification, Incident, Message

**Alert Summary**:
A safe, human-readable description inside an Alert that helps administrators quickly understand the likely failure. It is distinct from raw traceback data or unfiltered exception details.
_Avoid_: Raw exception, Traceback, Debug log

**Safe Diagnostic Summary**:
The allowlisted, structured diagnostic context shared by application logs, System Errors, and Alerts. It may include failure kind, error type, HTTP status, provider error code, request ID, provider, deployment or model, attempt, stage, component, and a sanitized short detail. It must never include credentials, full endpoint URLs, prompt or document content, raw provider responses, raw exception messages, or tracebacks.
_Avoid_: Raw exception, Raw traceback, Provider response, Debug payload

**System Error**:
An operational error record for failures that need administrator visibility, including external-service retry exhaustion and background-process failures. System Errors are the eligibility boundary for Alerts.
_Avoid_: Job failure, Debug error, User error

**External-Service Retry Exhaustion**:
A final failure state reached after retryable calls to an external dependency can no longer recover within the current job or operation. Single retry attempts are not System Errors unless the operation ultimately fails.
_Avoid_: Single timeout, Transient warning

**Translation Provider**:
The approved execution backend selected for a translation job, defining where source content is sent for model inference. It is distinct from the model or deployment name hosted by that backend.
_Avoid_: Model, Deployment, Endpoint

**Cloud Translation Provider**:
The existing managed cloud backend used for translation inference when a job selects the cloud option.
_Avoid_: Cloud model, Default model

**Local Translation Provider**:
The administrator-configured on-premises OpenAI-compatible backend for quality-document translation. A job using it must not fall back automatically to the Cloud Translation Provider.
_Avoid_: Local model, User-provided endpoint, Cloud fallback

**Background-Process Failure**:
A worker or background job orchestration failure that prevents queued work from being claimed, recovered, dispatched, or completed correctly. It is distinct from a user-facing validation failure or cancellation.
_Avoid_: User cancellation, Upload error

**Translation Merge Candidate**:
A group of translation segments where the model response did not return every expected segment, so the system must present the response and source positions for human review. A candidate is not an approved merge and must not be written to the final document before review.
_Avoid_: Automatic merge, Accepted merge, Missing translation

**Manual Merge Review**:
The user-facing review step for resolving a Translation Merge Candidate. The reviewer may accept the proposed grouping and edit its translation, or reject it and request translation of the affected segments individually.
_Avoid_: Model validation, Automatic recovery, Debug-only review

**Accepted Merge**:
A Translation Merge Candidate explicitly confirmed by the reviewer. Its final translation is written at the primary segment's original position; secondary positions remain reserved and cannot be filled by later segments.
_Avoid_: Union-bbox merge, Automatic merge

**Rejected Merge**:
A Translation Merge Candidate explicitly declined by the reviewer. The affected segments must be translated individually before the job can produce a final document.
_Avoid_: Deleted candidate, Ignored error

**Required Glossary Term**:
An approved glossary translation that must appear exactly as the chosen target-language term while allowing the surrounding sentence syntax to be translated naturally.
_Avoid_: Hint, synonym, protected content

**Required Glossary Variant**:
A controlled inflection of a Required Glossary Term that may be accepted only during Stage 2 post-edit validation when grammatically necessary, without changing the approved lexical family. It is not a synonym, replacement term, or relaxation for Exact Protected Content.
_Avoid_: Synonym, free rewrite, glossary override

**Glossary Validation Type**:
The approved validation policy assigned to a Department Glossary entry, deciding whether that entry is enforced as strict terminology, checked as lexical terminology, or shown only as reference terminology. It is part of glossary governance, not a model-generated runtime guess.
_Avoid_: AI classification, prompt hint, glossary priority

**Glossary Classification**:
The controlled pre-approval process that assigns a non-strict validation recommendation to a Department Glossary entry. A human may mark an entry as Strict Required; otherwise, the Cloud Glossary Classifier may recommend only Lexical Required or Reference-Only. Classification is separate from runtime glossary validation.
_Avoid_: Runtime guess, automatic strict classification, translation-time decision

**Cloud Glossary Classifier**:
The explicitly approved Azure OpenAI deployment used to classify non-strict Department Glossary entries. It must not fall back to a Local Translation Provider or another provider when unavailable.
_Avoid_: Translation provider fallback, autonomous glossary administrator

**Glossary Classification Fallback**:
The safe result applied when the Cloud Glossary Classifier cannot return a valid classification: Lexical Required, recorded with a failed classification status. It does not block an import.
_Avoid_: Reference-only fallback, strict fallback, silent success

**Glossary Classification Preview**:
A temporary, library-scoped SQL record of a pending glossary import and its confirmed classification results. It expires after 24 hours and is the only source allowed when applying that preview; applying it must not classify the entries again.
_Avoid_: Client-side draft, reclassification at apply time, permanent glossary entry

**Strict Required Glossary Term**:
A Required Glossary Term whose approved target-language term must be present under the existing hard validation behavior. It is used for official titles, organization names, product families, and other terms where omission should remain a blocking glossary failure.
_Avoid_: Soft term, lexical hint, reference term

**Lexical Required Glossary Term**:
A Required Glossary Term whose approved lexical choice must be preserved, while deterministic case and inflection matches may be accepted without blocking the translation job. It is not permission to replace the term with a synonym or change the technical meaning.
_Avoid_: Synonym, reference-only term, exact protected content

**Reference-Only Glossary Term**:
A Department Glossary entry shown to the translator as preferred terminology but not wrapped as a Required Glossary Term and not validated as required output. It remains part of the Effective Glossary for traceability.
_Avoid_: Required term, soft failure, ignored glossary entry

**Glossary Soft Match**:
A non-blocking validation result where a Lexical Required Glossary Term did not appear exactly but was matched by an allowed deterministic case or inflection rule. It must be recorded for review rather than treated as a missing required term.
_Avoid_: Accepted synonym, exact match, hard pass

**Glossary Soft Miss**:
A non-blocking validation result where a Lexical Required Glossary Term did not appear exactly and no allowed deterministic soft match was found. It is a review signal, not a job-stopping failure.
_Avoid_: Missing required glossary term, hard failure, system error

**Department Glossary**:
A glossary library scoped to a department's approved terminology, selected so terms from different departments are not mixed in the same translation job.
_Avoid_: System glossary, global glossary, personal glossary

**Selected Department Glossary**:
The one Department Glossary explicitly chosen for a new user-facing translation job. Editor retranslation and background processing for that job must keep using this selected glossary so document terminology remains consistent.
_Avoid_: Default glossary, merged department glossaries, current UI option

**Department Glossary Library Code**:
A stable, non-editable identifier for a Department Glossary once the library has been created. Display names may change, but historical job traceability must not depend on changing this code.
_Avoid_: Display name, department label, mutable title

**Glossary Audit Event**:
An append-only record of a Department Glossary library or entry change, including actor, action, target, timestamp, and before/after values for traceability.
_Avoid_: Job usage log, debug artifact, changelog

**Effective Glossary**:
The set of glossary entries actually applied to a translation job after the selected Department Glossary and any allowed override rules are resolved.
_Avoid_: All glossary entries, Translation Memory, glossary database

**Exact Protected Content**:
Source content that must remain byte-for-byte unchanged in the translated output, such as user-defined do-not-translate terms, identifiers, model numbers, URLs, and email addresses.
_Avoid_: Required glossary term, terminology preference

**Translation Memory**:
Approved source-to-target segment translations that can be reused or referenced by later translation jobs with the same language direction.
_Avoid_: Glossary, Translation cache, Draft translation history

**Approved Translation**:
A human-confirmed or otherwise formally accepted translation that is eligible to become Translation Memory.
_Avoid_: AI draft, Raw model output, Unreviewed translation

**TM Exact Match**:
A Translation Memory match where the current source segment matches a stored approved source segment closely enough to reuse its target translation without calling the language model.
_Avoid_: Fuzzy match, Reference match

**TM Reference**:
A similar approved Translation Memory entry shown to the language model for consistency guidance while translating the current source segment.
_Avoid_: Exact match, Required glossary term, Automatic replacement

**Translation Merge Anomaly**:
An operational translation-quality event where a model response does not map one-to-one to the expected source segments, such as missing, extra, duplicated, or merged segment output. It is not by itself a system failure.
_Avoid_: Manual merge request, System Error, Automatic merge

**Auto Merge Resolution**:
A high-confidence system decision that maps one model translation to a contiguous group of same-page source segments without requiring user approval.
_Avoid_: Accepted Merge, Manual Merge Review, Guess

**Canonical Segment**:
The first source segment in a resolved merge group that owns the merged translation, source position, and final PDF writeback bounding box.
_Avoid_: Primary OCR box, Union bounding box, First response item

**Reserved Segment**:
A source segment covered by an Auto Merge Resolution that must not receive a later translation because its content is represented by the Canonical Segment.
_Avoid_: Deleted segment, Skipped segment, Missing translation

**Unmapped Translation**:
Model output that cannot be assigned to an expected source segment or a high-confidence contiguous merge group. It remains available for editor correction and must not be inserted into another segment automatically.
_Avoid_: Dropped output, Invalid translation, Fallback translation

**Translation Warning**:
A non-system translation-quality signal that permits the job to complete and enter the editor, such as an unresolved merge anomaly, unmapped output, or Stage 2 fallback. It is distinct from an External-Service Retry Exhaustion and a Background-Process Failure.
_Avoid_: System Error, Job Failure, Alert
