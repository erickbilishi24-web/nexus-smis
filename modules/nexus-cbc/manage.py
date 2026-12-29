"""Administration: python manage.py create-user SCHOOL USER "Full Name" ROLE [password]   (roles: teacher | admin | curriculum_admin)"""
import sys, getpass
from nexus_cbc import db, auth
if __name__ == "__main__":
    if len(sys.argv) < 6 or sys.argv[1] != "create-user":
        print(__doc__); sys.exit(1)
    _, _, school, user, name, role = sys.argv[:6]
    pw = sys.argv[6] if len(sys.argv) > 6 else getpass.getpass("Password: ")
    auth.create_user(db.connect(), school, user, name, role, pw); print("created", user, role)
