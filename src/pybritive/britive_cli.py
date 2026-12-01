import contextlib
import csv
import hashlib
import io
import json
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import click
import jmespath
import jwt
import yaml
from britive import exceptions
from britive.britive import Britive
from britive.exceptions.badrequest import ProfileApprovalRequiredError
from britive.helpers.utils import parse_tenant
from colored import Fore, Style
from jwt.exceptions import PyJWTError
from requests.exceptions import RequestException
from tabulate import tabulate

from . import __version__
from .helpers import cloud_credential_printer as printer
from .helpers.cache import Cache
from .helpers.checkout_lock import CheckoutLock
from .helpers.config import ConfigManager
from .helpers.credentials import EncryptedFileCredentialManager, FileCredentialManager
from .helpers.keyring_credentials import KeyringCredentialManager
from .helpers.private_files import private_directory, private_writer
from .helpers.sdk_output import print_sdk_response
from .helpers.split import profile_split
from .helpers.token_output import render_temp_token

default_table_format = 'fancy_grid'
debug_enabled = os.getenv('PYBRITIVE_DEBUG')
default_browser = os.getenv('PYBRITIVE_BROWSER')


class BritiveCli:
    def __init__(
        self,
        tenant_name: Optional[str] = None,
        token: Optional[str] = None,
        silent: bool = False,
        passphrase: Optional[str] = None,
        federation_provider: Optional[str] = None,
        from_helper_console_script: bool = False,
    ):
        self.silent = silent
        self.from_helper_console_script = from_helper_console_script
        self.output_format = None
        self.tenant_name = None
        self.tenant_alias = None
        self.token = token
        self.b = None
        self.available_profiles = None
        self.config = ConfigManager(tenant_name=tenant_name, cli=self)
        self.list_separator = '|'
        self.passphrase = passphrase
        self.federation_provider = federation_provider
        self.credential_manager = None
        self.verbose_checkout = False
        self.checkout_progress_previous_message = None
        self.cachable_modes = {
            'awscredentialprocess': {'app_type': 'AWS', 'expiration_jmespath': 'expirationTime'},
            'kube-exec': {'app_type': 'Kubernetes', 'expiration_jmespath': 'expirationTime'},
        }
        self.browser = default_browser
        self.resource_profile_prefix = 'resources/'

    def set_output_format(self, output_format: str):
        self.output_format = self.config.get_output_format(output_format)

    def set_credential_manager(self):
        if self.credential_manager:
            return
        backend = self.config.backend()
        options = {
            'tenant_alias': self.tenant_alias,
            'tenant_name': self.tenant_name,
            'cli': self,
            'federation_provider': self.federation_provider,
            'browser': self.browser,
        }
        if backend == 'file':
            # A future major release could retire plaintext storage after users
            # have a way to migrate sessions that explicitly select this backend.
            self.credential_manager = FileCredentialManager(**options)
        elif backend == 'encrypted-file':
            self.credential_manager = EncryptedFileCredentialManager(**options, passphrase=self.passphrase)
        elif backend == 'keyring':
            self.credential_manager = KeyringCredentialManager(**options)
        else:
            raise click.ClickException(f'invalid credential backend {backend}.')

    @staticmethod
    def _extract_field_from_jwt(token: str, field: str, verify: bool = False):
        try:
            return jwt.decode(
                token,
                # validation of the token will occur on the Britive backend
                # so not verifying everything here is okay since we are just
                # trying to extract the token expiration time so we can store
                # it in the ~/.britive/pybritive.credentials[.encrypted] file
                options={'verify_signature': verify, 'verify_aud': verify},
            )[field]
        except Exception:
            return None

    def login(self, explicit: bool = False, browser: str = default_browser):
        # explicit means the user called pybritive login, otherwise it is being implicitly called by something else

        self.browser = browser
        self.tenant_name = self.config.get_tenant()['name']
        self.tenant_alias = self.config.alias
        if explicit and self.token:
            raise click.ClickException('Interactive login unavailable when an API token is provided.')

        # taking a very straightforward approach here...if user provided a token and it doesn't work just exit
        if self.token:  # static token provided or BRITIVE_API_TOKEN set
            try:
                self.b = Britive(tenant=self.tenant_name, token=self.token, query_features=True)
                self.b.my_access.whoami()  # this is what may cause UnauthorizedRequest
            except exceptions.UnauthorizedRequest as e:
                raise click.ClickException('Invalid API token provided.') from e
            except exceptions.generic.BritiveGenericException as e:
                if '400 - e1000 - bad request' in str(e).lower():  # this is for SCIM token
                    pass
                else:
                    raise e
        else:  # user is asking for an interactive login or using token stored from an interactive login
            counter = 1
            while True:  # will break after we successfully get logged in or 3 attempts have occurred
                # protect against infinite loop
                if counter > 3:
                    raise Exception('could not login after 3 attempts')

                # attempt login and making an api call to ensure the credentials we have are valid
                try:
                    self.set_credential_manager()
                    token = self.credential_manager.get_token()
                    jti = self._extract_field_from_jwt(token=token, field='jti')
                    self.debug(f'got token jti of {jti} from credential manager')
                    self.b = Britive(tenant=self.tenant_name, token=token, query_features=True)
                    self.b.my_access.whoami()  # this is what may cause UnauthorizedRequest
                    break
                except exceptions.UnauthorizedRequest as e:
                    if '401 - e0000' in str(e).lower():
                        self.debug(f'attempt {counter} of 3 - login failed')
                        self.debug(f'login error message was {e!s}')

                        # we know the token is invalid since we got that API response
                        # so we don't need to actually logout, just clear the token from
                        # the credentials manager
                        self._cleanup_credentials()
                    else:
                        raise e
                finally:
                    counter += 1

        self._update_sdk_user_agent()
        # if user called `pybritive login` and we should get profiles...do so
        should_get_profiles = any([self.config.auto_refresh_profile_cache(), self.config.auto_refresh_kube_config()])
        if explicit and should_get_profiles:
            self._set_available_profiles()  # will handle calling cache_profiles() and construct_kube_config()
        self._display_banner()

    def _display_banner(self):
        if self.silent:
            return

        if not Cache().banner_expired(tenant=self.tenant_name):  # if banner is not expired yet then nothing to do
            return

        # if we get here then we need to at least grab the banner and see if it has changed
        if banner := self.b.banner():
            banner_changed = Cache().save_banner(tenant=self.tenant_name, banner=banner)
            msg_type = banner.get('messageType', 'UNKNOWN')
            color = {'caution': Style.BOLD + Fore.red, 'warning': Style.BOLD + Fore.yellow}.get(
                msg_type.lower(), Style.BOLD + Fore.blue
            )
            style_reset = Style.reset
            if banner_changed:
                self.print(f'{color}*** {msg_type}: {banner.get("message", "<no message>")} ***{style_reset}')

    def _update_sdk_user_agent(self):
        # update the user agent to include the pybritive cli version
        user_agent = self.b.session.headers.get('User-Agent')

        try:
            version = __version__
        except Exception:
            version = 'unknown'

        self.b.session.headers.update({'User-Agent': f'pybritive/{version} {user_agent}'})

    def _cleanup_credentials(self):
        self.set_credential_manager()
        self.credential_manager.delete()

    @staticmethod
    def _is_saml_user(token):
        try:
            username = jwt.decode(
                token,
                # validation of the token will occur on the Britive backend
                # so not verifying everything here is okay since we are just
                # trying to extract the username to determine if they are a
                # SAML user or not
                options={'verify_signature': False, 'verify_aud': False},
            ).get('username', '')

            return username.startswith('SAML')
        except PyJWTError:
            return False

    def logout(self):
        # if dealing with a token there is no concept of logout
        if self.token:
            raise click.ClickException('Logout not available when using an API token.')

        self.tenant_name = self.config.get_tenant()['name']
        self.tenant_alias = self.config.alias
        self.set_credential_manager()

        # let's see if we have credentials for this tenant already
        # if we do we need to invalidate them at the tenant and clean them up on the client side
        # if we don't have valid credentials for the tenant then there is no need to logout
        if self.credential_manager.has_valid_credentials():
            token = self.credential_manager.get_token()

            # keep it as local variable, so we don't mess up anything that may be happening in login
            # if this method is called due to a 401 E0000 error
            b = Britive(tenant=self.tenant_name, token=token, query_features=False)

            params = {}
            if self._is_saml_user(token):
                params['type'] = 'sso'

            b.delete(f'https://{parse_tenant(self.tenant_name)}/api/auth', params=params)
        if self.credential_manager.credentials:
            self._cleanup_credentials()

    def debug(self, data: object, ignore_silent: bool = False):
        if debug_enabled:
            self.print(data=data, ignore_silent=ignore_silent)

    # will be passed to the britive checkout progress_func parameter when appropriate
    def checkout_callback_printer(self, message: str):
        if self.silent or not sys.stdout.isatty():
            return
        if message == 'complete':
            click.echo('')
            return

        if self.verbose_checkout:
            if self.checkout_progress_previous_message != message:
                newline = '\n' if self.checkout_progress_previous_message else ''
                self.checkout_progress_previous_message = message
                click.echo(f'{newline}{message} ', nl=False)
            else:
                click.echo('.', nl=False)
        else:
            click.echo('.', nl=False)

    # will take a list of dicts and print to the screen based on the format specified in the config file
    # dict can only be 1 level deep (no nesting) - caller needs to massage the data accordingly
    def print(self, data: object, ignore_silent: bool = False):
        if self.silent and not ignore_silent:
            return

        if isinstance(data, str):  # if we have a string just print it and move on
            click.echo(data)
            return

        if self.output_format == 'json':
            click.echo(json.dumps(data, indent=2, default=str))
        elif self.output_format == 'list-profiles':
            for row in data:
                click.echo(self.list_separator.join([self.escape_profile_element(x) for x in row.values()]))
        elif self.output_format == 'list':
            for row in data:
                if isinstance(row, dict):
                    click.echo(self.list_separator.join([json.dumps(x, default=str) for x in row.values()]))
                elif isinstance(row, list):
                    click.echo(self.list_separator.join([json.dumps(x, default=str) for x in row]))
                else:
                    click.echo(row)
        elif self.output_format == 'csv':
            fields = list(data[0])
            output = io.StringIO()
            writer = csv.DictWriter(output, fieldnames=fields, delimiter=',')
            writer.writeheader()
            writer.writerows(data)
            click.echo(output.getvalue())
        elif self.output_format.startswith('table'):
            if isinstance(data, dict):
                data = [data]
            tablefmt = default_table_format
            split = self.output_format.split('-')
            if len(split) > 1:
                tablefmt = split[1]
            click.echo(tabulate(data, headers='keys', tablefmt=tablefmt))
        elif self.output_format == 'yaml':
            y = yaml.safe_load(json.dumps(data))
            click.echo(yaml.safe_dump(y))
        else:
            raise click.ClickException(f'Invalid output format {self.output_format} provided.')

    def user(self):
        self.login()
        username = self.b.my_access.whoami()['username']
        alias = self.tenant_alias
        output = f'{username} @ {self.tenant_name}'
        if alias != self.tenant_name:
            output += f' (alias: {alias})'
        self.print(output, ignore_silent=True)

    def create_temp_token(self, duration_seconds: Optional[int] = None, mode: Optional[str] = None):
        if mode is not None:
            # Authentication progress and tenant banners must not contaminate token or shell output.
            with contextlib.redirect_stdout(sys.stderr):
                self.login()
        else:
            self.login()
        token = self.b.security.temp_tokens.create(duration_seconds=duration_seconds)
        if mode is not None:
            click.echo(render_temp_token(token=token, tenant=self.tenant_name, mode=mode))
            return
        output = [token] if self.output_format in ['csv', 'list'] else token
        self.print(output, ignore_silent=True)

    def list_temp_tokens(self):
        self.login()
        tokens = self.b.security.temp_tokens.list()
        if not tokens and self.output_format == 'csv':
            return  # There are no fields from which to build a CSV header.
        self.print(tokens, ignore_silent=True)

    def get_temp_token(self, token_id: str):
        self.login()
        token = self.b.security.temp_tokens.get(token_id=token_id)
        output = [token] if self.output_format in ['csv', 'list'] else token
        self.print(output, ignore_silent=True)

    def revoke_temp_token(self, token: str):
        if (
            not isinstance(token, str)
            or not token
            or not token.isascii()
            or not token.isprintable()
            or any(character.isspace() for character in token)
        ):
            raise click.BadParameter(
                'Provide a non-empty token value without whitespace or control characters.', param_hint='TOKEN_VALUE'
            )
        tenant = self.config.get_tenant()['name']
        client = Britive(tenant=tenant, token=token, query_features=False)
        try:
            if self.config.global_ca_bundle:
                client.session.verify = self.config.global_ca_bundle
            client.security.temp_tokens.revoke(token=token)
        except (exceptions.BritiveException, RequestException, ValueError) as error:
            message = str(error).replace(token, '[REDACTED]')
            raise click.ClickException(f'Could not revoke temporary token: {message}') from None
        finally:
            client.session.close()

    def device_operation(self, operation: str, **parameters):
        self.login()
        try:
            response = getattr(self.b.my_devices, operation)(**parameters)
        except exceptions.ApprovalRequiredButNoJustificationProvided as error:
            raise click.ClickException(
                'A justification is required. Supply --justification; if approval is required, use devices request.'
            ) from error
        except ProfileApprovalRequiredError as error:
            raise click.ClickException(
                'Approval is required. Use devices request, then run devices checkout after approval.'
            ) from error
        except exceptions.StepUpAuthRequiredButNotProvided as error:
            raise click.ClickException('Step-up authentication is required. Supply --otp.') from error
        except exceptions.StepUpAuthFailed as error:
            raise click.ClickException('Step-up authentication failed. Check the OTP and try again.') from error
        except exceptions.ProfileCheckoutAlreadyApproved as error:
            raise click.ClickException(
                'The device profile checkout is already approved. Run devices checkout.'
            ) from error
        except exceptions.BritiveException as error:
            raise click.ClickException(str(error)) from error
        print_sdk_response(self, response, records_key='data' if operation == 'list' else None)

    def managed_tag_operation(self, operation: str, **parameters):
        summary_operations = [
            'list',
            'list_members',
            'list_available_members',
            'list_matched_members',
            'list_requested_memberships',
        ]
        if operation in summary_operations and (parameters.get('page') is None) != (parameters.get('size') is None):
            raise click.UsageError('--page and --size must be supplied together for managed tags.')
        self.login()
        try:
            response = getattr(self.b.my_managed_tags, operation)(**parameters)
        except (exceptions.BritiveException, ValueError) as error:
            raise click.ClickException(str(error)) from error
        print_sdk_response(self, response, records_key='data' if operation in summary_operations else None)

    def list_secrets(self, search_text: Optional[str] = None):
        self.login()
        self.print(self.b.my_secrets.list(search=search_text), ignore_silent=True)

    def list_approvals(self, active_status=None, created_within_days=None, filter_text=None):
        self.login()
        approvals = []
        try:
            response = self.b.my_approvals.list(
                active_status=active_status, created_within_days=created_within_days, filter_text=filter_text
            )
        except exceptions.BritiveException as error:
            raise click.ClickException(str(error)) from error
        for record in response:
            approval = record.copy()
            approval.pop('resource', None)
            approval.pop('consumer', None)
            approval.pop('timeToApprove', None)
            approval.pop('validFor', None)
            approval.pop('action', None)
            approval.pop('approvers', None)
            approval.pop('expirationTimeApproval', None)
            approval.pop('updatedAt', None)
            approval.pop('actionBy', None)
            approval.pop('validForInDays', None)
            approvals.append(approval)

        approvals = sorted(approvals, key=lambda x: x['createdAt'])
        approvals.reverse()
        print_sdk_response(self, approvals)

    def list_requests(self):
        self.login()
        requests = []
        for request in self.b.my_requests.list():
            request.pop('resource', None)
            request.pop('consumer', None)
            request.pop('timeToApprove', None)
            request.pop('validFor', None)
            request.pop('action', None)
            request.pop('approvers', None)
            request.pop('expirationTimeApproval', None)
            request.pop('updatedAt', None)
            request.pop('actionBy', None)
            request.pop('validForInDays', None)
            requests.append(request)

        requests = sorted(requests, key=lambda x: x['createdAt'])
        requests.reverse()
        self.print(requests, ignore_silent=True)

    def list_resources(self, search_text: Optional[str] = None):
        self.login()
        found_resource_names = []
        resources = []
        resource_limit = int(self.config.my_resources_retrieval_limit)
        profiles = self.b.my_resources.list(search_text=search_text, size=resource_limit)
        if resource_limit:
            profiles = profiles['data']
        for item in profiles:
            name = item['resourceName']
            if name not in found_resource_names:
                resources.append(
                    {
                        'resourceId': item['resourceId'],
                        'resourceName': name,
                        'resourceLabels': item['resourceLabels'],
                        'responseTemplates': item['responseTemplates'],
                    }
                )
                found_resource_names.append(name)
        self.print(resources, ignore_silent=True)

    def list_profiles(
        self,
        checked_out: bool = False,
        profile_type: Optional[str] = None,
        search_text: Optional[str] = None,
    ):
        self.login()
        self._set_available_profiles(profile_type=profile_type, search_text=search_text)
        data = []
        checked_out_profiles = {}
        if checked_out:  # only make this call if we have to
            now = datetime.utcnow()
            my_access = not profile_type or profile_type == 'my-access'
            my_resources = not profile_type or profile_type == 'my-resources'
            list_checked_out = (self.b.my_access.list_checked_out_profiles() if my_access else []) + (
                self.b.my_resources.list_checked_out_profiles() if my_resources else []
            )
            for p in list_checked_out:
                expiration_str = p.get('expiration', p.get('expirationDuration'))
                expiration_timestamp = datetime.fromisoformat(expiration_str.replace('Z', ''))
                seconds_until_expiration = int((expiration_timestamp - now).total_seconds())
                key = f'{p.get("papId", p.get("profileId"))}-{p.get("environmentId", p.get("resourceId"))}'
                checked_out_profiles[key] = {
                    'expiration': expiration_str,
                    'expires_in_seconds': seconds_until_expiration,
                }

        for profile in self.available_profiles:
            key = f'{profile["profile_id"]}-{profile["env_id"]}'
            profile_is_checked_out = key in checked_out_profiles
            if not checked_out or profile_is_checked_out:
                row = {
                    'Application': profile['app_name'] or 'Resources',
                    'Environment': profile['env_name'],
                    'Profile': profile['profile_name'],
                    'Description': profile['profile_description'] if profile['app_name'] else 'Resource',
                    'Type': profile['app_type'],
                }

                if profile_is_checked_out:
                    row['Expiration'] = checked_out_profiles[key]['expiration']
                    total_seconds = checked_out_profiles[key]['expires_in_seconds']
                    hours, remainder = divmod(total_seconds, 3600)
                    minutes, seconds = divmod(remainder, 60)
                    time_format = f'{hours:02d}:{minutes:02d}:{seconds:02d}'
                    row['TimeRemaining'] = time_format
                    row['TimeRemainingSeconds'] = total_seconds

                if self.output_format == 'list':
                    self.list_separator = '/'
                    row.pop('Description', None)
                    row.pop('Type', None)
                    row.pop('TimeRemaining', None)
                    row.pop('TimeRemainingSeconds', None)
                    row.pop('Expiration', None)
                    if profile['2_part_profile_format_allowed']:
                        row.pop('Environment', None)
                elif self.output_format == 'json':
                    row['Name'] = f'{row["Application"]}/{row["Environment"]}/{row["Profile"]}'

                data.append(row)

        # set special list output if needed
        if self.output_format == 'list':
            self.output_format = 'list-profiles'

        self.print(data, ignore_silent=True)

        # and set it back
        if self.output_format == 'list-profiles':
            self.output_format = 'list'

    def list_applications(self, search_text: Optional[str] = None):
        self.login()
        self._set_available_profiles(profile_type='my-access', search_text=search_text)
        keys = ['app_name', 'app_type', 'app_description']
        apps = []
        for profile in self.available_profiles:
            apps.append({k: v for k, v in profile.items() if k in keys})
        apps = [dict(t) for t in {tuple(d.items()) for d in apps}]  # de-dup
        data = []
        for app in apps:
            row = {
                'Application': app['app_name'],
                'Type': app['app_type'],
                'Description': app['app_description'] or '',
            }
            data.append(row)
        self.print(data, ignore_silent=True)

    def list_environments(self, search_text: Optional[str] = None):
        self.login()
        self._set_available_profiles(profile_type='my-access', search_text=search_text)
        envs = []
        keys = ['app_name', 'app_type', 'env_name', 'env_description']
        for profile in self.available_profiles:
            envs.append({k: v for k, v in profile.items() if k in keys})
        envs = [dict(t) for t in {tuple(d.items()) for d in envs}]  # de-dup

        data = []
        for env in envs:
            row = {
                'Application': env['app_name'],
                'Environment': env['env_name'],
                'Description': env['env_description'] or '',
                'Type': env['app_type'],
            }
            data.append(row)
        self.print(data, ignore_silent=True)

    def _set_available_profiles(
        self,
        from_cache_command=False,
        profile_type: Optional[str] = None,
        search_text: Optional[str] = None,
    ):
        if not self.available_profiles:
            data = []
            if not profile_type or profile_type == 'my-access':
                self.listed_profiles = None
                access_limit = int(self.config.my_access_retrieval_limit)
                increase = 0
                while (access_data := self.b.my_access.list(search_text=search_text, size=access_limit + increase))[
                    'count'
                ] > len(access_data['accesses']) and len({a['papId'] for a in access_data['accesses']}) < access_limit:
                    increase += max(25, round(access_data['count'] * 0.25))
                apps = {a['appContainerId']: a for a in access_data.get('apps', [])}
                envs = {e['environmentId']: e for e in access_data.get('environments', [])}
                profiles = {p['papId']: p for p in access_data.get('profiles', [])}
                accesses = [
                    ([a['appContainerId'], a['environmentId'], a['papId']]) for a in access_data.get('accesses', [])
                ]
                access_output = []
                for app_id, env_id, profile_id in accesses:
                    app = apps[app_id]
                    env = envs[env_id]
                    profile = profiles[profile_id]
                    row = {
                        '2_part_profile_format_allowed': app['requiresHierarchicalModel'],
                        'app_description': app['appDescription'],
                        'app_id': app_id,
                        'app_name': app['catalogAppDisplayName'],
                        'app_type': app['catalogAppName'],
                        'env_description': env['environmentDescription'],
                        'env_id': env_id,
                        'env_name': env['environmentName'],
                        'env_properties': env['profileEnvironmentProperties'],
                        'env_short_name': env['alternateEnvironmentName'],
                        'profile_allows_console': app.get('consoleAccess', False),
                        'profile_allows_programmatic': app.get('programmaticAccess', False),
                        'profile_description': profile['papDescription'],
                        'profile_id': profile_id,
                        'profile_name': profile['papName'],
                        'session_attributes': profile['sessionAttributes'],
                    }
                    if row not in access_output:
                        access_output.append(row)
                data += access_output[:access_limit] if access_limit else access_output
            if self.b.feature_flags.get('server-access') and (not profile_type or profile_type == 'my-resources'):
                resource_limit = int(self.config.my_resources_retrieval_limit)
                profiles = self.b.my_resources.list(search_text=search_text, size=resource_limit)
                if resource_limit:
                    profiles = profiles['data']
                for item in profiles:
                    row = {
                        '2_part_profile_format_allowed': False,
                        'app_description': None,
                        'app_id': None,
                        'app_name': None,
                        'app_type': 'Resources',
                        'env_description': None,
                        'env_id': item['resourceId'],
                        'env_name': item['resourceName'],
                        'env_properties': item.get('resourceLabels', {}),
                        'env_short_name': item['resourceName'],
                        'profile_allows_console': False,
                        'profile_allows_programmatic': True,
                        'profile_description': None,
                        'profile_id': item['profileId'],
                        'profile_name': item['profileName'],
                    }
                    data.append(row)
            self.available_profiles = data
            if not from_cache_command and self.config.auto_refresh_profile_cache():
                self.cache_profiles()
            if not from_cache_command and self.config.auto_refresh_kube_config():
                self.construct_kube_config()

    def construct_kube_config(self, from_cache_command=False):
        if self.from_helper_console_script:
            return

        if from_cache_command:
            self.login()
            self._set_available_profiles(from_cache_command=from_cache_command)

        profiles = []
        for p in self.available_profiles:
            if p['app_type'].lower() == 'kubernetes' and p['env_properties']:
                props = p['env_properties']
                url = props.get('apiServerUrl')
                cert = props.get('certificateAuthorityData')
                if props and all([url, cert]):
                    profiles.append(
                        {
                            'app': p['app_name'],
                            'env': p['env_name'],
                            'profile': p['profile_name'],
                            'url': url,
                            'cert': cert,
                            'session_attributes': p['session_attributes'],
                        }
                    )

        try:
            from .helpers.kube_config_builder import build_kube_config  # lazy import as not everyone will want this

            build_kube_config(
                profiles=profiles, config=self.config, username=self.b.my_access.whoami()['username'], cli=self
            )
        except Exception as e:  # do NOT fail the CLI invocation because of this
            self.print(f'error auto-generating the Britive managed kube config file: {e!s}')

    def _get_app_type(self, application_id):
        self._set_available_profiles()
        for profile in self.available_profiles:
            if profile['app_id'] == application_id:
                return profile['app_type']
        if self.config.my_access_retrieval_limit:
            return next(
                iter(
                    a['catalogAppName']
                    for a in self.b.get(f'{self.b.base_url}/access/apps')
                    if a['appContainerId'] == application_id
                )
            )
        raise click.ClickException(f'Application {application_id} not found')

    def __get_cloud_credential_printer(
        self,
        app_type,
        console,
        mode,
        profile,
        silent,
        credentials,
        aws_credentials_file,
        gcloud_key_file,
        k8s_processor,
    ):
        if app_type in ['AWS', 'AWS Standalone']:
            return printer.AwsCloudCredentialPrinter(
                console=console,
                mode=mode or self.config.aws_default_checkout_mode(),  # handle the aws default_checkout_mode here
                profile=profile,
                credentials=credentials,
                silent=silent,
                cli=self,
                aws_credentials_file=aws_credentials_file,
            )
        if app_type in ['Azure']:
            return printer.AzureCloudCredentialPrinter(
                console=console, mode=mode, profile=profile, credentials=credentials, silent=silent, cli=self
            )
        if app_type in ['GCP', 'GCP Standalone']:
            return printer.GcpCloudCredentialPrinter(
                console=console,
                mode=mode,
                profile=profile,
                credentials=credentials,
                silent=silent,
                cli=self,
                gcloud_key_file=gcloud_key_file,
            )
        if app_type in ['Kubernetes']:
            return printer.KubernetesCredentialPrinter(
                console=console,
                mode=mode,
                profile=profile,
                credentials=credentials,
                silent=silent,
                cli=self,
                k8s_processor=k8s_processor,
            )
        if app_type in ['OpenShift']:
            return printer.OpenShiftCredentialPrinter(
                console=console, mode=mode, profile=profile, credentials=credentials, silent=silent, cli=self
            )
        if app_type in ['Resources']:
            return printer.ResourcesCredentialPrinter(profile=profile, credentials=credentials, silent=silent, cli=self)
        return printer.GenericCloudCredentialPrinter(
            console=console,
            mode=mode,
            profile=profile,
            credentials=credentials,
            silent=silent,
            cli=self,
        )

    def _resource_checkin(self, profile):
        resource_name, profile_name = self._split_resource_profile_into_parts(profile=profile)
        self.login()
        self.b.my_resources.checkin_by_name(profile_name=profile_name[0], resource_name=resource_name)

    def _access_checkin(self, profile, console):
        self.login()
        self._set_available_profiles()
        parts = self._split_profile_into_parts(profile)

        ids = self._convert_names_to_ids(
            profile_name=parts['profile'], environment_name=parts['env'], application_name=parts['app']
        )

        access_type = 'CONSOLE' if console else 'PROGRAMMATIC'

        transaction_id = None
        application_type = None
        for checked_out_profile in self.b.my_access.list_checked_out_profiles():
            same_env = checked_out_profile['environmentId'] == ids['environment_id']
            same_profile = checked_out_profile['papId'] == ids['profile_id']
            same_access_type = checked_out_profile['accessType'] == access_type
            if all([same_env, same_profile, same_access_type]):
                transaction_id = checked_out_profile['transactionId']

                for available_profile in self.available_profiles:
                    same_env_2 = checked_out_profile['environmentId'] == available_profile['env_id']
                    same_profile_2 = checked_out_profile['papId'] == available_profile['profile_id']
                    if all([same_env_2, same_profile_2, access_type == 'PROGRAMMATIC']):
                        application_type = available_profile['app_type'].lower()
                        break
                break
        if not transaction_id:
            raise ValueError('no checked out profile found for the given profile')

        self.b.my_access.checkin(transaction_id=transaction_id)

        if application_type in ['aws', 'aws standalone']:
            self.clear_cached_aws_credentials(profile)
        if application_type in ['gcp']:
            self.clear_gcloud_auth_key_files(profile=profile)

    def checkin(self, profile, console, profile_type: str = 'my-access'):
        if self._profile_is_for_resource(profile=profile, profile_type=profile_type):
            self._resource_checkin(profile=profile)
        else:
            self._access_checkin(profile=profile, console=console)

    def _checkout(
        self,
        app_name,
        blocktime,
        env_name,
        justification,
        maxpolltime,
        otp,
        profile_name,
        programmatic,
        ticket_id,
        ticket_type,
        mode=None,
        checkout_variable_values=None,
    ):
        try:
            self.login()

            ids = self._convert_names_to_ids(
                profile_name=profile_name, environment_name=env_name, application_name=app_name
            )

            variable_parameters = {}
            if checkout_variable_values is not None:
                access_type = 'PROGRAMMATIC' if programmatic else 'CONSOLE'
                for active in self.b.my_access.list_checked_out_profiles():
                    if (
                        active.get('papId') == ids['profile_id']
                        and active.get('environmentId') == ids['environment_id']
                        and active.get('accessType') == access_type
                        and active.get('checkedIn') is None
                    ):
                        raise click.ClickException(
                            'This profile is already checked out; check it in before supplying checkout variables.'
                        )
                variable_parameters['checkout_variable_values'] = checkout_variable_values
            return self.b.my_access.checkout(
                environment_id=ids['environment_id'],
                include_credentials=True,
                justification=justification,
                max_wait_time=maxpolltime,
                otp=otp,
                profile_id=ids['profile_id'],
                programmatic=programmatic,
                progress_func=self.checkout_callback_printer,  # callback will handle silent, isatty, etc.
                ticket_id=ticket_id,
                ticket_type=ticket_type,
                wait_time=blocktime,
                **variable_parameters,
            )
        except exceptions.ApprovalRequiredButNoJustificationProvided as e:
            if mode == 'awscredentialprocess':
                raise e
            raise click.ClickException('approval required and no justification provided.') from e
        except exceptions.StepUpAuthRequiredButNotProvided as e:
            raise click.ClickException('Step Up Authentication required and no OTP provided.') from e
        except ValueError as e:
            raise click.BadParameter(str(e)) from e
        except Exception as e:
            if 'programmatic access is not enabled' in str(e).lower():
                # attempt to automatically checkout console access instead
                # this is a cli only feature - not available in the sdk
                self.print('no programmatic access available - checking out console access instead')
                return {
                    **self._checkout(
                        app_name,
                        blocktime,
                        env_name,
                        justification,
                        maxpolltime,
                        otp,
                        profile_name,
                        False,
                        ticket_id,
                        ticket_type,
                        mode,
                        checkout_variable_values=checkout_variable_values,
                    ),
                    'console-fallback': True,
                }
            raise e

    def _check_cache(self, passphrase: Optional[str], profile_name: str, mode: str) -> Optional[dict]:
        credentials = Cache(passphrase=passphrase).get_credentials(profile_name=profile_name, mode=mode)
        if credentials:
            expiration_timestamp_str = jmespath.search(
                expression=self.cachable_modes[mode]['expiration_jmespath'], data=credentials
            ).replace('Z', '')
            expires = datetime.fromisoformat(expiration_timestamp_str)
            if datetime.utcnow() < expires:
                return credentials
        return None

    @staticmethod
    def _should_check_force_renew(app, force_renew, console):
        return app in ['AWS', 'AWS Standalone'] and force_renew and not console

    def _split_profile_into_parts(self, profile):
        profile_real = self.config.profile_aliases.get(profile.lower(), profile)
        parts = profile_split(profile_real)
        if len(parts) == 2:  # handle shortcut for profiles where the app and environment name are the same
            parts = [parts[0], parts[0], parts[1]]
        if len(parts) != 3:
            raise click.ClickException('Provided profile string does not have the required parts.')
        return {'app': parts[0], 'env': parts[1], 'profile': parts[2]}

    def _extend_checkout(self, profile, console):
        self.login()
        parts = self._split_profile_into_parts(profile)
        self.b.my_access.extend_checkout_by_name(
            application_name=parts['app'],
            environment_name=parts['env'],
            profile_name=parts['profile'],
            programmatic=not console,
        )

    def _save_alias(self, alias, profile):
        if alias:
            self.config.save_profile_alias(alias=alias, profile=profile.lower())

    def _split_resource_profile_into_parts(self, profile):
        real_profile_name = self.config.profile_aliases.get(profile.lower(), profile).lower()
        if real_profile_name.startswith(self.resource_profile_prefix):
            real_profile_name = real_profile_name.replace(self.resource_profile_prefix, '')
        resource_name, profile_name = real_profile_name.split('/', maxsplit=1)
        profile_name = profile_name.split('/')
        return resource_name, profile_name

    def _profile_is_for_resource(self, profile, profile_type):
        if profile_type == 'my-resources':
            return True
        real_profile_name = self.config.profile_aliases.get(profile.lower(), profile).lower()
        return real_profile_name.startswith(self.resource_profile_prefix)

    def _resource_checkout(
        self,
        blocktime,
        justification,
        maxpolltime,
        profile,
        ticket_id,
        ticket_type,
        checkout_variable_values=None,
        otp=None,
    ):
        try:
            self.login()
            resource_name, profile_name = self._split_resource_profile_into_parts(profile=profile)
            variable_parameters = {}
            if checkout_variable_values is not None:
                for active in self.b.my_resources.list_checked_out_profiles():
                    if (
                        (active.get('resourceName') or '').lower() == resource_name.lower()
                        and (active.get('profileName') or '').lower() == profile_name[0].lower()
                        and active.get('checkedInTime') is None
                    ):
                        raise click.ClickException(
                            'This resource profile is already checked out; '
                            'check it in before supplying checkout variables.'
                        )
                variable_parameters['checkout_variable_values'] = checkout_variable_values
            return self.b.my_resources.checkout_by_name(
                include_credentials=True,
                justification=justification,
                max_wait_time=maxpolltime,
                otp=otp,
                profile_name=profile_name[0],
                progress_func=self.checkout_callback_printer,  # callback will handle silent, isatty, etc.
                resource_name=resource_name,
                response_template=profile_name[1] if len(profile_name) > 1 else None,
                ticket_id=ticket_id,
                ticket_type=ticket_type,
                wait_time=blocktime,
                **variable_parameters,
            )['credentials']
        except exceptions.ApprovalRequiredButNoJustificationProvided as e:
            raise click.ClickException('approval required and no justification provided.') from e
        except exceptions.StepUpAuthRequiredButNotProvided as e:
            raise click.ClickException('Step Up Authentication required and no OTP provided.') from e

    def _access_checkout(
        self,
        alias,
        blocktime,
        console,
        extend,
        force_renew,
        justification,
        maxpolltime,
        mode,
        otp,
        passphrase,
        profile,
        ticket_id,
        ticket_type,
        verbose,
        checkout_variable_values=None,
    ):
        # handle this special use case and quit
        if extend:
            self._extend_checkout(profile, console)
            return None

        self.verbose_checkout = verbose
        app_type = None
        cached_credentials_found = False
        console_fallback = False
        credentials = None
        k8s_processor = None

        # handle kube-exec since the profile is actually going to be passed in via another method
        # and perform some basic validation so we don't waste time performing a checkout when we
        # will not be able to return a response back to kubectl via the exec command
        if mode == 'kube-exec':
            from .helpers.k8s_exec_credential_builder import KubernetesExecCredentialProcessor

            k8s_processor = KubernetesExecCredentialProcessor()

        # these 3 modes implicitly say that console access should be checked out without having to provide
        # the --console flag
        if mode and (mode == 'console' or mode.startswith('browser') or mode.startswith('os-')):
            console = True
            if mode.startswith('browser'):
                self.browser = mode.replace('browser-', '')
            else:
                self.browser = default_browser

        self._validate_justification(justification)

        if mode in self.cachable_modes:
            self.silent = True
            app_type = self.cachable_modes[mode]['app_type']
            credentials = self._check_cache(passphrase, alias or profile, mode)
            if credentials:
                cached_credentials_found = True

        parts = self._split_profile_into_parts(profile)

        params = {
            'app_name': parts['app'],
            'blocktime': blocktime,
            'env_name': parts['env'],
            'justification': justification,
            'maxpolltime': maxpolltime,
            'mode': mode,
            'otp': otp,
            'profile_name': parts['profile'],
            'programmatic': not console,
            'ticket_id': ticket_id,
            'ticket_type': ticket_type,
        }
        if checkout_variable_values is not None:
            params['checkout_variable_values'] = checkout_variable_values

        if not cached_credentials_found:
            if mode in self.cachable_modes:
                with CheckoutLock(profile_key=alias or profile, mode=mode):
                    credentials = self._check_cache(passphrase, alias or profile, mode)
                    if credentials:
                        cached_credentials_found = True
                    else:
                        response = self._checkout(**params)
                        app_type = self._get_app_type(response['appContainerId'])
                        credentials = response['credentials']
                        console_fallback = response.get('console-fallback')
                        Cache(passphrase=passphrase).save_credentials(
                            profile_name=alias or profile, credentials=credentials, mode=mode
                        )
            else:
                response = self._checkout(**params)
                app_type = self._get_app_type(response['appContainerId'])
                credentials = response['credentials']
                console_fallback = response.get('console-fallback')

        if self._should_check_force_renew(app_type, force_renew, console):
            expiration = datetime.fromisoformat(credentials['expirationTime'].replace('Z', ''))
            now = datetime.utcnow()
            diff = (expiration - now).total_seconds() / 60.0
            if diff < force_renew:
                self.print('checking in the profile to get renewed credentials....standby')
                self.checkin(profile=profile, console=console)
                response = self._checkout(**params)
                credentials = response['credentials']
                console_fallback = response.get('console-fallback')
                if mode in self.cachable_modes:
                    Cache(passphrase=passphrase).save_credentials(
                        profile_name=alias or profile, credentials=credentials, mode=mode
                    )

        return app_type, console_fallback, credentials, k8s_processor

    def checkout(
        self,
        alias,
        aws_credentials_file,
        blocktime,
        console,
        extend,
        force_renew,
        gcloud_key_file,
        justification,
        maxpolltime,
        mode,
        otp,
        passphrase,
        profile,
        verbose,
        ticket_id: Optional[str] = None,
        ticket_type: Optional[str] = None,
        profile_type: str = 'my-access',
        checkout_variable_values: Optional[dict] = None,
    ):
        if checkout_variable_values is not None:
            if extend:
                raise click.UsageError('--checkout-variable-values cannot be combined with --extend.')
            if mode in self.cachable_modes:
                raise click.UsageError('--checkout-variable-values cannot be used with credential-cache modes.')
            click.echo(
                'Checkout variables apply only to new checkouts; the SDK may reuse a session created concurrently.',
                err=True,
            )
        if self._profile_is_for_resource(profile=profile, profile_type=profile_type):
            app_type = 'Resources'
            k8s_processor = None
            console_fallback = False
            credentials = self._resource_checkout(
                blocktime=blocktime,
                justification=justification,
                maxpolltime=maxpolltime,
                profile=profile,
                ticket_id=ticket_id,
                ticket_type=ticket_type,
                checkout_variable_values=checkout_variable_values,
                otp=otp,
            )
        else:
            result = self._access_checkout(
                alias=alias,
                blocktime=blocktime,
                console=console,
                extend=extend,
                force_renew=force_renew,
                justification=justification,
                maxpolltime=maxpolltime,
                mode=mode,
                otp=otp,
                passphrase=passphrase,
                profile=profile,
                ticket_id=ticket_id,
                ticket_type=ticket_type,
                verbose=verbose,
                checkout_variable_values=checkout_variable_values,
            )
            if result is None:  # --extend has completed and has no credentials to print.
                return
            app_type, console_fallback, credentials, k8s_processor = result

        # do this down here, so we know that the profile is valid and a checkout was successful
        self._save_alias(alias=alias, profile=profile)

        self.__get_cloud_credential_printer(
            app_type,
            console or console_fallback,
            mode,
            alias or profile,
            self.silent,
            credentials,
            aws_credentials_file,
            gcloud_key_file,
            k8s_processor,
        ).print()

    def configure_tenant(self, tenant, alias, output_format):
        self.config.save_tenant(tenant=tenant, alias=alias, output_format=output_format)

    def configure_global(self, default_tenant_name, output_format, backend):
        self.config.save_global(default_tenant_name=default_tenant_name, output_format=output_format, backend=backend)

    def viewsecret(self, path, blocktime, justification, otp, maxpolltime):
        self._validate_justification(justification)
        self.login()

        try:
            value = self.b.my_secrets.view(
                path=path, justification=justification, otp=otp, wait_time=blocktime, max_wait_time=maxpolltime
            )
        except exceptions.AccessDenied as e:
            raise click.ClickException('user does not have access to the secret.') from e
        except exceptions.ApprovalRequiredButNoJustificationProvided as e:
            raise click.ClickException('approval required and no justification provided.') from e
        except exceptions.StepUpAuthRequiredButNotProvided as e:
            raise click.ClickException('Step Up Authentication required and no OTP provided.') from e

        # handle the generic note template type for a better UX
        if len(value) == 1 and 'Note' in value:
            value = value['Note']

        # if the value can be converted from JSON to python dict, do it
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            pass
        except TypeError:
            pass

        # and finally print the secret data
        self.print(value, ignore_silent=True)

    def downloadsecret(self, path, blocktime, justification, otp, maxpolltime, file):
        self._validate_justification(justification)
        self.login()

        try:
            response = self.b.my_secrets.download(
                path=path, justification=justification, otp=otp, wait_time=blocktime, max_wait_time=maxpolltime
            )
        except exceptions.AccessDenied as e:
            raise click.ClickException('user does not have access to the secret.') from e
        except exceptions.ApprovalRequiredButNoJustificationProvided as e:
            raise click.ClickException('approval required and no justification provided.') from e
        except exceptions.StepUpAuthRequiredButNotProvided as e:
            raise click.ClickException('Step Up Authentication required and no OTP provided.') from e

        filename_from_secret = response['filename']
        content = response['content_bytes']

        if file == '-':
            try:
                self.print(content.decode('utf-8'), ignore_silent=True)
            except UnicodeDecodeError as e:
                raise click.ClickException(
                    'Secret file contents cannot be decoded to utf-8. Save the contents of the file to disk instead.'
                ) from e
            return

        filename = file or filename_from_secret
        path = str(Path(filename).absolute())
        with private_writer(path, binary=True) as f:
            f.write(content)
        self.print(f'wrote contents of secret file to {path}')

    def cache_profiles(self, from_cache_command=False):
        if self.from_helper_console_script:
            return
        profiles = []

        if from_cache_command:
            self.login()
            self._set_available_profiles(from_cache_command=from_cache_command)

        for p in self.available_profiles:
            profile = self.escape_profile_element(p['app_name'])
            profile += '/'

            if not p['2_part_profile_format_allowed']:
                profile += self.escape_profile_element(p['env_name'])
                profile += '/'

            profile += self.escape_profile_element(p['profile_name'])
            profiles.append(profile)
        Cache().save_profiles(profiles)

    @staticmethod
    def escape_profile_element(element):
        if element is None:
            element = 'resources'
        return element.replace('/', '\\/')

    @staticmethod
    def cache_clear():
        Cache().clear()
        Cache().clear_kubeconfig()

    @staticmethod
    def clear_kubeconfig():
        Cache().clear_kubeconfig()

    def configure_update(self, section, field, value):
        self.config.update(section=section, field=field, value=value)

    def configure_list(self, section, field):
        import toml

        click.echo(toml.dumps(self.config.list(section=section, field=field)))

    def request_submit(self, profile, justification, ticket_id, ticket_type):
        self._validate_justification(justification)
        self.login()
        parts = self._split_profile_into_parts(profile)

        ids = self._convert_names_to_ids(
            profile_name=parts['profile'], environment_name=parts['env'], application_name=parts['app']
        )

        self.b.my_access.request_approval(
            block_until_disposition=False,
            environment_id=ids['environment_id'],
            justification=justification,
            profile_id=ids['profile_id'],
            ticket_id=ticket_id,
            ticket_type=ticket_type,
        )

    def request_withdraw(self, profile):
        self.login()
        parts = self._split_profile_into_parts(profile)

        ids = self._convert_names_to_ids(
            profile_name=parts['profile'], environment_name=parts['env'], application_name=parts['app']
        )

        self.b.my_access.withdraw_approval_request(profile_id=ids['profile_id'], environment_id=ids['environment_id'])

    @staticmethod
    def build_gcloud_key_file_for_gcloudauthexec(profile: str):
        profile_hash = hashlib.sha256(string=profile.encode('utf-8')).hexdigest()
        return f'gcloudauthexec-{profile_hash}.json'

    def clear_gcloud_auth_key_files(self, profile: Optional[str] = None):
        if profile:  # we want to attempt a gcloud cli command
            import subprocess  # lazy load as this will not always be needed

            # build the path to the key file in question
            key_file = self.build_gcloud_key_file_for_gcloudauthexec(profile=profile)
            path = Path(self.config.gcloud_key_file_path) / key_file

            if path.exists():  # we have a valid gcloudauthexec key file, so we know there was a checkout with this mode
                try:
                    with open(str(path), encoding='utf-8') as f:
                        credentials = json.loads(f.read())
                    commands = ['gcloud', 'auth', 'revoke', credentials['client_email'], '--verbosity=error']
                    self.debug(' '.join(commands))
                    subprocess.run(commands, check=True)

                    gcloud_default_account = self.config.gcloud_default_account()

                    if gcloud_default_account:
                        commands = [
                            'gcloud',
                            'config',
                            'set',
                            'account',
                            gcloud_default_account,  # no need for "" here as subprocess will properly escape
                            '--verbosity=error',
                        ]
                        self.debug(' '.join(commands))
                        subprocess.run(commands, check=True)
                except Exception as e:
                    self.print(f'could not reset gcloud CLI active account due to issue: {e!s}')
        self.config.clear_gcloud_auth_key_files(profile=profile)

    def api(self, method, parameters: dict, query=None):
        self.login()

        # clean up parameters - need to load json as dict if json string is provided and handle file inputs
        computed_parameters = {}
        open_file_keys = []
        try:
            for key, value in parameters.items():
                computed_key = key.replace('-', '_')
                computed_value = value

                if value.lower() == 'none':
                    computed_value = None

                if value.startswith('file://'):
                    filepath = value.replace('file://', '')
                    path = Path(filepath)
                    with open(str(path), encoding='utf-8') as f:
                        computed_value = f.read().strip()

                if value.startswith('fileb://'):
                    filepath = value.replace('fileb://', '')
                    path = Path(filepath)
                    computed_value = open(str(path), 'rb')  # noqa: SIM115
                    open_file_keys.append(computed_key)

                try:
                    computed_parameters[computed_key] = json.loads(computed_value)
                except json.JSONDecodeError:
                    computed_parameters[computed_key] = computed_value
                except Exception:  # not sure what else we would do so just default to the value provided
                    computed_parameters[computed_key] = computed_value
        except AttributeError as e:
            raise click.ClickException(f'invalid parameters {parameters} provided.') from e

        # determine the sdk method we need to execute, starting at the base Britive class
        func = self.b
        try:
            for m in method.split('.'):
                func = getattr(func, m)
        except Exception as e:
            raise click.ClickException(f'invalid method {method} provided.') from e

        # execute the method with the computed parameters
        response = func(**computed_parameters)

        # close any files we opened due to fileb:// prefix
        for key in open_file_keys:
            with contextlib.suppress(Exception):
                computed_parameters[key].close()

        # output the response, optionally filtering based on provided jmespath query/search
        self.print(jmespath.search(query, response) if query else response, ignore_silent=True)

    # yes - this method exits in b.my_access as _get_profile_and_environment_ids_given_names
    # but we are doing additional business logic here to enhance the cli experience so there is
    # a need to duplicate some of this logic (although we are doing additional work here so the logic is
    # not 100% duplicated)
    def _convert_names_to_ids(self, profile_name: str, environment_name: str, application_name: str) -> dict:
        # set the available profiles if this is not already done
        self._set_available_profiles()

        # do some sanitization just in case
        profile_name = profile_name.lower().strip()
        environment_name = environment_name.lower().strip()
        application_name = application_name.lower().strip()

        found_profiles = {}

        # collect relevant profile/environment combinations to which the identity is entitled
        for profile in self.available_profiles:
            if profile['app_name'] and profile['app_name'].lower() != application_name:
                # kick out all the unmatched applications
                continue
            if profile['profile_name'].lower() != profile_name:  # kick out the unmatched profiles
                continue

            # if we get here we know we are on a record that is the right app and right profile

            found_profile_id = profile['profile_id']

            if found_profile_id not in found_profiles:
                found_profiles[found_profile_id] = []

            # load up multiple options
            env_options = [profile['env_name'].lower(), profile['env_id'].lower(), profile['env_short_name'].lower()]

            if environment_name in env_options:
                found_profiles[found_profile_id].append(profile['env_id'])

        # let's first check to ensure we have only 1 profile
        if len(found_profiles) == 0:
            if self.config.my_access_retrieval_limit:
                try:
                    app_id = next(
                        iter(
                            a['appContainerId']
                            for a in self.b.get(f'{self.b.base_url}/access/apps')
                            if a['catalogAppDisplayName'].lower() == application_name
                        )
                    )
                    env_id = next(
                        iter(
                            e['environmentId']
                            for e in self.b.get(f'{self.b.base_url}/access/apps/{app_id}/environments')
                            if e['environmentName'].lower() == environment_name
                            or e['environmentId'] == environment_name
                            or e['alternateEnvironmentName'].lower() == environment_name
                        )
                    )
                    pap_id = next(
                        iter(
                            p['papId']
                            for p in self.b.get(f'{self.b.base_url}/access/apps/{app_id}/environments/{env_id}/paps')
                            if p['papName'].lower() == profile_name
                        )
                    )
                    return {'profile_id': pap_id, 'environment_id': env_id}
                except StopIteration:
                    pass
            raise click.ClickException('no profile found with the provided application, environment, and profile names')
        if len(found_profiles) > 1:
            raise click.ClickException('multiple matching profiles found - cannot determine which profile to use')

        # and now we can check to ensure we have only 1 environment
        found_profile_id = next(iter(found_profiles))
        possible_environments = found_profiles[found_profile_id]
        if len(possible_environments) == 0:
            raise click.ClickException('no profile found with the provided application, environment, and profile names')
        if len(possible_environments) > 1:
            raise click.ClickException('multiple matching profiles found - cannot determine which profile to use')

        return {'profile_id': found_profile_id, 'environment_id': possible_environments[0]}

    @staticmethod
    def _validate_justification(justification: str):
        if justification and len(justification) > 255:
            raise ValueError('justification cannot be longer than 255 characters.')

    def ssh_aws_ssm_proxy(self, username, hostname, push_public_key, port_number, key_source):
        self.silent = True
        helper = hostname.split('.')
        instance_id = helper[0]
        aws_profile = None  # will drop to using standard aws boto3/cli profile provider chain
        aws_region = None  # will drop to using standard aws boto3/cli region provider chain
        if len(helper) > 1:
            aws_profile = helper[1]
        if len(helper) > 2:
            aws_region = helper[2]

        if push_public_key:
            details = self._ssh_generate_key(username=username, hostname=hostname, key_source=key_source)
            self._ssh_aws_push_key(
                instance_id=instance_id,
                aws_profile=aws_profile,
                aws_region=aws_region,
                username=username,
                key_pair=details['key_pair'],
            )

        commands = [
            'aws',
            'ssm',
            'start-session',
            f'--parameters portNumber={port_number}',
            '--document-name AWS-StartSSHSession',
            f'--target {instance_id}',
        ]

        if aws_profile:
            commands.append(f'--profile {aws_profile}')
        if aws_region:
            commands.append(f'--region {aws_region}')

        self.print(' '.join(commands), ignore_silent=True)

    @staticmethod
    def _ssh_generate_key_pair():
        # doing imports here as these packages are not a requirement to use pybritive in general
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import rsa

        private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

        pem_private_key = private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        )

        pem_public_key = private_key.public_key().public_bytes(
            encoding=serialization.Encoding.OpenSSH, format=serialization.PublicFormat.OpenSSH
        )

        return {'private': pem_private_key, 'public': pem_public_key}

    def _ssh_generate_key(self, username, hostname, key_source):
        # doing imports here as these packages are not a requirement to use pybritive in general

        # these 3 ship with python3.x
        import glob
        import subprocess
        import time

        key_pair = self._ssh_generate_key_pair()

        # let's do the right thing and clean up old ephemeral keys
        ssh_dir = Path(self.config.path).parent.absolute() / 'ssh'
        private_directory(ssh_dir)
        if key_source == 'ssh-agent':
            # cleanup any old ssh keys that were randomly generated
            now = int(time.time())
            for key in glob.glob(f'{ssh_dir!s}/random-*'):
                file = key.split('/')[-1].split('.')[0]
                expiration = int(file.split('-')[2])
                if expiration < now:
                    Path(key).unlink(missing_ok=True)

            pem_file = ssh_dir / f'random-{uuid.uuid4().hex}-{now + 60}.pem'
        elif key_source == 'static':
            pem_file = ssh_dir / f'{hostname}.{username}.pem'
            if pem_file.parent != ssh_dir:
                raise click.ClickException('Invalid SSH key filename.')
        else:
            raise ValueError(f'invalid --key-source value {key_source}')

        # we only need to persist the private key locally
        # as the public key is just pushed to the ec2 instance
        # as a string in the ec2 instance connect api call (no file
        # reference)
        with private_writer(pem_file, mode=0o400) as f:
            f.write(key_pair['private'].decode())

        # and if we are using ssh-agent we need to add the private key via ssh-add
        if key_source == 'ssh-agent':
            subprocess.run(['ssh-add', '-t', '60', '-q', str(pem_file)], check=False)

        return {'private_key_filename': pem_file, 'key_pair': key_pair}

    @staticmethod
    def build_import_exception_message(extras: str):
        return f'required packages not found. run `pip3 install pybritive[{extras}]`'

    @staticmethod
    def _ssh_aws_push_key(aws_profile, aws_region, instance_id, username, key_pair):
        try:
            import boto3
        except ImportError as e:
            raise click.ClickException(BritiveCli.build_import_exception_message('aws')) from e

        # we know we will be pushing the key to the instance so establish the
        # boto3 clients which are required to perform those actions
        session = boto3.Session(profile_name=aws_profile, region_name=aws_region)
        eic = session.client('ec2-instance-connect')
        ec2 = session.client('ec2')

        # now push the key
        az = ec2.describe_instances(InstanceIds=[instance_id])['Reservations'][0]['Instances'][0]['Placement'][
            'AvailabilityZone'
        ]

        eic.send_ssh_public_key(
            InstanceId=instance_id,
            InstanceOSUser=username,
            SSHPublicKey=key_pair['public'].decode(),
            AvailabilityZone=az,
        )

    def ssh_aws_openssh_config(self, push_public_key, key_source):
        lines = ['Match host i-*,mi-*']
        if push_public_key:
            commands = [
                '\tProxyCommand eval $(pybritive ssh aws ssm-proxy --hostname %h',
                '--username %r --port-number %p --push-public-key',
                f'--key-source {key_source})',
            ]
            lines.append(' '.join(commands))

            if key_source == 'static':
                ssh_dir = Path(self.config.path).parent.absolute() / 'ssh'
                lines.append(f'\tIdentityFile {ssh_dir!s}/%h.%r.pem')
        else:
            line = '\tProxyCommand eval $(pybritive ssh aws ssm-proxy --hostname %h --username %r --port-number %p)'
            lines.append(line)

        self.print('Add the below Match directive to your SSH config file, after all Host directives.')
        self.print('This file is generally located at ~/.ssh/config.')
        self.print('Additional SSH config parameters can be added as required.')
        self.print('The below directive is the minimum required configuration.')
        self.print('')
        self.print('')
        self.print('\n'.join(lines))

    @staticmethod
    def aws_console(profile, duration, browser):
        # doing imports here as these packages are not a requirement to use pybritive in general

        # requests is a hard requirement for pybritive (via britive sdk)
        # and webbrowser ships with python3.x
        import webbrowser

        import requests

        # this is the one that may not be available so be careful
        try:
            import boto3
        except ImportError as e:
            raise click.ClickException(BritiveCli.build_import_exception_message('aws')) from e

        creds = boto3.Session(profile_name=profile).get_credentials()
        session_id = creds.access_key
        session_key = creds.secret_key
        session_token = creds.token
        json_creds = json.dumps({'sessionId': session_id, 'sessionKey': session_key, 'sessionToken': session_token})

        # Make request to AWS federation endpoint to get sign-in token. Construct the parameter string with
        # the sign-in action request and the JSON document with temporary credentials as parameters.

        params = {'Action': 'getSigninToken', 'SessionDuration': duration, 'Session': json_creds}

        url = 'https://signin.aws.amazon.com/federation'

        response = requests.get(url, params=params, timeout=15)

        signin_token = None
        try:
            signin_token = json.loads(response.text)
        except json.decoder.JSONDecodeError as je:
            raise click.ClickException(
                'Credentials have expired or another issue occurred. Please re-authenticate and try again.'
            ) from je

        params = {
            'Action': 'login',
            'Issuer': 'pybritive',
            'Destination': 'https://console.aws.amazon.com/',
            'SigninToken': signin_token['SigninToken'],
        }

        # using requests.prepare() here to  help construct the url (with url encoding, etc.)
        # vs. doing it "manually" - we do not want to actually make a request to the url in python
        # but use the url to pop open a browser
        console_url = requests.Request('GET', url, params=params).prepare().url

        webbrowser.get(using=browser).open(console_url)

    def get_request_details(self, request_id, approver=False, approver_group_id=None):
        self.login()
        try:
            if approver_group_id is not None:
                response = self.b.my_requests.get_approver_group(
                    request_id=request_id, approver_group_id=approver_group_id
                )
            elif approver:
                response = self.b.my_approvals.get(request_id=request_id)
            else:
                response = self.b.my_requests.approval_request_status(request_id=request_id)
        except exceptions.BritiveException as error:
            raise click.ClickException(str(error)) from error
        print_sdk_response(self, response)

    def request_disposition(self, request_id, decision, comments='', kill_session=False):
        self.login()
        try:
            if decision == 'approve':
                self.b.my_approvals.approve_request(request_id=request_id, comments=comments)
            elif decision == 'reject':
                self.b.my_approvals.reject_request(request_id=request_id, comments=comments)
            elif decision == 'revoke':
                self.b.my_approvals.revoke_request(request_id=request_id, comments=comments, kill_session=kill_session)
            else:
                raise ValueError('Unsupported approval decision.')
        except exceptions.BritiveException as error:
            raise click.ClickException(str(error)) from error

    def clear_cached_aws_credentials(self, profile):
        # start with the profile name that was passed in from the command
        Cache().clear_credentials(profile_name=profile)

        # then we can try to split it into parts and clear that version of the
        # profile name as well - it will not hurt anything to try to clear
        # both versions
        parts = self._split_profile_into_parts(profile)
        Cache().clear_credentials(profile_name=f'{parts["app"]}/{parts["env"]}/{parts["profile"]}')

    def ssh_gcp_identity_aware_proxy(self, username, hostname, push_public_key, port_number, key_source):
        self.silent = True
        helper = hostname.split('.')
        instance_name = helper[1]
        project = helper[2]

        import shlex
        import subprocess

        command = f'gcloud compute instances list --format json --project {project}'
        instances = json.loads(subprocess.check_output(shlex.split(command)).decode('utf-8'))

        zone = None
        metadata = None
        for instance in instances:
            if instance['name'] == instance_name:
                zone = instance['zone'].split('/')[-1]
                metadata = instance.get('metadata')

        if not zone:
            raise click.BadParameter(f'no zone found for instance {instance_name} in project {project}')

        if push_public_key:
            details = self._ssh_generate_key(username=username, hostname=hostname, key_source=key_source)

            if push_public_key == 'os-login':  # this is pretty straightforward
                public_key = details['key_pair']['public'].decode('utf-8')
                command = (
                    f'gcloud compute os-login ssh-keys add --key="{public_key}" '
                    f'--project={project} --ttl=1m --no-user-output-enabled --quiet'
                )
                subprocess.check_output(shlex.split(command))
            if push_public_key == 'instance-metadata':  # this is a bit more involved
                now = datetime.now(timezone.utc).replace(microsecond=0)

                if metadata:
                    existing_keys_str = None
                    for item in metadata.get('items', []):
                        if item['key'] == 'ssh-keys':
                            existing_keys_str = item['value']
                            break
                    future_keys = []
                    if existing_keys_str:
                        existing_keys = existing_keys_str.split('\n')

                        for key in existing_keys:
                            should_carry_forward = True

                            if 'google-ssh' in key:  # non google-ssh keys should always carry forward
                                key_details = json.loads(key.split('google-ssh')[1].strip())
                                expires = key_details['expireOn']
                                if now > datetime.fromisoformat(expires):
                                    should_carry_forward = False
                            if should_carry_forward:
                                future_keys.append(key)

                    command = 'gcloud auth list --filter=status:ACTIVE --format="value(account)" --quiet'
                    active_gcloud_user = subprocess.check_output(shlex.split(command)).decode('utf-8').strip()

                    # format is 2023-05-16T20:15:22+0000
                    google_ssh_data = {
                        'userName': active_gcloud_user,
                        'expireOn': (now + timedelta(seconds=60)).strftime('%Y-%m-%dT%H:%M:%S+0000'),
                    }
                    google_ssh_data = json.dumps(google_ssh_data, separators=(',', ':'))  # separators IMPORTANT
                    public_key = details['key_pair']['public'].decode('utf-8')
                    new_key = f'{username}:{public_key} google-ssh {google_ssh_data}'
                    future_keys.append(new_key)

                    ssh_dir = Path(self.config.path).parent.absolute() / 'ssh'
                    private_directory(ssh_dir)
                    key_file = ssh_dir / uuid.uuid4().hex
                    with private_writer(key_file) as f:
                        f.write('\n'.join(future_keys))

                    commands = [
                        'gcloud',
                        'compute',
                        'instances',
                        'add-metadata',
                        instance_name,
                        '--project',
                        project,
                        '--metadata-from-file',
                        f'ssh-keys={key_file!s}',
                        '--zone',
                        zone,
                        '--verbosity=error',
                        '--no-user-output-enabled',
                        '--quiet',
                    ]
                    subprocess.run(commands, check=False)
                    key_file.unlink(missing_ok=True)

        commands = [
            'gcloud',
            'compute',
            'start-iap-tunnel',
            instance_name,
            port_number,
            '--listen-on-stdin',
            f'--project={project}',
            f'--zone={zone}',
            '--verbosity=error',
        ]

        self.print(' '.join(commands), ignore_silent=True)

    def ssh_gcp_openssh_config(self, push_public_key, key_source):
        lines = ['Match host gcp.*']
        if push_public_key:
            commands = [
                '\tProxyCommand eval $(pybritive gcp identity-aware-proxy --hostname %h',
                f'--username %r --port-number %p --push-public-key {push_public_key}',
                f'--key-source {key_source})',
            ]
            lines.append(' '.join(commands))

            if key_source == 'static':
                ssh_dir = Path(self.config.path).parent.absolute() / 'ssh'
                lines.append(f'\tIdentityFile {ssh_dir!s}/%h.%r.pem')
        else:
            line = (
                '\tProxyCommand eval $(pybritive ssh gcp identity-aware-proxy --hostname %h --username %r '
                '--port-number %p)'
            )
            lines.append(line)

        self.print('Add the below Match directive to your SSH config file, after all Host directives.')
        self.print('This file is generally located at ~/.ssh/config.')
        self.print('Additional SSH config parameters can be added as required.')
        self.print('The below directive is the minimum required configuration.')
        self.print('')
        self.print('')
        self.print('\n'.join(lines))
