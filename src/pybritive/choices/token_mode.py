import click

token_mode_choices = click.Choice(
    ['json', 'text', 'env', 'env-nix', 'env-winps', 'env-wincmd'],
    case_sensitive=False,
)
