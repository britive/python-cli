import click

from pybritive.choices.token_mode import token_mode_choices
from pybritive.helpers.build_britive import build_britive
from pybritive.options.britive_options import britive_options


@click.group()
def tokens():
    """Manage temporary tokens for your authenticated identity."""


@tokens.command()
@build_britive
@britive_options(names='format,tenant,token,silent,passphrase,federation_provider')
@click.option(
    '--mode',
    '-m',
    type=token_mode_choices,
    help='Token output mode. text prints only the token; env modes print shell assignments for BRITIVE_API_TOKEN '
    'and BRITIVE_TENANT. Cannot be combined with --format. Omit to use the configured display format.',
)
@click.option(
    '--duration-seconds',
    type=click.IntRange(1, 86400),
    default=None,
    help='Requested lifetime in seconds. Omit to use the tenant default. The tenant maximum also applies.',
)
def create(ctx, output_format, tenant, token, silent, passphrase, federation_provider, duration_seconds, mode):
    """Create a temporary bearer token for your authenticated identity.

    Requires securityadmin.temptoken.create. A temporary token cannot create another temporary token.
    Prints the token, including when --silent is set. The default output includes accessToken and expiresOn.
    The token is returned only once and is not saved as your CLI login credential. env modes print commands;
    they do not change the calling shell unless you evaluate their output.
    """
    if mode is not None and output_format is not None:
        raise click.UsageError('--mode and --format cannot be combined.')
    ctx.obj.britive.create_temp_token(duration_seconds=duration_seconds, mode=mode)


@tokens.command()
@build_britive
@britive_options(names='format,tenant,token,silent,passphrase,federation_provider')
def list(ctx, output_format, tenant, token, silent, passphrase, federation_provider):
    """List temporary tokens (not yet implemented)."""
    # Remove this guard when the SDK implements the operation.
    raise click.ClickException('Listing temporary tokens is not yet implemented.')
    ctx.obj.britive.list_temp_tokens()


@tokens.command()
@build_britive
@britive_options(names='format,tenant,token,silent,passphrase,federation_provider')
@click.argument('token_id')
def get(ctx, output_format, tenant, token, silent, passphrase, federation_provider, token_id):
    """View a temporary token (not yet implemented).

    TOKEN_ID is provisional, pending the API contract.
    """
    # Remove this guard when the SDK implements the operation.
    raise click.ClickException('Viewing temporary tokens is not yet implemented.')
    ctx.obj.britive.get_temp_token(token_id=token_id)


@tokens.command()
@build_britive
@britive_options(names='tenant,silent')
@click.argument('token_value', required=False)
@click.option(
    '--token-file',
    type=click.File('r', encoding='utf-8'),
    help='Read the token value from a file, or - for stdin. Cannot be combined with TOKEN_VALUE.',
)
def revoke(ctx, tenant, silent, token_value, token_file):
    """Revoke a temporary bearer token using its value, not a token ID.

    Provide TOKEN_VALUE or --token-file. Prefer file/stdin input to keep secrets out of shell history.
    The supplied token authenticates its own revocation. No separate login is required and stored CLI
    credentials are not changed. BRITIVE_API_TOKEN is not used as a fallback revocation target.

    The token may still work for about a minute after this command succeeds.
    """
    if (token_value is None) == (token_file is None):
        raise click.UsageError('Provide either TOKEN_VALUE or --token-file PATH. Use --token-file - for stdin.')
    if token_file is not None:
        try:
            token_value = token_file.read().strip()
        except (OSError, UnicodeError):
            raise click.ClickException('Could not read the temporary token file.') from None
    ctx.obj.britive.revoke_temp_token(token=token_value)
    if not silent:
        click.echo('Revocation accepted. The token may still work for about a minute.', err=True)
