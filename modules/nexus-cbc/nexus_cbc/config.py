"""Configurable layout profiles and runtime settings.

The scheme-of-work layout follows the sample supplied by the client
(grade-4 mathematics rationalized scheme). Column ORDER and LABELS live here so a
change of layout never requires touching the generator code.
"""
import os

DB_PATH = os.environ.get("NEXUS_CBC_DB", "data/nexus_cbc.sqlite")

# key -> header text.  Order of this list == column order in the document.
SCHEME_LAYOUTS = {
    # Layout of the client's sample document (default)
    "sample": [
        ("wk", "Wk"), ("lsn", "LSN"), ("strand", "strand"), ("substrand", "Sub-strand"),
        ("outcome", "Specific Learning Outcomes"), ("kiq", "Key Inquiry/Question(s)"),
        ("experience", "Learning Experiences"), ("resources", "Learning Resources"),
        ("assessment", "Assessment/Methods"), ("refl", "Refl"),
    ],
    # Column order exactly as written in the master specification
    "spec": [
        ("wk", "WK"), ("lsn", "LSN"), ("strand", "Strand"), ("substrand", "Sub-strand"),
        ("outcome", "Lesson Learning Outcome"), ("experience", "Learning Experiences"),
        ("kiq", "Key Inquiry Question"), ("resources", "Learning Resources"),
        ("assessment", "Assessment"), ("refl", "Refl"),
    ],
}
# relative widths (cm, landscape A4, 27.7cm usable)
SCHEME_WIDTHS = {"wk": 1.0, "lsn": 1.1, "strand": 2.0, "substrand": 2.6, "outcome": 5.1,
                 "kiq": 3.1, "experience": 5.2, "resources": 3.4, "assessment": 2.6, "refl": 1.6}
# Lesson plan: "sample" = client sample (Grade 7 Visual Arts); "spec" = master-prompt layout (extra TERM/WEEK table, lesson title, named steps)
DEFAULT_LESSON_LAYOUT = os.environ.get("NEXUS_LESSON_LAYOUT", "sample")
DEFAULT_SCHEME_LAYOUT = os.environ.get("NEXUS_SCHEME_LAYOUT", "sample")

LLM_MODEL = os.environ.get("NEXUS_LLM_MODEL", "claude-sonnet-5-5")
LLM_API_KEY_ENV = "ANTHROPIC_API_KEY"
