from django.test import TestCase

from core.test_helpers import LogInHelper
from grievance_social_protection.models import Ticket
from grievance_social_protection.services import CommentService, TicketService
from grievance_social_protection.tests.test_helpers import (
    create_ticket,
    ensure_default_category,
)


class TicketWorkStatusTest(TestCase):
    """Working on a Received/Open ticket moves it to In progress."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user = LogInHelper().get_or_create_user_api()
        ensure_default_category(cls.user)

    def _ticket(self, status):
        ticket = create_ticket(self.user)
        if ticket.status != status:
            ticket.status = status
            ticket.save(user=self.user)
        return ticket

    def _update(self, ticket, **changes):
        payload = {
            "id": ticket.id,
            "title": ticket.title,
            "category": ticket.category,
            "status": ticket.status,
            **changes,
        }
        result = TicketService(self.user).update(payload)
        self.assertTrue(result.get("success"), result)
        return Ticket.objects.get(id=ticket.id)

    def test_assigning_staff_moves_received_ticket_to_in_progress(self):
        ticket = self._ticket(Ticket.TicketStatus.RECEIVED)
        updated = self._update(ticket, attending_staff_id=self.user.id)
        self.assertEqual(updated.status, Ticket.TicketStatus.IN_PROGRESS)
        self.assertEqual(updated.attending_staff_id, self.user.id)

    def test_editing_open_ticket_moves_it_to_in_progress(self):
        ticket = self._ticket(Ticket.TicketStatus.OPEN)
        updated = self._update(ticket, priority="High")
        self.assertEqual(updated.status, Ticket.TicketStatus.IN_PROGRESS)

    def test_explicit_status_choice_is_kept(self):
        ticket = self._ticket(Ticket.TicketStatus.RECEIVED)
        updated = self._update(ticket, status=Ticket.TicketStatus.OPEN)
        self.assertEqual(updated.status, Ticket.TicketStatus.OPEN)

    def test_resolved_ticket_is_not_moved_back(self):
        ticket = self._ticket(Ticket.TicketStatus.RESOLVED)
        updated = self._update(ticket, priority="High")
        self.assertEqual(updated.status, Ticket.TicketStatus.RESOLVED)

    def test_comment_moves_received_ticket_to_in_progress(self):
        ticket = self._ticket(Ticket.TicketStatus.RECEIVED)
        result = CommentService(self.user).create(
            {
                "ticket_id": ticket.id,
                "comment": "Called the beneficiary",
                "commenter_type": "user",
                "commenter_id": str(self.user.id),
            }
        )
        self.assertTrue(result.get("success"), result)
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, Ticket.TicketStatus.IN_PROGRESS)
