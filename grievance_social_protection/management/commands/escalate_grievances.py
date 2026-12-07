from django.core.management.base import BaseCommand

from grievance_social_protection.tasks import escalate_overdue_grievances


class Command(BaseCommand):
    help = (
        "Escalates unresolved grievances past their deadline (district -> region -> TASAF HQ) and warns "
        "handlers of deadlines coming up. Meant to run once a day (cron, or the scheduler's job)."
    )

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="List what would happen; change nothing.")

    def handle(self, *args, **options):
        done = escalate_overdue_grievances(dry_run=options["dry_run"])
        for entry in done["escalated"]:
            self.stdout.write(f"escalate {entry['code']} to {entry['to']}")
        for entry in done["warned"]:
            self.stdout.write(f"warn the handler of {entry['code']}: deadline {entry['deadline']}")
        prefix = "Would escalate" if options["dry_run"] else "Escalated"
        self.stdout.write(f"{prefix} {len(done['escalated'])}, warned {len(done['warned'])}.")
