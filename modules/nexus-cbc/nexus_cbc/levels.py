"""Learning areas in force from 2024 (KICD / Ministry of Education rationalisation, following the PWPER report).

Pre-Primary: 5 areas; Lower Primary: 7; Upper Primary: 8; Junior School: 9; Senior School: core subjects plus the pathway subjects.
Areas that were merged or dropped (e.g. Home Science, Health Education, Life Skills, Business Studies, Visual/Performing Arts, Physical
Education at Junior level) are RETIRED: their designs stay in the library but are not offered when generating documents.
Names must match the canonical names produced by identify.py. Edit this file when KICD changes the framework again."""

LEVELS = [
    ("Pre-Primary (PP1-PP2)", ["PP1", "PP2"]),
    ("Lower Primary (Grades 1-3)", ["1", "2", "3"]),
    ("Upper Primary (Grades 4-6)", ["4", "5", "6"]),
    ("Junior School (Grades 7-9)", ["7", "8", "9"]),
    ("Senior School (Grades 10-12)", ["10", "11", "12"]),
]

RE = ["Christian Religious Education", "Islamic Religious Education", "Hindu Religious Education"]
OPT_LANG = ["Arabic", "French", "German", "Mandarin Chinese", "Indigenous Languages"]

ACTIVE = {
    "Pre-Primary (PP1-PP2)": ["Language Activities", "Mathematical Activities", "Creative Activities", "Environmental Activities", "Religious Education Activities"],
    "Lower Primary (Grades 1-3)": ["Indigenous Languages", "Kiswahili Activities", "English Language Activities", "Mathematical Activities",
                                   *RE, "Environmental Activities", "Creative Activities"],
    "Upper Primary (Grades 4-6)": ["English", "Kiswahili", "Mathematics", *RE, "Science and Technology", "Agriculture and Nutrition", "Social Studies", "Creative Arts"],
    "Junior School (Grades 7-9)": ["English", "Kiswahili", "Mathematics", *RE, "Social Studies", "Integrated Science", "Pre-Technical Studies",
                                   "Agriculture and Nutrition", "Creative Arts and Sports"],
    "Senior School (Grades 10-12)": [
        "English", "Kiswahili Lugha", "Physical Education", "Community Service Learning", "Information and Communication Technology",
        "Essential Mathematics", "Core Mathematics", "Mathematics",
        "Biology", "Chemistry", "Physics", "General Science", "Agriculture", "Computer Studies", "Home Science",
        "Aviation Technology", "Building Construction", "Electrical Technology", "Metal Technology", "Power Mechanics", "Wood Technology", "Media Technology", "Marine and Fisheries Technology",
        "Literature in English", "Fasihi ya Kiswahili", "Indigenous Languages", "Arabic", "French", "German", "Mandarin Chinese", "Sign Language",
        *RE, "Business Studies", "History and Citizenship", "Geography",
        "Sports and Recreation", "Music and Dance", "Theatre and Film", "Fine Arts"],
}
# optional languages offered alongside the nine Junior School areas (their designs were issued with the rationalised set)
OPTIONAL = {"Junior School (Grades 7-9)": OPT_LANG}


def level_of(grade):
    g = str(grade).upper()
    return next((n for n, gs in LEVELS if g in gs), None)


def catalogue():
    """{level: {"grades": [...], "areas": [{"name", "optional"}]}} - what the selector offers for each level."""
    out = {}
    for n, gs in LEVELS:
        opt = set(OPTIONAL.get(n, []))
        out[n] = {"grades": gs, "areas": [{"name": a, "optional": False} for a in ACTIVE[n]] + [{"name": a, "optional": True} for a in OPTIONAL.get(n, [])]}
    return out


# Merged or dropped by the 2024 rationalisation. Designs stay in the library, but are not offered for new documents.
RETIRED = {
    "Pre-Primary (PP1-PP2)": ["Pre-Primary"],      # the single combined design; ingestion now stores it as its five learning activities
    "Lower Primary (Grades 1-3)": ["Hygiene and Nutrition Activities", "Movement and Creative Activities", "Movement Activities"],
    "Upper Primary (Grades 4-6)": ["Home Science", "Music", "Physical and Health Education", "Physical Education", "German", "Mandarin Chinese", "French", "Arabic",
                                   "Indigenous Languages", "Visual Arts", "Performing Arts"],
    "Junior School (Grades 7-9)": ["Agriculture", "Business Studies", "Computer Science", "Health Education", "Home Science", "Life Skills Education", "Physical Education",
                                   "Visual Arts", "Performing Arts", "Music", "Sports and Physical Education"],
}


def is_active(grade, area):
    """True unless the area was retired at that level. An area the module has never seen stays available (nothing is hidden by guesswork)."""
    n = level_of(grade)
    return area not in RETIRED.get(n, [])
