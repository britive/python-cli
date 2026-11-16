import click

active_status = click.option(
    '--active-status',
    type=click.Choice(['all', 'active', 'inactive'], case_sensitive=False),
    default=None,
    help='Select all, active, or inactive approval requests.',
)
created_within_days = click.option(
    '--created-within-days',
    type=click.IntRange(min=1),
    default=None,
    help='Only approvals created within this many days.',
)
