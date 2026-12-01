# Welcome to PyBritive

Full Britive documentation is available here: [docs.britive.com](https://docs.britive.com).

`pybritive` is the official CLI for communicating with the Britive Platform.

## Requirements

* Python 3.11 through 3.15
* Active Britive tenant (or nothing is really going to work)

## Installation

`pybritive` will be installed via Python `pip`.

```sh
pip install pybritive
```

Or you can always pull the latest version directly from GitHub using one of the following commands.

```sh
pip install $(curl -s https://api.github.com/repos/britive/python-cli/releases/latest \
    | jq -r '.assets[] | select(.content_type == "application/x-gzip") | .browser_download_url')
```

OR

```sh
pip install $(curl -s https://api.github.com/repos/britive/python-cli/releases/latest \
    | grep "browser_download_url.*.tar.gz" | cut -d : -f 2,3 | tr -d \")
```

The end user is free to install `pybritive` into a virtual environment or in the global scope, so it is available
everywhere.

If the `pybritive` executable is not found when attempting to invoke the program, you may need to add the location
of the `pybritive` executable to your path. This location can differ by OS and whether you are using a virtualenv or
not. The easiest way to see where executables get installed via `pip install ...` is to run the following command.

```sh
echo `python3 -m site --user-base`/bin
```

You will need to add this location to your path. The following command will do that but it is recommended to add
this command into your `.bashrc, .zshrc, etc.` file, so it will always get executed on new terminal windows.

```sh
export PATH=`python3 -m site --user-base`/bin:$PATH
```

### Proxies

Under the covers, python [`requests`](https://github.com/psf/requests) is being used to communicate with the Britive API.
As such, any functionality of `requests` can be used, including setting an HTTP proxy.

* HTTP proxies will be set via environment variables.
  * `HTTP_PROXY`
  * `HTTPS_PROXY`
  * `NO_PROXY`
  * `http_proxy`
  * `https_proxy`
  * `no_proxy`

> _Standard HTTP proxy URLs should be utilized._
>
> _Examples:_
>
> * _Unauthenticated Proxy: `http://internalproxy.domain.com:8080`_
> * _Authenticated Proxy: `http://user:pass@internalproxy.domain.com:8080`_

### Custom TLS Certificates

This can be set in the `pybritive.config` `global` settings by setting `ca_bundle`, e.g.:

```toml
[global]
default_tenant=tenant
output_format=json
credential_backend=encrypted-file
# replace "/location/of/the/CA_BUNDLE_FILE.pem" with the path to the desired CA bundle file
ca_bundle=/location/of/the/CA_BUNDLE_FILE.pem
```

Setting custom TLS certificates functionality of `requests` can also be used.

* Certificate bundles will be set via environment variables.
  * `REQUESTS_CA_BUNDLE`
  * `CURL_CA_BUNDLE` _(used as a fallback)_

> _The values of these environment variables must be a path to a directory of certificates or a specific certificate._
>
> _Example:_
> _`/path/to/certfile`_

#### Examples

__linux/macos:__

```sh
export REQUESTS_CA_BUNDLE="/usr/local/corp-proxy/cacert.pem"
```

__windows (powershell):__

```pwsh
$env:REQUESTS_CA_BUNDLE = "C:\Users\User\AppData\Local\corp-proxy\cacert.pem"
```

__windows (cmd):__

```bat
set REQUESTS_CA_BUNDLE="C:\Users\User\AppData\Local\corp-proxy\cacert.pem"
```

### Global Settings

#### `credential_backend`

The backend used to store temporary access tokens to authenticate against the Britive tenant.

_Allowed values:_ `encrypted-file` (default), `file`, or `keyring`.

#### `default_tenant`

The name of the tenant used by default: [tenant].britive-app.com.

_Allowed value:_ the name of a configured tenant alias, e.g. `[tenant-sigma]` would be `sigma`.

#### `output_format`

Display output format.

If `table` is used, an optional table format can be specified as `table-format`, formats can be found here: [table_format](https://github.com/astanin/python-tabulate#table_format).

_Allowed value:_ `json`, `yaml`, `csv`, or `table[-format]`

> _NOTE:_ the following global config settings are NOT available directly via `pybritive configure global`

#### `auto_refresh_kube_config`

Auto refresh the cached Britive managed kube config.

_Allowed value:_ `true` or `false`

#### `auto_refresh_profile_cache`

Auto refresh the cached Britive profiles.

_Allowed value:_ `true` or `false`

#### `ca_bundle`

The custom TLS certificate to use when making HTTP requests.

_Allowed value:_ the path to a custom TLS certificate, e.g. `/location/of/the/CA_BUNDLE_FILE.pem`

#### `my_access_retrieval_limit`

Limit the number of "My Access" profiles to be retrieved.

_Allowed value:_ an integer greater than `0`

#### `my_resources_retrieval_limit`

Limit the number of "My Resources" items to be retrieved.

_Allowed value:_ an integer greater than `0`

## Tenant Configuration

Before `pybritive` can connect to a Britive tenant, it needs to know some details about that tenant.
This is where `pybritive configure` will help us.

There is an easy way to tell `pybritive` about tenants.

* `pybritive configure tenant`: This will prompt (or optionally the values can be passed via flags) for tenant details.

An alias for a tenant can be created in case more than 1 tenant is configured for use. This may be the case for admins
who may have access to an EA and GA tenant.

## Tenant Selection Logic

Given the URL `https://example.britive-app.com` used to access your Britive tenant, tenant value can be provided in a
number of formats.

1. `example`
2. `example.britive-app.com`
3. `https://example.britive-app.com`

There are numerous ways to provide `pybritive` with the Britive tenant that should be used. The below list is the
order of operations for determining the tenant.

1. Value retrieved from CLI option/flag `--tenant/-t`
2. Value retrieved from environment variable `BRITIVE_TENANT`
3. Value retrieved from `~/.britive/pybritive.config` global variable `default_tenant`
4. If none of the above are available then check for configured tenants in `~/.britive/pybritive.config` and if there is
only 1 tenant configured use it
5. If all the above fail then error

## Credential Selection Logic

There are numerous ways to provide `pybritive` with the Britive credentials that should be used to authenticate to the
Britive tenant. The below list is the order of operations for determining the token to use.

1. Workload federation provider token via option/flag `--federation-provider/-P`
   * see below for more details on this option
2. Value retrieved from CLI option/flag `--token/-T`
3. Value retrieved from environment variable `BRITIVE_API_TOKEN`
4. If none of the above are available an interactive login will be performed and temporary credentials will be stored
locally for future use with `pybritive`

## `PROFILE` Parameter Construction (`checkout` and `checkin`)

The general construction of a `PROFILE` parameter for `checkout` and `checkin` (in addition to profile aliases)
is in the format `Application Name/Environment Name/Profile Name`.

Behind the scenes `pybritive` will always use this format. However, there are specific application types where
`Application Name == Environment Name`. For these application types, it is acceptable to provide a 2 part `PROFILE`
parameter in the format `Application Name/Profile Name`. `pybritive` will convert this to the required 3 part
format before interacting with backend services.

Additionally, `ls profiles -f list` and `cache profiles` will return the 2 part format where applicable. It is still
acceptable to provide the 3 part format in all cases so any existing profile aliases or other configurations will not be
impacted.

Below is the list of application types in which a 2 part format is acceptable.

* GCP
* Azure
* Oracle
* Google Workspace

The list can be generated (assuming the caller has the required permissions) on demand with the following command.

```sh
pybritive api application_management.applications.catalog \
    --query '[*].{"application type": name,"2 part format allowed":requiresHierarchicalModel}' \
    --format table
```

Additionally, the `Environment Name` can be any one of three values. AWS example values are provided.

* `environmentId` - 123456789012
* `environmentName` - 123456789012 (Sigma Labs)
* `alternateEnvironmentName` - Sigma Labs

Any of the above values in the `Environment Name` position will be accepted.

When running `ls profiles -f list` and `cache profiles`, the `environmentName` field will be shown.

## Workload Federation Providers

> _NOTE:_ Before any of the below will work there is required setup and configuration within your Britive tenant
so trust can be established between the identity provider and Britive.

`pybritive` and the Python SDK offer the capability to source an ephemeral token from a federation provider.
This use case is targeted for machines/automated workloads and removes the need to store a long-lived API token
to interact with Britive. These tokens are mapped to service identities within your Britive tenant.

At feature launch the following types of identity providers are supported for workload identity federation.

* Open ID Connect (OIDC)
* AWS STS

`pybritive` offers some native integrations with the following services.

* Github Actions
* AWS (STS)
* AWS (STS via OIDC JWT)
* Bitbucket
* Azure System Assigned Managed Identities
* Azure User Assigned Managed Identities
* Spacelift.io

For more information on [Azure Managed Identities reference](https://learn.microsoft.com/en-us/azure/active-directory/managed-identities-azure-resources/overview 'Link to Microsoft Documentaion')

It is possible to source an identity token from a different OIDC provider and explicitly set it via the `--token\-T`
flag. However, if you are using one of the above providers, a shortcut is provided to abstract away the complexity of
sourcing these tokens. Over time this list will grow. Reach out to your customer success manager if you have an identity
provider you would like added to this list.

### IdP examples

A couple of examples are below which illustrate how to use the above identity providers.

> _NOTE:_ these commands will only work if they are being run within the context of the identity provider. Otherwise,
the necessary data and connections will not be present in the execution environment.

#### GitHub Actions

```sh
# use github actions with the default OIDC audience
pybritive checkout "profile" --federation-provider github

# use github actions with a custom OIDC audience
pybritive checkout "profile" --federation-provider github-audience

# use github actions with a custom OIDC audience and set the Britive expiration (in seconds) of the generated token
pybritive checkout "profile" --federation-provider github-audience_expirationseconds

# use github actions with the default OIDC audience and set the Britive expiration (in seconds) of the generated token
pybritive checkout "profile" --federation-provider github_expirationseconds
```

#### AWS STS

```sh
# use aws sts without an AWS CLI profile (source credentials via the standard credential discovery process)
pybritive checkout "profile" --federation-provider aws

# use aws sts with an AWS CLI profile
pybritive checkout "profile" --federation-provider aws-profile

# use aws sts with an AWS CLI profile and set the Britive expiration (in seconds) of the generated token
pybritive checkout "profile" --federation-provider aws-profile_expirationseconds

# use aws sts without an AWS CLI profile and set the Britive expiration (in seconds) of the generated token
pybritive checkout "profile" --federation-provider aws_expirationseconds
```

#### AWS STS via OIDC (JWT)

```sh
# use awsstsjwt with an AWS CLI profile, audience, signing algorithm, and duration
# format: awsstsjwt-<profile>|<audience>|<signing_algorithm>|<duration_seconds>
pybritive checkout "profile" --federation-provider awsstsjwt-myprofile|sts.amazonaws.com|RS256|3600

# use awsstsjwt with only an AWS CLI profile (other params use defaults)
pybritive checkout "profile" --federation-provider awsstsjwt-myprofile

# use awsstsjwt without an AWS CLI profile (source credentials via the standard credential discovery process)
pybritive checkout "profile" --federation-provider awsstsjwt
```

The `awsstsjwt` provider uses the AWS STS `AssumeRoleWithWebIdentity` API to federate using an OIDC JWT token.
Parameters are pipe-delimited in the format `awsstsjwt-<profile>|<audience>|<signing_algorithm>|<duration_seconds>`.
All parameters after the profile are optional.

#### Bitbucket

> _note: no additional options are available for bitbucket._

```sh
pybritive checkout "profile" --federation-provider bitbucket
```

#### spacelift.io

> _note: no additional options are available for spacelift.io._

```sh
pybritive checkout "profile" --federation-provider spacelift
```

#### Azure system assigned managed identities

```sh
# use system assigned managed identities with...

## the default OIDC audience
pybritive checkout "profile" --federation-provider azuresmi

## a custom OIDC audience
pybritive checkout "profile" --federation-provider azuresmi-audience

## a custom OIDC audience and set the Britive expiration (in seconds) of the generated token
pybritive checkout "profile" --federation-provider azuresmi-audience_expirationseconds

## the default OIDC audience and set the Britive expiration (in seconds) of the generated token
pybritive checkout "profile" --federation-provider azuresmi_expirationseconds
```

#### Azure user assigned managed identities

> _note: a client id is a required field._

```sh
# use user assigned managed identities with...

## the default OIDC audience
pybritive checkout "profile" --federation-provider azuresmi-clientid

## a custom OIDC audience
pybritive checkout "profile" --federation-provider azuresmi-clientid|audience

## a custom OIDC audience and set the Britive expiration (in seconds) of the generated token
pybritive checkout "profile" --federation-provider azuresmi-clientid|audience_expirationseconds

## the default OIDC audience and set the Britive expiration (in seconds) of the generated token
pybritive checkout "profile" --federation-provider azuresmi-clientid_expirationseconds
```

In general the field format for `--federation-provider` is `provider-[something provider specific]_[duration in seconds]`.

## Credential Stores

`credential_backend` controls where `pybritive` saves Britive login credentials. The interactive `configure global` prompt
keeps the saved backend when you press Enter, or selects `encrypted-file` if none is configured.
Changing backends does not migrate or delete existing credentials. To end a session in the old store,
run `pybritive logout` for that tenant before switching.

### File

Credentials will be stored in a plaintext file located at `~/.britive/pybritive.credentials`

### Encrypted File (Default)

The access token is encrypted in `~/.britive/pybritive.credentials.encrypted`. Supply a passphrase with
`PYBRITIVE_ENCRYPTED_CREDENTIAL_PASSPHRASE` or `--passphrase/-p`. Without one, `pybritive` derives the key from
user and host information. That information is not secret.

### OS keyring (opt-in)

Keyring support is included with `pybritive`. To store Britive login credentials in the OS keyring, select it explicitly:

```sh
pybritive configure update global credential_backend keyring
```

This stores the login token and its expiry in macOS Keychain, Windows Credential Manager, or Linux Secret Service,
separately for each CLI home, tenant, and alias. Linux needs a running Secret Service in the user's D-Bus session.
If the native store is inaccessible or rejects the credential, the command reports an error without falling back to a
file. Windows Credential Manager limits individual entries to 2,560 bytes.

AWS `credential_process` and Kubernetes exec credentials use a separate encrypted cache, `~/.britive/pybritive.cache`,
regardless of the selected login backend. `pybritive logout` does not clear that cache or revoke cloud credentials.
Use `pybritive clear cached-aws-credentials PROFILE` for one AWS profile; `pybritive clear cache` clears the entire
cache and the managed kubeconfig.

## Home Directory

By default, files that `pybritive` requires will be persisted to `~/.britive/`.

This can be overwritten by specifying environment variable `PYBRITIVE_HOME_DIR`. This can be either one of the following
choices to where the end user wants to persist the `.britive` directory. Note that `.britive` will still be created so
do not specify that as part of the path.

`pybritive` and both credential helpers check managed paths on startup. On POSIX, directories use `0700`, files use
`0600`, and SSH private keys use `0400`. Use a home directory whose path other users cannot replace. On macOS `pybritive`
also removes extended ACLs on managed paths. On Windows it uses an owner-only ACL. A successful repair is reported
on stderr. If a path has an unexpected owner or type, or its permissions cannot be repaired, the command exits before
using credentials. Custom export destinations are checked when written.

## Browser

By default, `pybritive` will use the OS defined default for any actions that have browser interaction(s).

This can be overwritten by specifying environment variable `PYBRITIVE_BROWSER`. This can either be a one of the choices
listed for commands that have the `--browser` option/flag, or can be set to an open command for browsers not provided by
the Python3 `webbrowser` module.

Example:

```sh
export PYBRITIVE_BROWSER="open -a /Applications/Firefox\ Developer\ Edition.app %s"
```

Note that as of Britive release `2023.11.01` `pybritive` authentication flow will NOT prompt to login if the user is already
authenticated in the browser. However, this is only true if the browser launched by `pybritive` is the same browser
where the user is already authenticated.

## Escaping

If the name of an application, environment, or profile contains a `/` then that character must be properly escaped with
a `\`.

Example:
* Application: AWS
* Environment: Dev/Test
* Profile: Admin

As we construct the checkout command it would generally be `AWS/Dev/Test/Admin` but since the environment has a `/`
in it, we need to escape that to be `AWS/Dev\/Test/Admin` so `pybritive` can properly parse out the 3 required parts of the
string.

This holds true for names of secrets and any other free form text that may be submitted via `pybritive`. Ensure you are
escaping all required characters based on the shell you are using.

## Checkout variables

Application and resource profile checkouts accept values for profile-defined checkout prompts:

```sh
pybritive checkout "Application/Environment/Profile" \
    --checkout-variable-values '{"purpose":"Maintenance"}'

pybritive checkout "resources/Host/Profile/Template" \
    --checkout-variable-values file:///secure/path/checkout-variables.json
```

The value must be a JSON object keyed by checkout variable name. Use a file for sensitive values to keep them
out of shell history. Pybritive does not save these values in configuration, profile aliases or credential-cache keys.

Variables apply only to a **new checkout**, not an existing session. Pybritive rejects a known active checkout of
the same target when values are supplied. Check it in explicitly, then retry. It does not end sessions automatically.
This preflight check cannot prevent a concurrent browser or process from creating a session that the SDK then reuses;
a warning is printed to stderr whenever variables are supplied, including with `--silent`.

`--checkout-variable-values` cannot be combined with `--extend`, `--mode awscredentialprocess` or `--mode kube-exec`,
even for an empty object. Cached credentials are not keyed by variable values. Without this option, existing
session reuse and credential caching behave as before. Values are retained through console fallback and through a
new checkout performed by an explicitly requested `--force-renew`.

## Approval requests

Filter the approver-side list without changing its default behavior:

```sh
pybritive ls approvals --active-status active --created-within-days 7 --filter-text 'status eq PENDING'
```

`--active-status` accepts `all`, `active` or `inactive`. `--created-within-days` takes a positive integer.

Requester details and approver review use separate SDK operations and permissions:

```sh
# Requester-side details and status. Does not wait or poll.
pybritive request get REQUEST_ID --format json --silent

# Approver-side details, including each approver's status.
pybritive request review REQUEST_ID --format json --silent

# Group membership details for requests that use approver groups.
pybritive request approver-group REQUEST_ID APPROVER_GROUP_ID

pybritive request approve REQUEST_ID --comments "Reviewed"
pybritive request reject REQUEST_ID --comments "Needs more context"
```

An approver can revoke an approved request. Session termination is off unless explicitly requested:

```sh
pybritive request revoke REQUEST_ID --comments "Access no longer required"
pybritive request revoke REQUEST_ID --comments "End access now" --kill-session
```

Revoking approval is different from withdrawing a pending request or revoking a temporary bearer token.
Bulk approval revocation remains available through `api my_approvals.revoke_requests`; its response can contain
partial failures even when the HTTP request succeeds, so inspect the `failed` map.

## Device access

Device checkout runs grant scripts on the target device. Check-in runs the corresponding revoke scripts.
These commands do not open an SSH session, return cloud credentials, or use the cloud credential cache.

List device/profile combinations available to your authenticated identity:

```sh
pybritive ls devices --search-text workstation --page 0 --size 20 --format json --silent
```

Device listing returns **one API page**, including when paging arguments are omitted.
JSON and YAML retain the `data` list and paging metadata. Table, CSV and list formats show records under `data`;
a paging notice is printed to stderr when more results exist, unless `--silent` is supplied.
Use `deviceId` and profile `papId` from the listing as the explicit operation targets.

```sh
pybritive devices checkout --device-id DEVICE_ID --profile-id PROFILE_ID --justification "Maintenance"

# If approval is required, submit a request. This returns without waiting for a decision.
pybritive devices request --device-id DEVICE_ID --profile-id PROFILE_ID --justification "Maintenance"

# After approval, run devices checkout again. Keep the transaction details returned by the API.
pybritive devices checkin TRANSACTION_ID

# Withdraw a pending request.
pybritive devices withdraw --device-id DEVICE_ID --profile-id PROFILE_ID
```

Checkout supports `--otp`, `--ticket-id` and `--ticket-type`. Device approval requests require a non-empty
`--justification` and require ticket ID and type together when either is provided.
Checkout does not automatically request approval, poll request status, or wait for a decision.
The API response is printed without interpreting it as cloud credentials.

Successful device grant/revoke execution must be validated on a disposable device before release.

## Managed tags

Tag owners can manage membership through self-service APIs without administrative identity lookups.
Ownership may be direct or inherited through an owner tag. The API rejects non-owners.

```sh
pybritive ls managed-tags --search-text engineering
pybritive managed-tags members TAG_ID
pybritive managed-tags available-members TAG_ID
pybritive managed-tags add-member TAG_ID USER_ID
pybritive managed-tags remove-member TAG_ID USER_ID
```

Tag and member listings return all matches when paging is omitted. Supply **both** `--page` and `--size` for one
page. These listings also accept `--filter-text`, `--search-text` and `--sort`. Sorting is applied when paging.
JSON and YAML retain the API summary; table, CSV and list formats show the records under `data`.

### Attribute-based membership

```sh
pybritive managed-tags attributes
pybritive managed-tags criteria get TAG_ID
pybritive managed-tags matched-members TAG_ID
pybritive managed-tags criteria add TAG_ID --file criteria.json
pybritive managed-tags criteria replace TAG_ID --file criteria.json
```

Criteria files contain a JSON array of objects with `attributeId`, `operator` and `value`:

```json
[
  {"attributeId": "ATTRIBUTE_ID", "operator": "is", "value": "Engineering"}
]
```

Use `--file -` to read JSON from stdin. `add` adds criteria, but `replace` replaces the **complete criteria list**.
Include existing criterion `id` fields when updating them; omitted criteria are removed.
An empty array is rejected so clearing cannot happen accidentally through a replacement file.

To remove every criterion, use the explicit, confirmed operation:

```sh
pybritive managed-tags criteria clear TAG_ID
# For automation, confirm explicitly:
pybritive managed-tags criteria clear TAG_ID --yes
```

### Request-granted membership

```sh
pybritive managed-tags requested-memberships TAG_ID
pybritive managed-tags remove-requested-membership TAG_ID USER_ID
```

These are memberships **already granted** through access requests, not pending approvals.
Removing a requested membership removes the user from the tag if that request was their only path to membership.
Use disposable tags and users to validate membership changes; live requested-membership removal remains a release check.

## Temporary bearer tokens

An authenticated identity with `securityadmin.temptoken.create` can create a temporary token:

```sh
pybritive tokens create --duration-seconds 900 --format json --silent
```

The response contains `accessToken` and `expiresOn`. Omitting the duration uses the tenant default.
The tenant maximum applies, with a platform limit of 86400 seconds. A temporary token cannot create another
temporary token. Generated tokens are not saved as CLI login credentials.

### Token output modes

Without `--mode`, creation uses the existing `--format` option or configured display format.
Use `--mode/-m` for scripting:

| Mode | Output |
| --- | --- |
| `json` | Full response with `accessToken` and `expiresOn`. |
| `text` | Only the token value, followed by a newline. |
| `env` | Shell assignments, using Command Prompt syntax on Windows and POSIX syntax elsewhere. |
| `env-nix` | POSIX shell exports. |
| `env-winps` | PowerShell environment assignments. |
| `env-wincmd` | Command Prompt environment assignments. |

Environment modes set `BRITIVE_API_TOKEN` and the resolved `BRITIVE_TENANT`, not a local tenant alias.
They only print commands. Evaluate the output to change your current shell:

```sh
token="$(pybritive tokens create --duration-seconds 900 --mode text)"

# POSIX shell. Check creation succeeded before evaluating the assignments.
assignments="$(pybritive tokens create --mode env-nix)" && eval "$assignments"
```

An explicit mode bypasses configured display formats and cannot be combined with `--format`.
Authentication messages and banners go to stderr when a mode is supplied. `--silent` suppresses those messages,
but still prints the requested token output. Command Prompt mode rejects values that cannot be safely quoted.
Do not log or share token output.

Evaluating environment assignments replaces the shell's `BRITIVE_API_TOKEN`. Subsequent commands use that temporary
token, which cannot mint another token. Keep or restore your original authentication context if you need to create
another one.

### Revoke a token

Revocation takes the token's value, not a token ID. Prefer a file or stdin to avoid putting secrets in shell history:

```sh
pybritive tokens revoke --token-file /secure/path/temporary-token.txt --tenant example

printf '%s' "$token" | pybritive tokens revoke --token-file - --tenant example
```

Supply exactly one of `TOKEN_VALUE` or `--token-file`. The supplied token authenticates its own revocation, so
no separate login is required. Revocation does not change stored credentials or use `BRITIVE_API_TOKEN` as an implicit
target. If revoking the token currently exported in your shell, restore or unset that variable afterwards.

The token may still work for about a minute after `pybritive tokens revoke` succeeds.
Use `--silent` to suppress the notice on stderr.

Temporary-token listing and metadata retrieval remain unavailable. `tokens list` and `tokens get` report that
they are not yet implemented.

## `api` Command - Use the Britive Python SDK via `pybritive`

As of v0.11.0 a new command called `api` has been introduced. This command exposes the full capability of the Britive
Python SDK to users of the `pybritive` CLI.

Documentation on each SDK method can be found inside the Python SDK itself and on Github
(https://github.com/britive/python-sdk). The Python package `britive` is a dependency of `pybritive`
already so the SDK is available without installing any extra packages.

It is left up to the caller to provide the proper `method` and `parameters` based on the documentation
of the API call being performed. Examples will follow which explain how to do this.

The authenticated identity must have the appropriate permissions to perform the actions being requested.
Administrative methods require administrative permissions. Self-service methods such as `my_devices` and
`my_managed_tags` expose the operations available to the authenticated identity or tag owner.

### SDK 4.8 compatibility notes

Existing `pybritive api` scripts should account for these SDK changes:

* AI identity methods now use `--ai-identity-id` and `--ai-identity-ids`, not service-identity parameter names.
* Identity-token `update` returns no metadata. Use `get` to retrieve it.
* Identity-token expiration requires an integer from 1 through 90.
* `identity_management.users.reset_mfa` accepts user IDs, not usernames.
* Prefer `identity_management.users.enable_mfa` over the deprecated nested `enable_mfa.enable` form.

API parameter completion includes defaults for keyword-only arguments, including approval filters and managed-tag paging.

### `api` examples

Usage examples of: (`pybritive api method --parameter1 value1 --parameter2 value2 [--parameterX valueX]`)

```sh
# list all users in the britive tenant
pybritive api identity_management.users.list

# create a tag
pybritive api identity_management.tags.create --name testtag --description "test tag"

# list all users and output just the email address of each user via jmespath query
pybritive api identity_management.users.list --query '[].email'

# create a profile
pybritive api application_management.profiles.create --application-id <id> --name testprofile

# create a secret
pybritive api secrets_manager.secrets.create --name test --vault-id <id> --value '{"Note": {"secret1": "abc"}}'

# create a file secret
pybritive api secrets_manager.secrets.create --name test-file --vault-id <id> --file fileb://test.json \
    --static-secret-template-id <id> --value None
```

* The `method` is the same pattern as what would be used when referencing an instance of the `Britive` class.
* The `parameters` are dynamic based on the method being invoked. Review the documentation for the method in question to
understand which parameters are expected and which are optional. Parameters with `_` in the name should be translated to
`-` when referencing them via `pybritive`.

## `ssh` Command

The `ssh` command facilitates using the native SSH protocol to connect to private cloud servers.

The goal is to allow all functionality offered by the SSH protocol like local port forwarding to access private
resources and `scp` to copy files to the remote host.

AWS and GCP are supported.

### AWS

The requirements for using SSH with EC2 instances are provided below.

* EC2 instance must have the Systems Manager agent installed and operational.
* EC2 instance must have the EC2 Instance Connect agent installed and operational (if using `--push-public-key`).
* The caller must have appropriate IAM permissions to start a Session Manager session (for all `--key-source`s) and push
a public key via EC2 Instance Connect (if using `--push-public-key`).
* The caller's environment must have the AWS CLI installed along with the Session Manager plugin.
* The caller's python environment must have the `boto3` package installed. As `boto3` is not required for the use of
`pybritive` it is not automatically installed (if using `--push-public-key`).
* The caller must use OpenSSH (and the SSH config file). Other SSH implementations are not currently supported.

There are 3 ways that `pybritive` can help proxy an SSH session to a private EC2 instance.

* Using just Session Manager SSH forwarding to establish the network path over which the SSH protocol will operate. It
is left to the caller then to handle SSH authentication using whichever mechanism has already been established.

```sh
Host bastion.dev
     HostName i-xxxxxxxxxxxxxxxxx.profile[.region]
     
Match host i-*,mi-*
    User ssm-user
    ProxyCommand eval $(pybritive ssh aws ssm-proxy --hostname %h --username %r --port-number %p)
```

* Using Session Manager SSH forwarding along with pushing a randomly generated SSH key pair public key via EC2 Instance
Connect and identifying the private key via static path in the `IdentityFile` parameter.

```sh
Host bastion.dev
     HostName i-xxxxxxxxxxxxxxxxx.profile[.region]
     
Match host i-*,mi-*
    User ssm-user
    IdentityFile ~/.britive/ssh/%h.%r.pem
    ProxyCommand eval $(pybritive ssh aws ssm-proxy \
        --hostname %h \
        --username %r \
        --port-number %p \
        --push-pulbic-key \
        --key-source static)
```

* Using Session Manager SSH forwarding along with pushing a randomly generated SSH key pair public key via EC2 Instance
Connect and adding the private key to the `ssh-agent` via `ssh-add` so it is available without having to specify the
`IdentityFile` parameter.

```sh
Host bastion.dev
     HostName i-xxxxxxxxxxxxxxxxx.profile[.region]
     
Match host i-*,mi-*
    User ssm-user
    ProxyCommand eval $(pybritive ssh aws ssm-proxy \
        --hostname %h \
        --username %r \
        --port-number %p \
        --push-pulbic-key \
        --key-source ssh-agent)
```

The `HostName` parameter must be in the appropriate format. That format is

```sh
[instance-id][.aws-profile-name[.aws-region]]
```

Both `aws-profile-name` and `aws-region` are optional. If `aws-profile-name` is omitted then credentials for Session
Manager and EC2 Instance Connect will be sourced from the standard AWS credential provider chain.
If `aws-region` is omitted then credentials for Session Manager and EC2 Instance Connect will be sourced from the
standard AWS region provider chain.

The command `ssh aws config` can be invoked to generate the above `Match` directives.

### GCP

The requirements for using SSH with GCP compute engine instances are provided below.

* `gcloud` CLI must be installed in the environment and `gcloud auth login` already performed.
* Instance must accept SSH key from either [OS Login](https://cloud.google.com/compute/docs/oslogin/set-up-oslogin)
  * or [SSH Instance Metadata](https://cloud.google.com/compute/docs/connect/add-ssh-keys#metadata)
  (if using `--push-public-key`).
* If using OS Login two-factor authentication cannot be enabled.
* The caller must have appropriate permissions to use identity aware proxy (for all `--key-source`s) and push a public
key via OS Login or SSH Instance Metadata (if using `--push-public-key`).
* The caller's environment must have the `gcloud` cli installed and `gcloud auth login` already performed.
* The caller must use OpenSSH (and the SSH config file). Other SSH implementations are not currently supported.

There are 3 ways that `pybritive` can help proxy an SSH session to a private compute instance.

* Using just Identity Aware Proxy (IAP) SSH forwarding to establish the network path over which the SSH protocol will
operate. It is left to the caller then to handle SSH authentication using whichever mechanism has already been
established.

```sh
Host bastion.dev
     HostName gcp.instance-name.project-id
     
Match host gcp.*
    User username
    ProxyCommand eval $(pybritive ssh gcp identity-aware-proxy --hostname %h --username %r --port-number %p)
```

* Using IAP SSH forwarding along with pushing a randomly generated SSH key pair public key via OS Login or Instance
Metadata and identifying the private key via static path in the `IdentityFile` parameter.

Using OS Login...

```sh
Host bastion.dev
     HostName gcp.instance-name.project-id
     
Match host gcp.*
    User username
    IdentityFile ~/.britive/ssh/%h.%r.pem
    ProxyCommand eval $(pybritive ssh gcp identity-aware-proxy \
        --hostname %h \
        --username %r \
        --port-number %p \
        --push-pulbic-key os-login \
        --key-source static)
```

Using Instance Metadata...

```sh
Host bastion.dev
     HostName gcp.instance-name.project-id
     
Match host gcp.*
    User username
    IdentityFile ~/.britive/ssh/%h.%r.pem
    ProxyCommand eval $(pybritive ssh gcp identity-aware-proxy \
        --hostname %h \
        --username %r \
        --port-number %p \
        --push-pulbic-key instance-metadata \
        --key-source static)
```

* Using IAP SSH forwarding along with pushing a randomly generated SSH key pair public key via OS Login or Instance
Metadata and adding the private key to the `ssh-agent` via `ssh-add` so it is available without having to specify the
`IdentityFile` parameter.

Using OS Login...

```sh
Host bastion.dev
     HostName gcp.instance-name.project-id
     
Match host gcp.*
    User username
    ProxyCommand eval $(pybritive ssh gcp identity-aware-proxy \
        --hostname %h \
        --username %r \
        --port-number %p \
        --push-pulbic-key os-login \
        --key-source ssh-agent)
```

Using Instance Metadata...

```sh
Host bastion.dev
     HostName gcp.instance-name.project-id
     
Match host gcp.*
    User username
    ProxyCommand eval $(pybritive ssh gcp identity-aware-proxy \
        --hostname %h \
        --username %r \
        --port-number %p \
        --push-pulbic-key instance-metadata \
        --key-source ssh-agent)
```

The `HostName` parameter must be in the appropriate format. That format is

```sh
gcp.<instance name>.<project id>
```

The command `ssh gcp config` can be invoked to generate the above `Match` directives.

## `aws` Command

The `aws` command group will hold actions related specifically to AWS.

The first supported sub-command is `console` which will sign an AWS console URL using programmatic access keys
(long-lived IAM User keys or temporary AWS AssumeRole credentials). This will allow you to check out programmatic access
for a Britive AWS profile (or any other system which issues AWS access keys) and use the resulting keys to get into the
AWS console.

## Shell Completion

> _TODO: Provide more automated scripts here to automatically add the required configs to the profiles._
> _For now the below works just fine though._

Behind the scenes the `pybritive` CLI tool uses the python `click` package. `click` offers shell completion for
the following shells.

* `bash`
* `zsh`
* `fish`

A shell completion script has been written for the following shells as well.

* PowerShell

In order to set up shell completion, follow these steps. Once complete either `source` your environment again
or start a new shell in order for the changes to be loaded.

### Bash

Save the completion script somewhere.

```sh
_PYBRITIVE_COMPLETE=bash_source pybritive > ~/.pybritive-complete.bash
```

Source the file in `~/.bashrc`.

```sh
source ~/.pybritive-complete.bash
```

### Zsh

Save the completion script somewhere.

```sh
_PYBRITIVE_COMPLETE=zsh_source pybritive > ~/.pybritive-complete.zsh
```

Source the file in `~/.zshrc`.

```sh
source ~/.pybritive-complete.zsh
```

### Fish

Save the completion script to the `fish` completions directory.

```sh
_PYBRITIVE_COMPLETE=fish_source pybritive > ~/.config/fish/completions/pybritive.fish
```

### PowerShell

Append the below code to your PowerShell profile.

```ps
$pybritive_completion = {
    param($wordToComplete, $commandAst, $cursorPosition)

    # in case of scripts, this object holds the current line after string conversion
    $line = "$commandAst"

    # The behaviour of completion should depend on the trailing spaces in the current line:
    # * "command subcommand " --> TAB --> Completion items parameters/sub-subcommands of "subcommand"
    # * "command subcom" --> TAB --> Completion items to extend "subcom" into matching subcommands.
    # $line never contains the trailing spaces. However, $cursorPosition is the length of the original
    # line (with trailing spaces) in this case. This comparison allows the expected user experience.
    if ($cursorPosition -gt $line.Length) {
        $line = "$line "
    }

    # set environment variables that pybritive completion will use
    New-Item -Path Env: -Name COMP_LINE -Value $line | Out-Null # Current line
    New-Item -Path Env: -Name _PYBRITIVE_COMPLETE -Value "powershell_complete" | Out-Null

    # call pybritive and it will inspect env vars and provide completion results
    Invoke-Expression pybritive -ErrorAction SilentlyContinue | Tee-Object -Var completionResult | Out-Null

    # cleanup environment variables
    Remove-Item Env:\COMP_LINE | Out-Null
    Remove-Item Env:\_PYBRITIVE_COMPLETE | Out-Null

    # get list of completion items
    $items = $completionResult -split '\r?\n'

    $items | ForEach-Object {"$_ "} # trailing space important as completion is "done"
}

# register tab completion
Register-ArgumentCompleter -Native -CommandName pybritive -ScriptBlock $pybritive_completion
```

The location of your PowerShell profile can be found with command

```sh
echo $profile
```

And is generally something like `C:\Users\{user}\Documents\WindowsPowerShell\Microsoft.PowerShell_profile.ps1`.
Create the file (and any needed directories) if needed.

### Shell Completion - Profiles - Local Cache

By default, shell completion only completes commands and options/flags as those values are available without
any authentication to a Britive tenant.

There is an option to enable shell completion for profiles and profile aliases for use with `checkout` and `checkin`.

In order enable this, run the following command.

```sh
pybritive cache profiles
```

This will locally cache profiles for which the authenticated user has permissions. If multiple tenants are being used
then each tenant will need to be cached individually. All profiles across all tenants will be available during shell
completion (this is due to the fact the completion logic doesn't have any context as to which tenant is being used
as the tenant may not be provided yet).

The cache will not be updated over time. In order to update the cache more regularly run the following command.
Note that this config flag is NOT available directly via `pybritive configure global ...`.

```sh
pybritive configure update global auto_refresh_profile_cache true
```

To turn the feature off run

```sh
pybritive configure update global auto_refresh_profile_cache false
pybritive cache clear
```

## `pybritive` with the AWS `credential_process`

`pybritive` natively supports the AWS `credential_process` option present in the AWS credentials file.

```toml
[profile-a]
credential_process=pybritive checkout britive-profile-alias -m awscredentialprocess
region=us-east-1
```

As of v0.4.0 a new "side-car" helper script/CLI program has been created. `pybritive-aws-cred-process` provides a
minimal codebase in an effort to reduce the latency of obtaining credentials via the AWS `credential_process` command.

`pybritive-aws-cred-process` reduces the latency of the call by ~50% while still maintaining basic functionality.

```toml
[profile-a]
credential_process=pybritive-aws-cred-process --profile britive-profile-alias
region=us-east-1
```

## Command Documentation

::: mkdocs-click
    :module: pybritive.cli_interface
    :command: cli
    :prog_name: pybritive
    :style: table
    :list_subcommands: True
    :depth: 2
