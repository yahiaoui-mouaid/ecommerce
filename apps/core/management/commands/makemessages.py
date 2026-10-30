from django.core.management.commands import makemessages


class Command(makemessages.Command):
    """makemessages that also extracts `_l("…")`, the project's alias for gettext_lazy."""

    xgettext_options = [*makemessages.Command.xgettext_options, "--keyword=_l"]
