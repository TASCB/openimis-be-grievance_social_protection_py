from types import SimpleNamespace
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, override_settings
from rest_framework.test import APIRequestFactory, force_authenticate

from grievance_social_protection import views

TICKET = SimpleNamespace(id="t-1", is_deleted=False)


def _user():
    return SimpleNamespace(is_authenticated=True, is_anonymous=False, has_perms=lambda perms: True,
                           username="staff", id="u-1")


class AttachmentLocationTest(SimpleTestCase):
    """Downloading or uploading a grievance's files needs its place within the user's locations."""

    factory = APIRequestFactory()

    def _download(self, within):
        attachment = SimpleNamespace(id="a-1", ticket=TICKET, url="missing.png", filename="a.png",
                                     mime_type="image/png")
        objects = mock.MagicMock()
        objects.filter.return_value.filter.return_value.first.return_value = attachment
        request = self.factory.get("/api/grievance/attach", {"id": "a-1"})
        force_authenticate(request, user=_user())
        with mock.patch.object(views.TicketAttachment, "objects", objects), \
                mock.patch.object(views, "_within_location", return_value=within) as check, \
                mock.patch.object(views, "_attachments_root", return_value="/nowhere"):
            response = views.attach(request)
        return response, check

    def test_download_outside_the_users_locations_is_refused(self):
        response, check = self._download(within=False)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.data, {"error": views.OUTSIDE_LOCATION})
        self.assertIs(check.call_args.args[1], TICKET)

    def test_download_within_the_users_locations_goes_on(self):
        # the file does not exist here, so it goes on to "not found"
        response, _ = self._download(within=True)
        self.assertEqual(response.status_code, 404)

    def _upload(self, within):
        tickets = mock.MagicMock()
        tickets.filter.return_value.first.return_value = TICKET
        request = self.factory.post(
            "/api/grievance/upload",
            {"ticket_uuid": "t-1", "files": SimpleUploadedFile("a.png", b"x", content_type="image/png")},
            format="multipart",
        )
        force_authenticate(request, user=_user())
        with mock.patch.object(views.Ticket, "objects", tickets), \
                mock.patch.object(views, "_within_location", return_value=within), \
                mock.patch.object(views, "_attachments_root", return_value=None):
            return views.upload(request)

    def test_upload_outside_the_users_locations_is_refused_before_anything_is_stored(self):
        response = self._upload(within=False)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.data, {"error": views.OUTSIDE_LOCATION})

    def test_upload_within_the_users_locations_goes_on(self):
        # no storage here, so it goes on to the storage error
        self.assertEqual(self._upload(within=True).status_code, 500)
