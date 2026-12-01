import click

filter_text = click.option('--filter-text', default=None, help='API filter expression for the listed records.')
page = click.option('--page', type=click.IntRange(min=0), default=None, help='Zero-based API page number.')
size = click.option('--size', type=click.IntRange(min=1), default=None, help='Number of records per API page.')
sort = click.option('--sort', default=None, help='Sort field and direction, such as name,asc. Applied when paging.')
