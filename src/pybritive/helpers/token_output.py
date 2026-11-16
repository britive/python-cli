import json
import platform
import shlex

import click


def _environment_assignment(name: str, value: str, shell: str) -> str:
    if any(ord(character) < 32 or ord(character) == 127 for character in value):
        raise click.ClickException('Cannot render environment values containing control characters.')
    if shell == 'nix':
        return f'export {name}={shlex.quote(value)}'
    if shell == 'winps':
        escaped = value.replace("'", "''")
        return f"$Env:{name}='{escaped}'"
    if shell == 'wincmd':
        # Quoting does not prevent percent or delayed exclamation-mark expansion in cmd.exe.
        if any(character in value for character in ['"', '%', '!']):
            raise click.ClickException('Cannot safely render this value for Command Prompt. Use text or json mode.')
        return f'set "{name}={value}"'
    raise click.ClickException('Unsupported token environment mode.')


def render_temp_token(token: dict, tenant: str, mode: str) -> str:
    if mode == 'json':
        return json.dumps(token, indent=2)
    if mode == 'text':
        return token['accessToken']
    if mode == 'env':
        shell = 'wincmd' if platform.system().lower() == 'windows' else 'nix'
    elif mode.startswith('env-'):
        shell = mode.removeprefix('env-')
    else:
        raise click.ClickException('Unsupported token mode.')
    values = {'BRITIVE_API_TOKEN': token['accessToken'], 'BRITIVE_TENANT': tenant}
    return '\n'.join(_environment_assignment(name, value, shell) for name, value in values.items())
