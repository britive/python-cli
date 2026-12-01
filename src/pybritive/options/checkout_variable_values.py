import json
from pathlib import Path

import click


def parse_checkout_variable_values(ctx, param, value):
    if value is None:
        return None
    try:
        content = value
        if value.startswith('file://'):
            content = Path(value.removeprefix('file://')).expanduser().read_text(encoding='utf-8')
        values = json.loads(content)
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise click.BadParameter(
            'Expected a JSON object or a readable UTF-8 file://PATH containing one.', ctx, param
        ) from None
    if not isinstance(values, dict):
        raise click.BadParameter('Expected a JSON object keyed by checkout variable name.', ctx, param)
    return values


option = click.option(
    '--checkout-variable-values',
    callback=parse_checkout_variable_values,
    default=None,
    metavar='JSON|file://PATH',
    help='Checkout variable values as a JSON object, or file://PATH. Applies only to new checkouts; '
    'cannot be combined with --extend or credential-cache modes.',
)
