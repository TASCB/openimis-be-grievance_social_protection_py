"""
Give every grievance report its own right, and the dashboard one too (all were behind 127000 view):

| Right  | Opens                    | Right  | Opens                    |
|--------|--------------------------|--------|--------------------------|
| 127200 | Dashboard                | 127208 | Status by channel        |
| 127201 | Summary                  | 127209 | Status by PAA            |
| 127202 | Trend                    | 127210 | PAA summary              |
| 127203 | By category              | 127211 | PAAs without grievances  |
| 127204 | By channel               | 127212 | Closure timeline         |
| 127205 | Resolution status        | 127213 | Closure timeline by PAA  |
| 127206 | Status by type           | 127214 | Overdue by PAA           |
| 127207 | Status by category       | 127215 | Custom                   |

Each role that held 127000 gets all of them, so nobody loses a report. Take them away from roles that
should not see a report afterwards.
"""
from django.db import migrations

VIEW = 127000
REPORT_RIGHTS = list(range(127200, 127216))


def grant(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO "tblRoleRight" ("RoleID", "RightID", "ValidityFrom", "AuditUserId")
            SELECT DISTINCT r."RoleID", n.right_id, NOW(), 1
            FROM "tblRole" r
            JOIN "tblRoleRight" src ON src."RoleID" = r."RoleID" AND src."ValidityTo" IS NULL
            CROSS JOIN UNNEST(%s::int[]) AS n(right_id)
            WHERE r."ValidityTo" IS NULL AND src."RightID" = %s
              AND NOT EXISTS (
                  SELECT 1 FROM "tblRoleRight" x
                  WHERE x."RoleID" = r."RoleID" AND x."RightID" = n.right_id AND x."ValidityTo" IS NULL
              )
            """,
            [REPORT_RIGHTS, VIEW],
        )


def revoke(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute('DELETE FROM "tblRoleRight" WHERE "RightID" = ANY(%s)', [REPORT_RIGHTS])


class Migration(migrations.Migration):

    dependencies = [
        ('grievance_social_protection', '0031_split_update_rights'),
    ]

    operations = [migrations.RunPython(grant, revoke)]
