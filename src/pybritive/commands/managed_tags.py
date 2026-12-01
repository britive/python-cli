import json

import click

from pybritive.helpers.build_britive import build_britive
from pybritive.options.britive_options import britive_options


@click.group()
def managed_tags():
    """Manage membership of tags you own, directly or through an owner tag."""


@managed_tags.command()
@build_britive
@britive_options(
    names='search_text,filter_text,page,size,sort,format,tenant,token,silent,passphrase,federation_provider'
)
@click.argument('tag_id')
def members(
    ctx,
    search_text,
    filter_text,
    page,
    size,
    sort,
    output_format,
    tenant,
    token,
    silent,
    passphrase,
    federation_provider,
    tag_id,
):
    """List members of TAG_ID. Omit paging for all matches, or supply both --page and --size."""
    ctx.obj.britive.managed_tag_operation(
        'list_members', tag_id=tag_id, search_text=search_text, filter_text=filter_text, page=page, size=size, sort=sort
    )


@managed_tags.command()
@build_britive
@britive_options(
    names='search_text,filter_text,page,size,sort,format,tenant,token,silent,passphrase,federation_provider'
)
@click.argument('tag_id')
def available_members(
    ctx,
    search_text,
    filter_text,
    page,
    size,
    sort,
    output_format,
    tenant,
    token,
    silent,
    passphrase,
    federation_provider,
    tag_id,
):
    """List active users who can be added to TAG_ID. Paging requires both --page and --size."""
    ctx.obj.britive.managed_tag_operation(
        'list_available_members',
        tag_id=tag_id,
        search_text=search_text,
        filter_text=filter_text,
        page=page,
        size=size,
        sort=sort,
    )


@managed_tags.command()
@build_britive
@britive_options(
    names='search_text,filter_text,page,size,sort,format,tenant,token,silent,passphrase,federation_provider'
)
@click.argument('tag_id')
def matched_members(
    ctx,
    search_text,
    filter_text,
    page,
    size,
    sort,
    output_format,
    tenant,
    token,
    silent,
    passphrase,
    federation_provider,
    tag_id,
):
    """List users matching TAG_ID's attribute criteria. Paging requires both --page and --size."""
    ctx.obj.britive.managed_tag_operation(
        'list_matched_members',
        tag_id=tag_id,
        search_text=search_text,
        filter_text=filter_text,
        page=page,
        size=size,
        sort=sort,
    )


@managed_tags.command()
@build_britive
@britive_options(
    names='search_text,filter_text,page,size,sort,format,tenant,token,silent,passphrase,federation_provider'
)
@click.argument('tag_id')
def requested_memberships(
    ctx,
    search_text,
    filter_text,
    page,
    size,
    sort,
    output_format,
    tenant,
    token,
    silent,
    passphrase,
    federation_provider,
    tag_id,
):
    """List memberships already granted through access requests, not pending approvals."""
    ctx.obj.britive.managed_tag_operation(
        'list_requested_memberships',
        tag_id=tag_id,
        search_text=search_text,
        filter_text=filter_text,
        page=page,
        size=size,
        sort=sort,
    )


@managed_tags.command()
@build_britive
@britive_options(names='format,tenant,token,silent,passphrase,federation_provider')
@click.argument('tag_id')
@click.argument('user_id')
def add_member(ctx, output_format, tenant, token, silent, passphrase, federation_provider, tag_id, user_id):
    """Add USER_ID as a direct member of TAG_ID."""
    ctx.obj.britive.managed_tag_operation('add_member', tag_id=tag_id, user_id=user_id)


@managed_tags.command()
@build_britive
@britive_options(names='format,tenant,token,silent,passphrase,federation_provider')
@click.argument('tag_id')
@click.argument('user_id')
def remove_member(ctx, output_format, tenant, token, silent, passphrase, federation_provider, tag_id, user_id):
    """Remove USER_ID's direct membership of TAG_ID."""
    ctx.obj.britive.managed_tag_operation('remove_member', tag_id=tag_id, user_id=user_id)


@managed_tags.command()
@build_britive
@britive_options(names='format,tenant,token,silent,passphrase,federation_provider')
@click.argument('tag_id')
@click.argument('user_id')
def remove_requested_membership(
    ctx, output_format, tenant, token, silent, passphrase, federation_provider, tag_id, user_id
):
    """Remove USER_ID's request-granted membership of TAG_ID.

    If that request was the user's only path to membership, the API removes the user from the tag.
    """
    ctx.obj.britive.managed_tag_operation('remove_requested_membership', tag_id=tag_id, user_id=user_id)


@managed_tags.command()
@build_britive
@britive_options(names='format,tenant,token,silent,passphrase,federation_provider')
def attributes(ctx, output_format, tenant, token, silent, passphrase, federation_provider):
    """List identity attributes available for membership criteria."""
    ctx.obj.britive.managed_tag_operation('list_identity_attributes')


@managed_tags.group()
def criteria():
    """Inspect or change attribute-based tag membership criteria."""


def _read_criteria(criteria_file):
    try:
        values = json.load(criteria_file)
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise click.BadParameter('Expected a UTF-8 JSON array of criteria objects.', param_hint='--file') from None
    if not isinstance(values, list) or any(
        not isinstance(value, dict) or not {'attributeId', 'operator', 'value'} <= value.keys() for value in values
    ):
        raise click.BadParameter(
            'Expected a JSON array of objects containing attributeId, operator, and value.', param_hint='--file'
        )
    if not values:
        raise click.UsageError('Criteria cannot be empty. Use managed-tags criteria clear to remove all criteria.')
    return values


@criteria.command()
@build_britive
@britive_options(names='format,tenant,token,silent,passphrase,federation_provider')
@click.argument('tag_id')
def get(ctx, output_format, tenant, token, silent, passphrase, federation_provider, tag_id):
    """Return TAG_ID's attribute-based membership criteria."""
    ctx.obj.britive.managed_tag_operation('get_attribute_criteria', tag_id=tag_id)


@criteria.command()
@build_britive
@britive_options(names='format,tenant,token,silent,passphrase,federation_provider')
@click.argument('tag_id')
@click.option(
    '--file', 'criteria_file', type=click.File('r', encoding='utf-8'), required=True, help='JSON file, or - for stdin.'
)
def add(ctx, output_format, tenant, token, silent, passphrase, federation_provider, tag_id, criteria_file):
    """Add attribute-based membership criteria from a JSON array."""
    values = _read_criteria(criteria_file)
    ctx.obj.britive.managed_tag_operation('add_attribute_criteria', tag_id=tag_id, criteria=values)


@criteria.command()
@build_britive
@britive_options(names='format,tenant,token,silent,passphrase,federation_provider')
@click.argument('tag_id')
@click.option(
    '--file', 'criteria_file', type=click.File('r', encoding='utf-8'), required=True, help='JSON file, or - for stdin.'
)
def replace(ctx, output_format, tenant, token, silent, passphrase, federation_provider, tag_id, criteria_file):
    """Replace ALL attribute criteria with the JSON array from --file.

    Preserve existing criterion IDs when updating them. Omitted criteria are removed.
    Use criteria clear, not an empty file array, to remove every criterion.
    """
    values = _read_criteria(criteria_file)
    ctx.obj.britive.managed_tag_operation('update_attribute_criteria', tag_id=tag_id, criteria=values)


@criteria.command()
@build_britive
@britive_options(names='format,tenant,token,silent,passphrase,federation_provider')
@click.argument('tag_id')
@click.option('--yes', is_flag=True, help='Confirm removal of all attribute-based membership criteria.')
def clear(ctx, output_format, tenant, token, silent, passphrase, federation_provider, tag_id, yes):
    """Remove all attribute-based membership criteria. Use --yes to confirm noninteractively."""
    if not yes:
        resolved_tenant = ctx.obj.britive.config.get_tenant()['name']
        click.confirm(f'Remove all attribute criteria for tag {tag_id} in tenant {resolved_tenant}?', abort=True)
    ctx.obj.britive.managed_tag_operation('update_attribute_criteria', tag_id=tag_id, criteria=[])
