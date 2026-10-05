# AI-assisted glossary classification preserves human strict governance

Department Glossary classification will expose a human-readable "must use this approved translation" marker instead of requiring ordinary users to choose a validation enum. A marked entry is stored as `strict_required` without an AI call. Every unmarked entry is classified by the approved Azure OpenAI deployment, which may recommend only `lexical_required` or `reference_only`.

The classifier is a pre-approval governance service, not an execution-time translation decision. Its response is schema-validated, reason-limited, and traceable. A missing provider, retry exhaustion, malformed response, or disallowed result is recorded as `fallback` and `failed`, with `lexical_required` as the final safe type. It must not fall back to another provider and must not block a glossary import.

Bulk imports use SQL-backed, 24-hour classification previews. The preview is classified once, may be reviewed and overridden by an authorized glossary manager, and is the authoritative input to apply. Applying a preview never calls the classifier again. Existing entries retain their established validation type and are labelled `legacy` / `not_classified` rather than being automatically reclassified.
