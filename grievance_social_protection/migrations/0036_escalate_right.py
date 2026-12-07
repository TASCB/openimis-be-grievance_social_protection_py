"""
Escalating a grievance by hand (127012) goes to the roles that can assign a handler (127008): supervisors who
see a grievance is stuck. The owners' rights (127013 region, 127014 HQ) go to no role yet: who handles
escalations is still to be agreed; until then the daily job escalates but notifies no owner.
"""
from django.db import migrations

ASSIGN, ESCALATE = 127008, 127012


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
            [ESCALATE, ASSIGN, ESCALATE],
        )


def revoke(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute('DELETE FROM "tblRoleRight" WHERE "RightID" = %s', [ESCALATE])


class Migration(migrations.Migration):

    dependencies = [
        ('grievance_social_protection', '0035_ticket_escalation'),
    ]

    operations = [migrations.RunPython(grant, revoke)]
