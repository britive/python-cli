import click


def print_sdk_response(cli, response, records_key=None):
    """Render self-service results without changing the generic API command's response contract."""
    if response is None:
        return
    structured = cli.output_format in ['json', 'yaml']
    output = response[records_key] if records_key is not None and not structured else response
    if cli.output_format in ['csv', 'list'] and isinstance(output, dict):
        output = [output]
    if cli.output_format == 'csv' and output:
        # API records can omit optional fields. DictWriter needs every row to share the same columns.
        fields = dict.fromkeys(key for record in output for key in record)
        output = [{key: record.get(key, '') for key in fields} for record in output]
    if cli.output_format != 'csv' or output:
        cli.print(output, ignore_silent=True)
    if records_key is not None and not structured and not cli.silent:
        page, size, count = (response.get(key) for key in ['page', 'size', 'count'])
        if all(isinstance(value, int) for value in [page, size, count]) and size > 0 and (page + 1) * size < count:
            click.echo('More results are available. Use --page and --size to view another page.', err=True)
