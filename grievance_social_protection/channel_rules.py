"""
Rules for the grievance channels list.

- The default channels (``protected_grievance_channels``: Web, Mobile App and USSD) always exist, and
  nobody may edit or delete them: the web and mobile apps and the USSD service file grievances under them.
- Two channels never share a name, ignoring case and surrounding spaces.
"""
import base64

from django.core.exceptions import ValidationError

from .models import GrievanceChannel


def protected_channel_names():
    from .apps import TicketConfig

    return [name for name in TicketConfig.protected_grievance_channels if name]


def is_protected_channel(channel):
    name = (getattr(channel, "name", None) or "").strip().lower()
    return any(name == protected.strip().lower() for protected in protected_channel_names())


def channel_uuid(value):
    """A channel id as sent by a front end: a UUID, or a relay id wrapping one."""
    value = str(value or "").strip()
    try:
        decoded = base64.b64decode(value, validate=True).decode()
        if ":" in decoded:
            return decoded.split(":", 1)[1]
    except (ValueError, UnicodeDecodeError):
        pass
    return value


def clean_channel_name(name, exclude_id=None):
    """The name trimmed, or a ValidationError when it is empty or another channel already uses it."""
    name = (name or "").strip()
    if not name:
        raise ValidationError("Enter the channel's name.")
    taken = GrievanceChannel.objects.filter(name__iexact=name)
    if exclude_id:
        taken = taken.exclude(id=channel_uuid(exclude_id))
    existing = taken.first()
    if existing is not None:
        if getattr(existing, "is_deleted", False):
            raise ValidationError(f"A deleted channel is already called “{existing.name}”. Choose another name.")
        raise ValidationError(f"A channel called “{existing.name}” already exists.")
    return name


def require_channel_editable(channel_id):
    channel = GrievanceChannel.objects.filter(id=channel_uuid(channel_id)).first()
    if channel is not None and is_protected_channel(channel):
        raise ValidationError(f"“{channel.name}” is a default channel and cannot be changed.")
    return channel


def require_channels_deletable(channel_ids):
    ids = [channel_uuid(channel_id) for channel_id in channel_ids or []]
    for channel in GrievanceChannel.objects.filter(id__in=ids):
        if is_protected_channel(channel):
            raise ValidationError(f"“{channel.name}” is a default channel and cannot be deleted.")
