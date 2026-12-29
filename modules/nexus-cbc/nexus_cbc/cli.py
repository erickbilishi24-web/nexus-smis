"""Command line interface (also the reference for the NEXUS SMIS service calls).
  python -m nexus_cbc.cli ingest curriculum.zip
  python -m nexus_cbc.cli generate-units --grade 7 --area Mathematics [--provider reviewed|llm|heuristic]
  python -m nexus_cbc.cli scheme --school school.json --grade 7 --area Mathematics --term 1
  python -m nexus_cbc.cli lesson-plan --school school.json --scheme 1 --row 4
  python -m nexus_cbc.cli export --doc 2 --format pdf          (explicit export)
  python -m nexus_cbc.cli approve --doc 2                      (explicit approval)
"""
import argparse, json, sys
from . import db, ingest, curriculum, units, service, school as S, content as K


def main(argv=None):
    ap = argparse.ArgumentParser(prog="nexus_cbc")
    ap.add_argument("--db", default=None); ap.add_argument("--out", default="data/out")
    ap.add_argument("--user", default="T1"); ap.add_argument("--school-id", default="SCH1"); ap.add_argument("--role", default="teacher")
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("ingest"); p.add_argument("source")
    p = sp.add_parser("list")
    p = sp.add_parser("generate-units"); p.add_argument("--grade", required=True); p.add_argument("--area", required=True)
    p.add_argument("--provider", default="reviewed", choices=["reviewed", "llm", "heuristic"]); p.add_argument("--reviewed-dir", default="data/reviewed"); p.add_argument("--replace", action="store_true")
    p = sp.add_parser("approve-units"); p.add_argument("--grade", required=True); p.add_argument("--area", required=True); p.add_argument("--by", required=True)
    for n in ("scheme",):
        p = sp.add_parser(n); p.add_argument("--school", required=True); p.add_argument("--grade", required=True); p.add_argument("--area", required=True); p.add_argument("--term", type=int, required=True)
    for n in ("lesson-plan", "notes", "assessment", "progress"):
        p = sp.add_parser(n); p.add_argument("--school", required=True); p.add_argument("--scheme", type=int, required=True); p.add_argument("--row", type=int, required=True)
    p = sp.add_parser("records"); p.add_argument("--school", required=True); p.add_argument("--scheme", type=int, required=True)
    p = sp.add_parser("export"); p.add_argument("--doc", type=int, required=True); p.add_argument("--format", default="docx", choices=["docx", "pdf"])
    p = sp.add_parser("approve"); p.add_argument("--doc", type=int, required=True)
    p = sp.add_parser("history"); p.add_argument("--doc", type=int, required=True)
    a = ap.parse_args(argv)
    con = db.connect(a.db)
    user = service.User(a.user, a.school_id, a.role, a.user)
    if a.cmd == "ingest":
        r = ingest.ingest(a.source, con, report_dir=a.out); print(ingest.render_report(r))
    elif a.cmd == "list":
        for d in curriculum.list_documents(con): print(d)
    elif a.cmd == "generate-units":
        doc = curriculum.find_document(con, a.grade, a.area)
        prov = {"reviewed": lambda: units.ReviewedFileProvider(a.reviewed_dir), "heuristic": units.HeuristicProvider, "llm": units.LLMProvider}[a.provider]()
        rep = service.generate_units(con, doc["id"], prov, replace=a.replace, fallback=units.HeuristicProvider())
        md = service.coverage_report_md(rep, a.grade, doc["learning_area"]); print(md)
        open(f"{a.out}/coverage_report_G{a.grade}_{doc['learning_area'].replace(' ', '_')}.md", "w").write(md)
    elif a.cmd == "approve-units":
        doc = curriculum.find_document(con, a.grade, a.area)
        for c in curriculum.sub_strands(con, doc["id"]): units.approve_units(con, c["id"], a.by)
        print("units approved by", a.by)
    elif a.cmd in ("scheme", "lesson-plan", "notes", "assessment", "progress", "records"):
        sc = S.SchoolContext.from_json(a.school)
        if a.cmd == "scheme": print(service.generate_scheme(con, user, sc, a.grade, a.area, a.term))
        elif a.cmd == "lesson-plan": print(service.generate_lesson_plan(con, user, sc, a.scheme, a.row))
        elif a.cmd == "notes": print(service.generate_notes(con, user, sc, a.scheme, a.row))
        elif a.cmd == "assessment": print(service.generate_assessment(con, user, sc, a.scheme, a.row))
        elif a.cmd == "progress": print(service.generate_progress(con, user, sc, a.scheme, a.row))
        else: print(service.generate_records(con, user, sc, a.scheme))
    elif a.cmd == "export": print(service.export(con, user, a.doc, a.out, a.format))
    elif a.cmd == "approve": print(service.approve_document(con, user, a.doc))
    elif a.cmd == "history":
        for h in service.history(con, user, a.doc): print(h)


if __name__ == "__main__":
    main()
