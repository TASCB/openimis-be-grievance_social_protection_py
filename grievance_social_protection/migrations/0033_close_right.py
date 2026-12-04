"""
Split closing out of the resolve right (127006):

- 127006 resolve: In progress -> Resolved, with what was done and the outcome (handlers)
- 127011 confirm and close: Resolved -> Closed with the complainant's confirmation, and sending a
  resolution back to In progress (supervisors, closure approvers). A direct close from In progress
  needs both rights.

Each role that held 127006 gets 127011, so nobody loses the close button. Take 127011 away from
handlers who should resolve only.
"""
from django.db import migrations

RESOLVE, CLOSE = 127006, 127011


def grant(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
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
            [CLOSE, RESOLVE, CLOSE],
        )


def revoke(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute('DELETE FROM "tblRoleRight" WHERE "RightID" = %s', [CLOSE])


class Migration(migrations.Migration):

    dependencies = [
        ('grievance_social_protection', '0032_report_rights'),
    ]

    operations = [migrations.RunPython(grant, revoke)]
