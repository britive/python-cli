import click

from pybritive.helpers.build_britive import build_britive
from pybritive.options.britive_options import britive_options


@click.group()
def devices():
    """Access device profiles. Checkout runs grant scripts; check-in runs revoke scripts."""


@devices.command()
@build_britive
@britive_options(
    names='justification,otp,ticket_id,ticket_type,format,tenant,token,silent,passphrase,federation_provider'
)
@click.option('--device-id', required=True, help='Device ID from ls devices.')
@click.option('--profile-id', required=True, help='Profile papId from ls devices.')
def checkout(
    ctx,
    justification,
    otp,
    ticket_id,
    ticket_type,
    output_format,
    tenant,
    token,
    silent,
    passphrase,
    federation_provider,
    device_id,
    profile_id,
):
    """Run a profile's grant scripts on the device.

    Does not request approval or wait for it. If approval is required, use devices request, then run
    devices checkout again after approval. The API response is printed without credential conversion or caching.
    """
    ctx.obj.britive.device_operation(
        'checkout',
        profile_id=profile_id,
        device_id=device_id,
        justification=justification,
        otp=otp,
        ticket_id=ticket_id,
        ticket_type=ticket_type,
    )


@devices.command()
@build_britive
@britive_options(names='format,tenant,token,silent,passphrase,federation_provider')
@click.argument('transaction_id')
def checkin(ctx, output_format, tenant, token, silent, passphrase, federation_provider, transaction_id):
    """Run revoke scripts for the device checkout identified by TRANSACTION_ID."""
    ctx.obj.britive.device_operation('checkin', transaction_id=transaction_id)


@devices.command()
@build_britive
@britive_options(names='justification,ticket_id,ticket_type,format,tenant,token,silent,passphrase,federation_provider')
@click.option('--device-id', required=True, help='Device ID from ls devices.')
@click.option('--profile-id', required=True, help='Profile papId from ls devices.')
def request(
    ctx,
    justification,
    ticket_id,
    ticket_type,
    output_format,
    tenant,
    token,
    silent,
    passphrase,
    federation_provider,
    device_id,
    profile_id,
):
    """Request approval without waiting for a decision. Requires --justification.

    Ticket ID and type must be supplied together. After approval, run devices checkout to grant access.
    """
    if not justification or not justification.strip():
        raise click.UsageError('--justification is required for a device approval request.')
    if bool(ticket_id) != bool(ticket_type):
        raise click.UsageError('--ticket-id and --ticket-type must be supplied together for a device approval request.')
    ctx.obj.britive.device_operation(
        'request_approval',
        profile_id=profile_id,
        device_id=device_id,
        justification=justification,
        ticket_id=ticket_id,
        ticket_type=ticket_type,
    )


@devices.command()
@build_britive
@britive_options(names='format,tenant,token,silent,passphrase,federation_provider')
@click.option('--device-id', required=True, help='Device ID from ls devices.')
@click.option('--profile-id', required=True, help='Profile papId from ls devices.')
def withdraw(ctx, output_format, tenant, token, silent, passphrase, federation_provider, device_id, profile_id):
    """Withdraw a pending approval request for a device profile."""
    ctx.obj.britive.device_operation('withdraw_approval_request', profile_id=profile_id, device_id=device_id)
