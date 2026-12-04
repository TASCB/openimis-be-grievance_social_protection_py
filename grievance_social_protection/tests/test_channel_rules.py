from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from grievance_social_protection import channel_rules
from grievance_social_protection.channel_rules import (
    channel_uuid,
    clean_channel_name,
    is_protected_channel,
    require_channel_editable,
    require_channels_deletable,
)

UUID = "3f1c2b8e-6a0d-4a5e-9a51-1f1e4b8a2c10"


def channels(*rows):
    """Stand-in for GrievanceChannel.objects: filter() returns these rows whatever is asked."""
    queryset = MagicMock()
    queryset.first.return_value = rows[0] if rows else None
    queryset.exclude.return_value = queryset
    queryset.__iter__.return_value = iter(rows)
    return patch.object(channel_rules.GrievanceChannel, "objects", MagicMock(filter=MagicMock(return_value=queryset)))


class ChannelRulesTestCase(SimpleTestCase):
    def test_web_mobile_app_and_ussd_are_protected_whatever_the_case(self):
        for name in ("Web", "web", " Mobile app ", "MOBILE APP", "USSD", "ussd"):
            with self.subTest(name=name):
                self.assertTrue(is_protected_channel(SimpleNamespace(name=name)))
        self.assertFalse(is_protected_channel(SimpleNamespace(name="Call center")))

    def test_a_name_in_use_is_refused_ignoring_case_and_spaces(self):
        with channels(SimpleNamespace(name="Call center", is_deleted=False)):
            with self.assertRaisesMessage(ValidationError, "already exists"):
                clean_channel_name("  call CENTER ")

    def test_a_deleted_channel_name_is_refused_with_its_own_message(self):
        with channels(SimpleNamespace(name="Fax", is_deleted=True)):
            with self.assertRaisesMessage(ValidationError, "deleted channel"):
                clean_channel_name("fax")

    def test_a_free_name_is_trimmed(self):
        with channels():
            self.assertEqual(clean_channel_name("  Radio "), "Radio")
        with self.assertRaises(ValidationError):
            clean_channel_name("   ")

    def test_default_channels_cannot_be_edited_or_deleted(self):
        with channels(SimpleNamespace(name="Web")):
            with self.assertRaisesMessage(ValidationError, "cannot be changed"):
                require_channel_editable(UUID)
            with self.assertRaisesMessage(ValidationError, "cannot be deleted"):
                require_channels_deletable([UUID])

    def test_other_channels_can_be_edited_and_deleted(self):
        with channels(SimpleNamespace(name="Walk-in")):
            require_channel_editable(UUID)
            require_channels_deletable([UUID])

    def test_relay_ids_are_unwrapped(self):
        import base64

        relay = base64.b64encode(f"GrievanceChannelGQL:{UUID}".encode()).decode()
        self.assertEqual(channel_uuid(relay), UUID)
        self.assertEqual(channel_uuid(UUID), UUID)
