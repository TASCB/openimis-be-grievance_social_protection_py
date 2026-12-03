from types import SimpleNamespace
from unittest.mock import patch

from django.core.exceptions import PermissionDenied
from django.test import SimpleTestCase

from grievance_social_protection import gql_queries
from grievance_social_protection.apps import DEFAULT_CFG, REPORT_PERMISSION_FIELDS
from grievance_social_protection.gql_queries import (
    can_view_any_report,
    resolve_grievance_dashboard_sections,
    resolve_grievance_report_rows,
)
from grievance_social_protection.schema import _require_location_filter_access

REPORT_RIGHTS = {report: int(DEFAULT_CFG[field][0]) for report, field in REPORT_PERMISSION_FIELDS.items()}
DASHBOARD = 127200


class UserWithRights:
    is_authenticated = True

    def __init__(self, *rights):
        self.id = None
        self.rights = {int(right) for right in rights}

    def has_perms(self, permissions):
        return all(int(permission) in self.rights for permission in permissions)


def info_for(user):
    return SimpleNamespace(context=SimpleNamespace(user=user))


class ReportRightsTestCase(SimpleTestCase):
    def setUp(self):
        # no database: an empty ticket list, and each report's rows are just its name
        patches = [
            patch.object(gql_queries, "_report_tickets", return_value=[]),
            patch.object(gql_queries, "_build_report_rows", side_effect=lambda report, *a, **k: [report]),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def test_report_rights_are_listed_for_the_roles_page(self):
        # core lists only top-level DEFAULT_CFG keys ending in _perms whose value is a list
        for report, field in REPORT_PERMISSION_FIELDS.items():
            with self.subTest(report=report):
                self.assertTrue(field.endswith("_perms"))
                self.assertIsInstance(DEFAULT_CFG[field], list)

    def test_every_report_has_its_own_right(self):
        self.assertEqual(len(REPORT_RIGHTS), 15)
        self.assertEqual(len(set(REPORT_RIGHTS.values())), 15)
        self.assertNotIn(DASHBOARD, REPORT_RIGHTS.values())

    def test_each_report_opens_with_exactly_its_own_right(self):
        everything_else = set(REPORT_RIGHTS.values()) | {127000, DASHBOARD}
        for report, right in REPORT_RIGHTS.items():
            with self.subTest(report=report):
                self.assertEqual(resolve_grievance_report_rows(info_for(UserWithRights(right)), report), [report])
                with self.assertRaises(PermissionDenied):
                    resolve_grievance_report_rows(info_for(UserWithRights(*(everything_else - {right}))), report)

    def test_unknown_report_is_refused(self):
        with self.assertRaises(PermissionDenied):
            resolve_grievance_report_rows(info_for(UserWithRights(*REPORT_RIGHTS.values())), "NO_SUCH_REPORT")

    def test_dashboard_needs_its_own_right(self):
        with self.assertRaises(PermissionDenied):
            resolve_grievance_dashboard_sections(info_for(UserWithRights(*REPORT_RIGHTS.values())), ["SUMMARY"])

    def test_dashboard_returns_only_the_reports_the_user_may_see(self):
        user = UserWithRights(DASHBOARD, REPORT_RIGHTS["SUMMARY"], REPORT_RIGHTS["CATEGORY"])
        sections = resolve_grievance_dashboard_sections(info_for(user), ["SUMMARY", "TREND", "CATEGORY"])
        self.assertEqual([section.report for section in sections], ["SUMMARY", "CATEGORY"])
        self.assertEqual(resolve_grievance_dashboard_sections(info_for(UserWithRights(DASHBOARD)), ["SUMMARY"]), [])

    def test_area_pickers_open_to_grievance_or_report_viewers(self):
        _require_location_filter_access(UserWithRights(127000))
        _require_location_filter_access(UserWithRights(REPORT_RIGHTS["OVERDUE_BY_PAA"]))
        self.assertTrue(can_view_any_report(UserWithRights(REPORT_RIGHTS["CUSTOM"])))
        with self.assertRaises(PermissionDenied):
            _require_location_filter_access(UserWithRights(DASHBOARD))
