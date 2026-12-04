"""
The default channels, Web, Mobile App and USSD (TicketConfig.protected_grievance_channels), always exist and are
active: add a missing one, and restore one that was deactivated or deleted. Nobody may edit or delete them
from now on (channel_rules.py).
"""
from django.db import migrations


def ensure_defaults(apps, schema_editor):
    from grievance_social_protection.apps import TicketConfig
    from grievance_social_protection.codes import PREFIXES, next_code
    from grievance_social_protection.seed_data import _create

    Channel = apps.get_model('grievance_social_protection', 'GrievanceChannel')
    User = apps.get_model('core', 'User')
    user = User.objects.filter(username='Admin').first() or User.objects.order_by('id').first()
    for name in TicketConfig.protected_grievance_channels:
        channel = Channel.objects.filter(name__iexact=name).first()
        if channel is None:
            if user is None:
                continue
            channel = _create(Channel, user, name=name)
            if not channel.code:
                # the frozen model has no save() hook that gives codes
                channel.code = next_code(Channel, PREFIXES['GrievanceChannel'])
                channel.save()
        elif not channel.is_active or getattr(channel, 'is_deleted', False):
            channel.is_active = True
            channel.is_deleted = False
            channel.save()


class Migration(migrations.Migration):

    dependencies = [
        ('grievance_social_protection', '0033_close_right'),
    ]

    operations = [migrations.RunPython(ensure_defaults, migrations.RunPython.noop)]
