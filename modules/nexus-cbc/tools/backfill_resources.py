"""python tools/backfill_resources.py DB.sqlite PDF_ROOT  - fill learning resources of already-ingested designs from their appendices."""
import sys, os; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from nexus_cbc import db
from nexus_cbc.learn import appendix
con = db.connect(sys.argv[1]); print(appendix.backfill(con, sys.argv[2]), "designs updated")
