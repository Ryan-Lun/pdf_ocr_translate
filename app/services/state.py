from __future__ import annotations

import os
import re
import threading
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from . import openai_config

BASE_DIR = Path(__file__).resolve().parents[2]

try:
    from dotenv import load_dotenv
except Exception:  # pragma: no cover - optional import guard
    load_dotenv = None

if callable(load_dotenv):
    load_dotenv(BASE_DIR / ".env")


def normalize_database_url(database_url: str) -> str:
    if not database_url.lower().startswith("mssql+pyodbc"):
        return database_url
    parsed = urlsplit(database_url)
    pairs = []
    changed = False
    for key, value in parse_qsl(parsed.query, keep_blank_values=True):
        if key.lower() == "trustservercertificate":
            normalized = value.strip().lower()
            if normalized in {"1", "true"}:
                value = "yes"
                changed = True
            elif normalized in {"0", "false"}:
                value = "no"
                changed = True
        pairs.append((key, value))
    if not changed:
        return database_url
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urlencode(pairs), parsed.fragment))


def normalize_database_schema(database_schema: str) -> str:
    cleaned = (database_schema or "dbo").strip() or "dbo"
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", cleaned):
        raise ValueError("DATABASE_SCHEMA must be a simple SQL identifier.")
    return cleaned


OUT_ROOT = BASE_DIR / "out"
DEFAULT_JOB_ROOT = OUT_ROOT / "jobs"
JOB_ROOT = DEFAULT_JOB_ROOT
APP_LOG_DIR = Path(os.getenv("APP_LOG_DIR", str(BASE_DIR / "logs"))).expanduser()
APP_LOG_LEVEL = os.getenv("APP_LOG_LEVEL", "INFO").strip().upper() or "INFO"
APP_LOG_TO_FILE = os.getenv("APP_LOG_TO_FILE", "1").strip().lower() not in {"0", "false", "no", "off"}
APP_LOG_STDOUT = os.getenv("APP_LOG_STDOUT", "1").strip().lower() not in {"0", "false", "no", "off"}
APP_LOG_MAX_MB = int(os.getenv("APP_LOG_MAX_MB", "10"))
APP_LOG_BACKUP_COUNT = int(os.getenv("APP_LOG_BACKUP_COUNT", "10"))
AUDIT_LOG_RETENTION_DAYS = int(os.getenv("AUDIT_LOG_RETENTION_DAYS", "180"))
SYSTEM_ERROR_LOG_RETENTION_DAYS = int(os.getenv("SYSTEM_ERROR_LOG_RETENTION_DAYS", "180"))
SYSTEM_ERROR_DB_MIN_LEVEL = os.getenv("SYSTEM_ERROR_DB_MIN_LEVEL", "ERROR").strip().upper() or "ERROR"
PDF_OVERLAY_JOB_ROOT = OUT_ROOT / "pdf_overlay"
DOC_WORKSPACE_JOB_ROOT = OUT_ROOT / "pdf_rebuild"
WORD_TRANSLATE_JOB_ROOT = OUT_ROOT / "word_overlay"
TEMPLATE_ROOT = OUT_ROOT / "templates"
TEMPLATE_JOB_ROOT = TEMPLATE_ROOT / "jobs"
UPLOAD_ROOT = OUT_ROOT / "uploads"
DOC_WORKSPACE_ROOT = OUT_ROOT / "doc_workspace"
SECRET_KEY = os.getenv("SECRET_KEY", "dev-secret").strip() or "dev-secret"
SESSION_COOKIE_NAME = os.getenv("SESSION_COOKIE_NAME", "pdf_ocr_translate_session").strip() or "pdf_ocr_translate_session"


def _positive_int_env_or_zero(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw)
    except ValueError:
        return 0


AUTH_IDLE_TIMEOUT_MINUTES = _positive_int_env_or_zero("AUTH_IDLE_TIMEOUT_MINUTES", 60)
AUTH_MAX_SESSION_HOURS = _positive_int_env_or_zero("AUTH_MAX_SESSION_HOURS", 12)
AUTH_IDLE_WARNING_MINUTES = _positive_int_env_or_zero("AUTH_IDLE_WARNING_MINUTES", 5)

TABLE_RECOGNTION_V2_URL = os.getenv(
    "TABLE_RECOGNTION_V2_URL",
    os.getenv("TRITON_URL", "https://racks-editing-norm-timber.trycloudflare.com/table-recognition"),
)
TRITON_URL = TABLE_RECOGNTION_V2_URL
PP_STRUCTURE_URL = os.getenv(
    "PP_STRUCTURE_URL",
    os.getenv(
        "TRITON_LAYOUT_URL",
        "https://writing-coordination-farm-approximately.trycloudflare.com/layout-parsing",
    ),
)


def _float_env(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return float(raw)
    except ValueError:
        return default


TEAMS_ALERT_ENABLED = os.getenv("TEAMS_ALERT_ENABLED", "0").strip().lower() in {"1", "true", "yes", "on"}
TEAMS_ALERT_WEBHOOK_URL = os.getenv("TEAMS_ALERT_WEBHOOK_URL", "").strip()
TEAMS_ALERT_TIMEOUT_SECONDS = max(0.1, _float_env("TEAMS_ALERT_TIMEOUT_SECONDS", 2.0))
TEAMS_ALERT_DEDUP_SECONDS = max(0.0, _float_env("TEAMS_ALERT_DEDUP_SECONDS", 900.0))
TEAMS_ALERT_HOST = os.getenv("TEAMS_ALERT_HOST", "").strip()


TABLE_RECOGNTION_V2TIMEOUT_SECONDS = max(
    0.1,
    _float_env("TABLE_RECOGNTION_V2TIMEOUT_SECONDS", _float_env("OCR_API_TIMEOUT_SECONDS", 120.0)),
)
OCR_API_TIMEOUT_SECONDS = TABLE_RECOGNTION_V2TIMEOUT_SECONDS
REGION_OCR_API_TIMEOUT_SECONDS = TABLE_RECOGNTION_V2TIMEOUT_SECONDS
PP_STRUCTURE_TIMEOUT_SECONDS = max(0.1, _float_env("PP_STRUCTURE_TIMEOUT_SECONDS", 300.0))

OPENAI_BASE_URL = openai_config.get_openai_base_url()
AZURE_BASE_URL = OPENAI_BASE_URL
OPENAI_API_KEY = openai_config.get_openai_api_key()
AZURE_OPENAI_TIMEOUT_SECONDS = openai_config.get_openai_timeout_seconds()
AZURE_API_KEY_ENV = os.getenv("AZURE_OPENAI_API_KEY_ENV", "OPENAI_API_KEY")
AZURE_BATCH_MODEL = openai_config.get_batch_translate_deployment()
AZURE_BATCH_POLL_SECONDS = float(os.getenv("AZURE_BATCH_POLL_SECONDS", "60"))
AZURE_BATCH_COMPLETION_WINDOW = os.getenv("AZURE_BATCH_COMPLETION_WINDOW", "24h")
GLOSSARY_INSPECTION_PATH = os.getenv(
    "GLOSSARY_INSPECTION_PATH",
    str((BASE_DIR / "glossary" / "inspection_terminology.json")),
)
GLOSSARY_PROCESS_PATH = os.getenv(
    "GLOSSARY_PROCESS_PATH",
    str((BASE_DIR / "glossary" / "process_terminology.json")),
)
GLOBAL_GLOSSARY_PATH = os.getenv(
    "GLOBAL_GLOSSARY_PATH",
    str((BASE_DIR / "glossary" / "global_glossary.json")),
)
SYSTEM_GLOSSARY_PATH = os.getenv(
    "SYSTEM_GLOSSARY_PATH",
    str((BASE_DIR / "glossary" / "system_glossary.json")),
)
TRANSLATION_GLOSSARY_SOURCE = os.getenv("TRANSLATION_GLOSSARY_SOURCE", "sql").strip().lower()
# Debug-only: keep disabled by default because enabling it writes each job's full glossary snapshot to glossary_context.json.
GLOSSARY_CONTEXT_ARTIFACT_ENABLED = (
    os.getenv("GLOSSARY_CONTEXT_ARTIFACT_ENABLED", "0").strip().lower() in {"1", "true", "yes", "on"}
)
DOCUMENT_TEMPLATES_PATH = Path(
    os.getenv("DOCUMENT_TEMPLATES_PATH", str(TEMPLATE_ROOT / "document_templates.json"))
)
TRANSLATION_SOURCE_FIDELITY_GUARD = "\n".join(
    [
        "## Source Fidelity Guard",
        "If the source text contains corrupted OCR text, unclear terms, invalid words, garbled characters, unusual terminology, mixed scripts, or ambiguous domain-specific terms, do NOT guess, normalize, autocorrect, or replace them with a more common term based only on context.",
        "Do NOT infer specific meanings, product names, body parts, materials, processes, standards, model numbers, departments, or technical terms unless they are explicitly present in the source text or defined in the glossary.",
        "If a term appears inconsistent or corrupted, preserve the original source term in the translation instead of substituting a plausible alternative. Glossary entries override this rule when they explicitly match the source term.",
    ]
)
AZURE_BATCH_SYSTEM_PROMPT = os.getenv(
    "AZURE_BATCH_SYSTEM_PROMPT",
    "\n".join(
        [
            "You are a professional medical device regulatory translator.",
            "Translate the text from Chinese to English accurately and literally.",
            "Do NOT summarize, paraphrase, explain, or add content.",
            "Preserve all numbers, codes, references, and formatting.",
            "Preserve sentence-ending punctuation; never replace punctuation marks such as 。, ., or commas with the digit 0.",
            "If the input is a standalone year, number, code, table number, figure number, symbol, unit, abbreviation, or non-sentence fragment, do not explain it. Return only the translated or preserved text. Examples: 2017年 -> 2017、2018年 -> 2018、N/A -> N/A",
            TRANSLATION_SOURCE_FIDELITY_GUARD,
            "CRITICAL FORMATTING RULE 1: You MUST insert a line break strictly before every numbered item (e.g., '2.', '3.', '4.').",
            "CRITICAL FORMATTING RULE 2: You MUST keep all text within the same numbered item as ONE continuous paragraph. Do NOT add line breaks inside a step.",
            "Strictly prohibit duplicate words or expressions with identical meanings; if they appear, you must remove the redundancy and keep only one.",
            "Output only the translated text."
        ]
    ),
).strip()

DOC_TRANSLATE_MODEL = openai_config.get_doc_translate_deployment()
PDF_REALTIME_TRANSLATE_MODEL = openai_config.get_pdf_realtime_translate_deployment()
WORD_TRANSLATE_MODEL = openai_config.get_word_translate_deployment()
WORD_QUALITY_MODEL = openai_config.get_word_quality_deployment()
LOCAL_WORD_PROVIDER_ENABLED = (
    os.getenv("LOCAL_WORD_PROVIDER_ENABLED", "0").strip().lower()
    in {"1", "true", "yes", "on"}
)
LOCAL_WORD_MODEL = os.getenv("LOCAL_WORD_MODEL", "").strip()
LOCAL_WORD_BASE_URL = os.getenv("LOCAL_WORD_BASE_URL", "").strip().rstrip("/")
LOCAL_WORD_API_KEY = os.getenv("LOCAL_WORD_API_KEY", "").strip()
LOCAL_WORD_STAGE_2_ENABLED = (
    os.getenv("LOCAL_WORD_STAGE_2_ENABLED", "1").strip().lower()
    in {"1", "true", "yes", "on"}
)
LOCAL_WORD_REQUEST_CONCURRENCY = max(
    1,
    int(os.getenv("LOCAL_WORD_REQUEST_CONCURRENCY", "1")),
)
LOCAL_WORD_REQUESTS_PER_MINUTE = max(
    1,
    int(os.getenv("LOCAL_WORD_REQUESTS_PER_MINUTE", "60")),
)
LOCAL_WORD_ENABLE_THINKING = (
    os.getenv("LOCAL_WORD_ENABLE_THINKING", "0").strip().lower()
    in {"1", "true", "yes", "on"}
)
TRANSLATION_POST_EDIT_ENABLED = (
    os.getenv("TRANSLATION_POST_EDIT_ENABLED", "0").strip().lower() in {"1", "true", "yes", "on"}
)
TRANSLATION_POST_EDIT_MODEL = (
    os.getenv("TRANSLATION_POST_EDIT_MODEL")
    or os.getenv("TRANSLATION_POST_EDIT_DEPLOYMENT")
    or WORD_TRANSLATE_MODEL
).strip()
TRANSLATION_POST_EDIT_TEMPERATURE = max(0.0, _float_env("TRANSLATION_POST_EDIT_TEMPERATURE", 0.0))
TRANSLATION_POST_EDIT_MAX_TOKENS = max(
    1,
    int(os.getenv("TRANSLATION_POST_EDIT_MAX_TOKENS", "6000")),
)
DOC_TRANSLATE_MAX_CHARS = int(os.getenv("DOC_TRANSLATE_MAX_CHARS", "4000"))
DOC_TRANSLATE_USE_AZURE = os.getenv("DOC_TRANSLATE_USE_AZURE", "0").strip() == "1"
DOC_TRANSLATE_SYSTEM_PROMPT = os.getenv(
    "DOC_TRANSLATE_SYSTEM_PROMPT",
    "\n".join(
        [
            "You are a professional document translator.",
            "Translate the provided HTML content accurately and literally.",
            "Preserve the original HTML structure, headings, lists, tables, links, image references, and attributes needed for rendering.",
            "Do NOT remove placeholders, file paths, URLs, tag structure, or embedded resource references.",
            TRANSLATION_SOURCE_FIDELITY_GUARD,
            "Return only the translated HTML.",
        ]
    ),
).strip()

DATABASE_URL = normalize_database_url(os.getenv("DATABASE_URL", "").strip())
DATABASE_SCHEMA = normalize_database_schema(os.getenv("DATABASE_SCHEMA", "dbo"))
WORKER_POLL_SECONDS = float(os.getenv("WORKER_POLL_SECONDS", "3"))
WORKER_ID = os.getenv("WORKER_ID", f"{os.getenv('COMPUTERNAME', 'worker')}-{os.getpid()}")
WORKER_OCR_MAX_RUNNING = int(os.getenv("WORKER_OCR_MAX_RUNNING", "1"))
WORKER_PDF_TRANSLATE_MAX_RUNNING = int(os.getenv("WORKER_PDF_TRANSLATE_MAX_RUNNING", "1"))
WORKER_DOC_MAX_RUNNING = int(os.getenv("WORKER_DOC_MAX_RUNNING", "1"))
WORKER_WORD_MAX_RUNNING = int(os.getenv("WORKER_WORD_MAX_RUNNING", "1"))
PDF_REALTIME_JOB_CONCURRENCY = max(1, int(os.getenv("PDF_REALTIME_JOB_CONCURRENCY", "4")))
PDF_REALTIME_GLOBAL_CONCURRENCY = max(1, int(os.getenv("PDF_REALTIME_GLOBAL_CONCURRENCY", "8")))
PDF_REALTIME_RPM_LIMIT = max(1, int(os.getenv("PDF_REALTIME_RPM_LIMIT", "300")))
PDF_REALTIME_MAX_SEGMENTS_PER_REQUEST = max(1, int(os.getenv("PDF_REALTIME_MAX_SEGMENTS_PER_REQUEST", "30")))
PDF_REALTIME_MAX_CHARS_PER_REQUEST = max(500, int(os.getenv("PDF_REALTIME_MAX_CHARS_PER_REQUEST", "8000")))
PDF_REALTIME_RATE_LIMIT_RPM = max(1, int(os.getenv("PDF_REALTIME_RATE_LIMIT_RPM", "2500")))
PDF_REALTIME_RATE_LIMIT_TPM = max(1, int(os.getenv("PDF_REALTIME_RATE_LIMIT_TPM", "250000")))
PDF_REALTIME_RATE_LIMIT_HEADROOM = min(
    1.0,
    max(0.1, float(os.getenv("PDF_REALTIME_RATE_LIMIT_HEADROOM", "0.8"))),
)
DEFAULT_OPENAI_RATE_LIMIT_RPM = max(1, int(os.getenv("DEFAULT_OPENAI_RATE_LIMIT_RPM", "300")))
DEFAULT_OPENAI_RATE_LIMIT_TPM = max(1, int(os.getenv("DEFAULT_OPENAI_RATE_LIMIT_TPM", "120000")))
DEFAULT_OPENAI_RATE_LIMIT_HEADROOM = min(
    1.0,
    max(0.1, float(os.getenv("DEFAULT_OPENAI_RATE_LIMIT_HEADROOM", "0.8"))),
)
USER_SUBMISSIONS_PER_MINUTE = max(1, int(os.getenv("USER_SUBMISSIONS_PER_MINUTE", "10")))
REALTIME_COMPLETION_TOKEN_BUDGET = max(1, int(os.getenv("REALTIME_COMPLETION_TOKEN_BUDGET", "4000")))
STARTUP_WARMUP_ENABLED = os.getenv("STARTUP_WARMUP_ENABLED", "1").strip() == "1"
STARTUP_WARMUP_BLOCKING = os.getenv("STARTUP_WARMUP_BLOCKING", "1").strip() == "1"
STARTUP_WARMUP_BGE = os.getenv("STARTUP_WARMUP_BGE", "1").strip() == "1"
STARTUP_WARMUP_TRITON = os.getenv("STARTUP_WARMUP_TRITON", "0").strip() == "1"
STARTUP_WARMUP_OPENAI_CLIENTS = os.getenv("STARTUP_WARMUP_OPENAI_CLIENTS", "1").strip() == "1"
STARTUP_WARMUP_TIMEOUT_SECONDS = float(os.getenv("STARTUP_WARMUP_TIMEOUT_SECONDS", "30"))

BATCH_INPUT_NAME = "azure_batch_input.jsonl"
BATCH_OUTPUT_NAME = "azure_batch_output.jsonl"
BATCH_STATUS_NAME = "batch_status.json"
BATCH_ALIAS_NAME = "batch_alias_map.json"
BATCH_PREFILL_NAME = "batch_prefill_map.json"
DOC_STATUS_NAME = "document_status.json"

ALLOWED_EXTENSIONS = {".pdf"}

FONT_CANDIDATES = [
    str(BASE_DIR / "assets" / "fonts" / "NotoSansTC-Regular.ttf"),
    str(BASE_DIR / "assets" / "fonts" / "NotoSansCJKsc-Regular.otf"),
    r"C:\\Windows\\Fonts\\msjh.ttf",
    r"C:\\Windows\\Fonts\\msjhbd.ttf",
    r"C:\\Windows\\Fonts\\msjhl.ttf",
    r"C:\\Windows\\Fonts\\msjh.ttc",
    r"C:\\Windows\\Fonts\\msjhbd.ttc",
    r"C:\\Windows\\Fonts\\msjhl.ttc",
    r"C:\\Windows\\Fonts\\mingliu.ttc",
    r"C:\\Windows\\Fonts\\simsun.ttc",
]

DEFAULT_TEXT_COLOR = "#0000ff"
DEFAULT_FONT_SIZE_PX = 25.0
OCR_MIN_LINE_SCORE = max(0.0, min(1.0, float(os.getenv("OCR_MIN_LINE_SCORE", "0.8"))))

def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return str(raw).strip().lower() in {"1", "true", "yes", "on"}


AUTH_ENABLED = _env_bool("AUTH_ENABLED", False)
AUTH_STUB_ENABLED = _env_bool("AUTH_STUB_ENABLED", True)
AUTH_REQUIRE_LOCAL_USER = _env_bool("AUTH_REQUIRE_LOCAL_USER", False)
AUTHZ_MODE = os.getenv("AUTHZ_MODE", "").strip().lower()
OWNER_ACCESS_ENABLED = _env_bool("OWNER_ACCESS_ENABLED", True)
INITIAL_ADMIN_WORK_IDS = os.getenv("INITIAL_ADMIN_WORK_IDS", "").strip()
SESSION_COOKIE_SECURE = _env_bool("SESSION_COOKIE_SECURE", False)
LDAP_HOST = os.getenv("LDAP_HOST", "").strip()
LDAP_PORT = int(os.getenv("LDAP_PORT", "636" if _env_bool("LDAP_USE_SSL", False) else "389"))
LDAP_USE_SSL = _env_bool("LDAP_USE_SSL", False)
LDAP_BASE_DN = os.getenv("LDAP_BASE_DN", "").strip()
LDAP_BIND_DN = os.getenv("LDAP_BIND_DN", "").strip()
LDAP_BIND_PASSWORD = os.getenv("LDAP_BIND_PASSWORD", "")
LDAP_USER_LOGIN_ATTR = os.getenv("LDAP_USER_LOGIN_ATTR", "sAMAccountName").strip() or "sAMAccountName"
LDAP_USER_OBJECT_FILTER = os.getenv("LDAP_USER_OBJECT_FILTER", "(&(objectClass=user)(!(objectClass=computer)))").strip() or "(&(objectClass=user)(!(objectClass=computer)))"
LDAP_USER_DISPLAY_ATTR = os.getenv("LDAP_USER_DISPLAY_ATTR", "displayName").strip() or "displayName"
LDAP_USER_EMAIL_ATTR = os.getenv("LDAP_USER_EMAIL_ATTR", "mail").strip() or "mail"
LDAP_USER_DEPARTMENT_ATTR = os.getenv("LDAP_USER_DEPARTMENT_ATTR", "department").strip() or "department"
LDAP_USER_SEARCH_SCOPE = os.getenv("LDAP_USER_SEARCH_SCOPE", "SUBTREE").strip() or "SUBTREE"
LDAP_GROUP_GATE_ENABLED = _env_bool("LDAP_GROUP_GATE_ENABLED", False)
ALLOWED_GROUP_DN = os.getenv("ALLOWED_GROUP_DN", "").strip()

PDF_OVERLAY_ENABLE_TRANSLATION_MEMORY = _env_bool(
    "PDF_OVERLAY_ENABLE_TRANSLATION_MEMORY",
    False,
)

TRANSLATION_MEMORY_ENABLED = _env_bool(
    "TRANSLATION_MEMORY_ENABLED",
    False,
)
TRANSLATION_MEMORY_FUZZY_THRESHOLD = float(os.getenv("TRANSLATION_MEMORY_FUZZY_THRESHOLD", "0.85"))
TRANSLATION_MEMORY_FUZZY_LIMIT = max(0, int(os.getenv("TRANSLATION_MEMORY_FUZZY_LIMIT", "3")))
TRANSLATION_MEMORY_MIN_FUZZY_CHARS = max(0, int(os.getenv("TRANSLATION_MEMORY_MIN_FUZZY_CHARS", "8")))

TRANSLATION_MEMORY_PATH = Path(
    os.getenv("TRANSLATION_MEMORY_PATH", str(OUT_ROOT / "translation_memory.json"))
)
TRANSLATION_MEMORY_LOCK = threading.Lock()
TRANSLATION_MEMORY_TTL_DAYS = int(os.getenv("TRANSLATION_MEMORY_TTL_DAYS", "7"))
TRANSLATION_MEMORY_TTL_SECONDS = max(0, TRANSLATION_MEMORY_TTL_DAYS) * 86400

NUMERIC_ONLY_RE = re.compile(r"^[0-9]+([,./:-][0-9]+)*%?$")

ACTIVE_UPLOAD: dict[str, object] | None = None
ACTIVE_UPLOAD_LOCK = threading.Lock()
JOBS_EVENT = threading.Condition()
JOBS_VERSION = 0
