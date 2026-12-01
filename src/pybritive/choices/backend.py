import click

backend_choices = click.Choice(
    [
        'encrypted-file',
        'file',
        'keyring',
    ],
    case_sensitive=False,
)
