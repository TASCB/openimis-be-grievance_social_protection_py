"""
Split actions out of the broad grievance rights.

- 127008 assign: choose or change a grievance's handler (was 127002 edit)
- 127009 reopen: reopen a closed or resolved grievance (was 127002 edit)
- The setup lists get one right per list and action (were 127000 view, 127001 add, 127002 edit and
  127003 delete, which also covered grievances):

  | List       | View   | Create | Edit   | Delete |
  |------------|--------|--------|--------|--------|
  | Categories | 127100 | 127101 | 127102 | 127103 |
  | Types      | 127110 | 127111 | 127112 | 127113 |
  | Channels   | 127120 | 127121 | 127122 | 127123 |

Each role keeps what it could do before: a role gets a new right when it held the old right that
allowed that action. Take the new rights away from roles that should not have them afterwards.
"""
from django.db import migrations

VIEW, ADD, EDIT, DELETE = 127000, 127001, 127002, 127003
ASSIGN, REOPEN = 127008, 127009
SETUP_LISTS = (127100, 127110, 127120)  # each list's view right; create, edit, delete follow it

GRANTS = [(ASSIGN, EDIT), (REOPEN, EDIT)] + [
    (base + offset, source)
    for base in SETUP_LISTS
    for offset, source in enumerate((VIEW, ADD, EDIT, DELETE))
]
NEW_RIGHTS = [new for new, _ in GRANTS]


def _grant(cursor, new_right, source_right):
    cursor.execute(
        """
        INSERT INTO "tblRoleRight" ("RoleID", "RightID", "ValidityFrom", "AuditUserId")
        SELECT DISTINCT r."RoleID", %s, NOW(), 1
        FROM "tblRole" r
        JOIN "tblRoleRight" src ON src."RoleID" = r."RoleID" AND src."ValidityTo" IS NULL
        WHERE r."ValidityTo" IS NULL AND src."RightID" = %s
          AND NOT EXISTS (
              SELECT 1 FROM "tblRoleRight" x
              WHERE x."RoleID" = r."RoleID" AND x."RightID" = %s AND x."ValidityTo" IS NULL
          )
        """,
        [new_right, source_right, new_right],
    )


def grant(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        for new_right, source_right in GRANTS:
            _grant(cursor, new_right, source_right)


def revoke(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute('DELETE FROM "tblRoleRight" WHERE "RightID" = ANY(%s)', [NEW_RIGHTS])


class Migration(migrations.Migration):

    dependencies = [
        ('grievance_social_protection', '0030_setup_codes'),
    ]

    operations = [migrations.RunPython(grant, revoke)]
