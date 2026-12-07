from types import SimpleNamespace
from unittest.mock import patch

from django.core.exceptions import PermissionDenied
from django.test import SimpleTestCase

from core.gql.gql_mutations.base_mutation import (
    BaseHistoryModelCreateMutationMixin,
    BaseHistoryModelDeleteMutationMixin,
    BaseHistoryModelUpdateMutationMixin,
    BaseMutation,
)
from grievance_social_protection import gql_mutations
from grievance_social_protection.gql_mutations import (
    CloseTicketMutation,
    CreateGrievanceCategoryMutation,
    CreateGrievanceChannelMutation,
    CreateGrievanceTypeMutation,
    CreateTicketMutation,
    DeleteGrievanceCategoryMutation,
    DeleteGrievanceChannelMutation,
    DeleteGrievanceTypeMutation,
    ReopenTicketMutation,
    UpdateGrievanceCategoryMutation,
    UpdateGrievanceChannelMutation,
    UpdateGrievanceTypeMutation,
    UpdateTicketMutation,
    _require_assign_if_handler_changes,
)
from grievance_social_protection.schema import _require_setup_list_access, can_access_grievance_config

HANDLER = "11111111-1111-1111-1111-111111111111"
OTHER = "22222222-2222-2222-2222-222222222222"
TICKET_ID = "00000000-0000-0000-0000-000000000000"

# mutation, the right it needs: one per list and action
SETUP_MUTATIONS = (
    (CreateGrievanceCategoryMutation, 127101), (UpdateGrievanceCategoryMutation, 127102),
    (DeleteGrievanceCategoryMutation, 127103),
    (CreateGrievanceTypeMutation, 127111), (UpdateGrievanceTypeMutation, 127112),
    (DeleteGrievanceTypeMutation, 127113),
    (CreateGrievanceChannelMutation, 127121), (UpdateGrievanceChannelMutation, 127122),
    (DeleteGrievanceChannelMutation, 127123),
)
ALL_SETUP_RIGHTS = [right for _, right in SETUP_MUTATIONS] + [127100, 127110, 127120]


class UserWithRights:
    is_authenticated = True

    def __init__(self, *rights):
        self.id = None
        self.rights = {int(right) for right in rights}

    def has_perms(self, permissions):
        return all(int(permission) in self.rights for permission in permissions)


def stored_ticket(handler=HANDLER, status="IN_PROGRESS"):
    return SimpleNamespace(id=TICKET_ID, attending_staff_id=handler, priority="Low", flags=None, status=status)


class AssignRightTestCase(SimpleTestCase):
    editor = UserWithRights(127000, 127002)
    assigner = UserWithRights(127000, 127002, 127008)

    def test_choosing_a_handler_needs_the_assign_right(self):
        with self.assertRaises(PermissionDenied):
            _require_assign_if_handler_changes(self.editor, stored_ticket(None), attending_staff_id=HANDLER)
        _require_assign_if_handler_changes(self.assigner, stored_ticket(None), attending_staff_id=HANDLER)

    def test_changing_or_removing_the_handler_needs_the_assign_right(self):
        for requested in (OTHER, None):
            with self.subTest(requested=requested):
                with self.assertRaises(PermissionDenied):
                    _require_assign_if_handler_changes(
                        self.editor, stored_ticket(), attending_staff_id=requested)
                _require_assign_if_handler_changes(
                    self.assigner, stored_ticket(), attending_staff_id=requested)

    def test_edits_that_keep_the_handler_need_only_update(self):
        _require_assign_if_handler_changes(self.editor, stored_ticket(), title="New title")
        _require_assign_if_handler_changes(self.editor, stored_ticket(), attending_staff_id=HANDLER)

    def test_update_mutation_checks_the_assign_right(self):
        with patch.object(gql_mutations, "_require_ticket_access", return_value=stored_ticket()):
            UpdateTicketMutation._authorize_update(self.editor, id=TICKET_ID, title="Edit only")
            with self.assertRaises(PermissionDenied):
                UpdateTicketMutation._authorize_update(self.editor, id=TICKET_ID, attending_staff_id=OTHER)
            UpdateTicketMutation._authorize_update(self.assigner, id=TICKET_ID, attending_staff_id=OTHER)

    def test_filing_with_a_handler_needs_the_assign_right(self):
        CreateTicketMutation._authorize_create(UserWithRights(127001))
        with self.assertRaises(PermissionDenied):
            CreateTicketMutation._authorize_create(UserWithRights(127001), attending_staff_id=HANDLER)
        CreateTicketMutation._authorize_create(UserWithRights(127001, 127008), attending_staff_id=HANDLER)

    def test_closing_cannot_slip_in_a_new_handler(self):
        closer = UserWithRights(127000, 127006, 127011)
        info = SimpleNamespace(context=SimpleNamespace(user=closer))
        with patch.object(gql_mutations, "_require_ticket_access", return_value=stored_ticket()), \
                patch.object(BaseMutation, "mutate_and_get_payload", return_value="authorized"):
            self.assertEqual(
                CloseTicketMutation.mutate_and_get_payload(None, info, id=TICKET_ID, comment="Done"),
                "authorized",
            )
            with self.assertRaises(PermissionDenied):
                CloseTicketMutation.mutate_and_get_payload(
                    None, info, id=TICKET_ID, comment="Done", attending_staff_id=OTHER)


class ReopenRightTestCase(SimpleTestCase):
    def _reopen(self, user):
        info = SimpleNamespace(context=SimpleNamespace(user=user))
        with patch.object(gql_mutations, "_require_ticket_access", return_value=stored_ticket(status="CLOSED")), \
                patch.object(BaseMutation, "mutate_and_get_payload", return_value="authorized"):
            return ReopenTicketMutation.mutate_and_get_payload(None, info, id=TICKET_ID)

    def test_update_right_alone_no_longer_reopens(self):
        with self.assertRaises(PermissionDenied):
            self._reopen(UserWithRights(127000, 127002))

    def test_reopen_right_reopens(self):
        self.assertEqual(self._reopen(UserWithRights(127000, 127009)), "authorized")


class SetupRightsTestCase(SimpleTestCase):
    def _validate(self, mutation, user):
        # skip the mixins' own authentication check: only the grievance right is under test here
        with patch.object(BaseHistoryModelCreateMutationMixin, "_validate_mutation", return_value=None), \
                patch.object(BaseHistoryModelUpdateMutationMixin, "_validate_mutation", return_value=None), \
                patch.object(BaseHistoryModelDeleteMutationMixin, "_validate_mutation", return_value=None), \
                patch.object(gql_mutations, "clean_channel_name"), \
                patch.object(gql_mutations, "require_channel_editable"), \
                patch.object(gql_mutations, "require_channels_deletable"):
            # the channel name rules are tested in test_channel_rules
            mutation._validate_mutation(user, ids=[])

    def test_ticket_rights_no_longer_manage_setup(self):
        filer = UserWithRights(127000, 127001, 127002, 127003)
        for mutation, _ in SETUP_MUTATIONS:
            with self.subTest(mutation=mutation.__name__):
                with self.assertRaises(PermissionDenied):
                    self._validate(mutation, filer)

    def test_each_mutation_needs_exactly_its_own_right(self):
        for mutation, right in SETUP_MUTATIONS:
            with self.subTest(mutation=mutation.__name__):
                self._validate(mutation, UserWithRights(right))
                others = UserWithRights(*(r for r in ALL_SETUP_RIGHTS if r != right))
                with self.assertRaises(PermissionDenied):
                    self._validate(mutation, others)

    def test_any_setup_right_opens_the_setup_config(self):
        for right in ALL_SETUP_RIGHTS:
            with self.subTest(right=right):
                self.assertTrue(can_access_grievance_config(UserWithRights(right)))

    def test_who_reads_each_list(self):
        cases = [
            ("categories", 127000, True), ("categories", 127100, True), ("categories", 127111, True),
            ("categories", 127120, False),
            ("types", 127000, True), ("types", 127113, True), ("types", 127100, False),
            ("channels", 127000, True), ("channels", 127122, True), ("channels", 127110, False),
        ]
        for name, right, allowed in cases:
            with self.subTest(list=name, right=right):
                if allowed:
                    _require_setup_list_access(UserWithRights(right), name)
                else:
                    with self.assertRaises(PermissionDenied):
                        _require_setup_list_access(UserWithRights(right), name)
