import click

from pybritive.helpers.build_britive import build_britive
from pybritive.helpers.profile_argument_decorator import click_smart_profile_argument
from pybritive.options.britive_options import britive_options


@click.group()
def request():
    """Submit, inspect, review, and disposition access approval requests."""
    pass


@request.command()
@build_britive
@britive_options(names='ticket_type,ticket_id,justification,tenant,token,silent,passphrase,federation_provider')
@click_smart_profile_argument
def submit(ctx, ticket_type, ticket_id, justification, tenant, token, silent, passphrase, federation_provider, profile):
    """Submit a request to checkout a profile.

    Only applicable for profiles which require approval. This command will NOT block/wait until the request is
    approved or rejected. If you want to wait for the request to be approved, run the `checkout` command which will
    wait until the request is approved and then checkout the profile.

    This command takes 1 required argument `PROFILE`. This should be a string representation of the profile
    that should be checked out. Format is `application name/environment name/profile name`.
    """

    ctx.obj.britive.request_submit(
        profile=profile, justification=justification, ticket_id=ticket_id, ticket_type=ticket_type
    )


@request.command()
@build_britive
@britive_options(names='tenant,token,silent,passphrase,federation_provider')
@click_smart_profile_argument
def withdraw(ctx, tenant, token, silent, passphrase, federation_provider, profile):
    """Withdraw a request to checkout a profile.

    Only applicable for profiles which require approval.

    This command takes 1 required argument `PROFILE`. This should be a string representation of the profile
    that should be checked out. Format is `application name/environment name/profile name`.
    """

    ctx.obj.britive.request_withdraw(profile=profile)


@request.command()
@build_britive
@britive_options(names='tenant,token,silent,passphrase,federation_provider')
@click.argument('request-id')
@click.option('--comments', default='', help='Comments recorded with the approval.')
def approve(ctx, tenant, token, silent, passphrase, federation_provider, request_id, comments):
    """Approve a request to checkout a profile.

    This command takes 1 required argument `request-id`. Find the `request-id` via `ls approvals`.
    """

    ctx.obj.britive.request_disposition(request_id=request_id, decision='approve', comments=comments)


@request.command()
@build_britive
@britive_options(names='tenant,token,silent,passphrase,federation_provider')
@click.argument('request-id')
@click.option('--comments', default='', help='Comments recorded with the rejection.')
def reject(ctx, tenant, token, silent, passphrase, federation_provider, request_id, comments):
    """Reject a request to checkout a profile.

    This command takes 1 required argument `request-id`. Find the `request-id` via `ls approvals`.
    """

    ctx.obj.britive.request_disposition(request_id=request_id, decision='reject', comments=comments)


@request.command()
@build_britive
@britive_options(names='format,tenant,token,silent,passphrase,federation_provider')
@click.argument('request_id')
def get(ctx, output_format, tenant, token, silent, passphrase, federation_provider, request_id):
    """Show requester-side details and status for REQUEST_ID. Does not poll or wait."""
    ctx.obj.britive.get_request_details(request_id=request_id)


@request.command()
@build_britive
@britive_options(names='format,tenant,token,silent,passphrase,federation_provider')
@click.argument('request_id')
def review(ctx, output_format, tenant, token, silent, passphrase, federation_provider, request_id):
    """Show approver-side details, including individual approver statuses.

    Uses My Approvals permissions, not the requester view returned by request get.
    """
    ctx.obj.britive.get_request_details(request_id=request_id, approver=True)


@request.command('approver-group')
@build_britive
@britive_options(names='format,tenant,token,silent,passphrase,federation_provider')
@click.argument('request_id')
@click.argument('approver_group_id')
def approver_group(
    ctx, output_format, tenant, token, silent, passphrase, federation_provider, request_id, approver_group_id
):
    """Show a requester's approver group and its members."""
    ctx.obj.britive.get_request_details(request_id=request_id, approver_group_id=approver_group_id)


@request.command()
@build_britive
@britive_options(names='tenant,token,silent,passphrase,federation_provider')
@click.argument('request_id')
@click.option('--comments', default='', help='Comments recorded with the revocation.')
@click.option(
    '--kill-session', is_flag=True, help='Also terminate the access session granted by this approval. Off by default.'
)
def revoke(ctx, tenant, token, silent, passphrase, federation_provider, request_id, comments, kill_session):
    """Revoke an approved request. Only --kill-session also ends its access session."""
    ctx.obj.britive.request_disposition(
        request_id=request_id, decision='revoke', comments=comments, kill_session=kill_session
    )
