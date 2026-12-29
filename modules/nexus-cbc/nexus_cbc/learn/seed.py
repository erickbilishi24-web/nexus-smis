"""Seed knowledge: header wordings used by KICD designs (observed in the supplied corpus) -> role.
This is only the *starting* training set; train.py adds every header seen in new designs and every correction."""
ROLES = ["strand", "substrand", "slo", "experience", "kiq", "lessons", "other"]

HEADERS = {
    "strand": ["Strand", "Strands", "STRAND", "STRANDS", "Strand 1.0 LISTENING AND SPEAKING", "Theme", "Strand / Theme", "S/N STRANDS", "Learning strand"],
    "substrand": ["Sub strand", "Sub-strand", "Sub Strand", "SUB STRAND", "Sub strands", "Sub Strands", "SUB-STRANDS", "SUB STRAND", "Substrand", "Sub-strand/Topic",
                  "Topic", "SUB", "Sub strand (number of lessons)", "Sub-strand and number of lessons"],
    "slo": ["Specific Learning Outcomes", "Specific learning outcomes", "SPECIFIC LEARNING OUTCOMES", "Specific Learning outcomes", "Specific Learning Outcome(s)",
            "Specific learning outcomes (SLOs)", "Learning outcomes", "Specific Learning Outcomes By the end of the sub strand", "SPECIFIC LEARNING OUTCOMES (SLOs)",
            "Outcomes", "Specific Learning Outcomes:"],
    "experience": ["Suggested Learning Experiences", "Learning Experiences", "Suggested learning experiences", "SUGGESTED LEARNING EXPERIENCES", "Suggested Learning Activities",
                   "Learning activities", "Suggested activities", "Suggested learning experience(s)", "LEARNING EXPERIENCES", "Learning Experiences The learner is guided to"],
    "kiq": ["Key Inquiry Question(s)", "Key inquiry questions", "Key Inquiry Questions", "Key inquiry Question(s)", "Key Inquiry Question (S)", "KEY INQUIRY QUESTIONS",
            "Key Inquiry Question", "Keying questions", "Key inquiry question(s)", "Inquiry questions", "Key Inquiry Question(s) :", "KEY INQUIRY QUESTION(S)"],
    "lessons": ["Number of lessons", "Suggested number of lessons", "No. of lessons", "Lessons", "Time allocation", "Suggested time", "Number of Lessons"],
    "other": ["Assessment", "Suggested Assessment", "Assessment Methods", "Suggested Assessment Methods", "Resources", "Suggested Learning Resources", "Remarks", "#", "S/N", "No.",
              "Indicator", "Exceeds Expectations", "Meets Expectations", "Approaches Expectations", "Below Expectations", "Exceeding expectation", "Meeting expectation",
              "Approaching expectation", "Below expectation", "Level", "Ability", "Core Competencies", "Values", "Page", "Contents", "Appendix", "Non-formal activities",
              "Suggested Non-Formal Activities to Support Learning", "Reflection", "Week", "Term", "Activity", "Description"],
}

# regular words that open each role's header (used to anchor header cells in borderless / OCR tables)
HEADER_STARTERS = {"strand": {"strand", "strands"}, "substrand": {"sub", "substrand", "sub-strand", "substrands", "sub-strands"},
                   "slo": {"specific", "outcomes"}, "experience": {"suggested", "learning"}, "kiq": {"key", "keying", "inquiry"}, "lessons": {"lessons"}}
