# m365-mailer

[![CI](https://github.com/armandomurillodev-debug/m365-mailer/actions/workflows/ci.yml/badge.svg)](https://github.com/armandomurillodev-debug/m365-mailer/actions/workflows/ci.yml)

Send personalized email to a list of people from a CSV file, through **Microsoft Graph**, authenticated as a **Microsoft 365 / Entra ID app registration**. No SMTP, no shared mailbox password, no Outlook automation.

```text
recipients.csv  +  welcome.html  ──►  m365-mailer  ──►  Microsoft Graph /sendMail  ──►  inboxes
 (first, last,      ({{ first_name }}     (MSAL app token,
  email, ...)        placeholders)         throttling, retry, log)
```

## Why

Mail merges from Outlook or SMTP scripts are fragile: they need a signed-in user, basic auth (now disabled in Exchange Online), or a stored mailbox password. m365-mailer uses the modern path Microsoft recommends for unattended mail: an app registration with the **client credentials** flow and the Graph `sendMail` API. That makes it safe to run from a laptop, a scheduled task or a CI job.

## Features

- **App-only auth with MSAL** using a client secret or a certificate.
- **Templates with placeholders** (`{{ first_name }}`, `{{ full_name }}`, or any CSV column) in HTML or plain text, with the subject in a small header block.
- **Forgiving CSV reader**: accepts `First Name`, `firstname`, `Email Address` and similar headers, handles Excel's UTF‑8 BOM, and skips invalid, blank and duplicate rows with a report.
- **Catch mistakes before sending**: `validate` renders every email, and a placeholder with no matching CSV column is an error instead of a blank.
- **Dry run and previews**: render every email to `.html` files you can open in a browser.
- **Test-inbox mode** (`--redirect-to`): personalize for each real recipient but deliver everything to yourself.
- **Throttling and retry**: paces sends (default 30/min, the Exchange Online per-mailbox limit), retries `429`/`5xx` and network errors with `Retry-After` and exponential backoff with jitter.
- **Resumable**: every result is written to a CSV log as it happens; `--resume` skips anyone already sent.
- **Fails fast** on errors that would hit every recipient (bad permissions, missing mailbox) instead of failing 5,000 times.
- Reply-To, attachments (under 3 MB each), and an option not to keep copies in Sent Items.

## Quick start

```bash
git clone https://github.com/armandomurillodev-debug/m365-mailer.git
cd m365-mailer
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e .

# Try it with the examples: no Azure setup needed for a dry run
m365-mailer validate -t examples/welcome.html -r examples/recipients.csv
m365-mailer send --dry-run -t examples/welcome.html -r examples/recipients.csv --preview-dir previews
```

```text
Template:   examples/welcome.html (HTML)
Subject:    Welcome to the {{ program }} program, {{ first_name }}!
Recipients: 4 valid, 2 skipped
  - row 6: invalid email 'not-an-email'
  - row 7: duplicate email 'GRACE.HOPPER@example.com'

Dry run: nothing will be sent.
  [dry run] ada.lovelace@example.com: Welcome to the Data Foundations program, Ada! -> previews/00002_ada.lovelace_example.com.html
  [dry run] grace.hopper@example.com: Welcome to the Cloud Essentials program, Grace! -> previews/00003_grace.hopper_example.com.html
  ...
Done. sent=0 failed=0 skipped(resume)=0 previewed=4
```

Each preview opens in a browser exactly as the email will render. Here is `examples/welcome.html` for the first row of the example CSV:

<p align="center"><img src="docs/welcome-preview.png" alt="Dry-run preview of the example welcome email: a dark card with the program name, an enrollment details box, a blue call-to-action button and a checklist" width="560"></p>

When you're ready to send for real, set up the app registration below, then:

```bash
cp .env.example .env            # fill in tenant, client, secret and sender
m365-mailer auth-check          # confirms the app can get a Graph token
m365-mailer send -t examples/welcome.html -r examples/recipients.csv --redirect-to you@yourdomain.com
m365-mailer send -t examples/welcome.html -r examples/recipients.csv   # asks you to type "send"
```

## Azure / Entra ID setup

You need an account that can register apps and grant admin consent (Application Administrator or Global Administrator), and an Exchange Online mailbox to send from, such as a shared mailbox like `notifications@yourdomain.com`.

### 1. Register the app

1. Open the [Microsoft Entra admin center](https://entra.microsoft.com) and go to **Identity › Applications › App registrations › New registration**.
2. Name it `m365-mailer`, choose **Accounts in this organizational directory only**, and leave the redirect URI empty. Select **Register**.
3. On the **Overview** page, copy the **Application (client) ID** and the **Directory (tenant) ID** into `.env` as `M365_CLIENT_ID` and `M365_TENANT_ID`.

### 2. Add a credential

Pick one:

- **Client secret** (quickest): **Certificates & secrets › Client secrets › New client secret**. Copy the **Value** right away (it's only shown once) into `M365_CLIENT_SECRET`.
- **Certificate** (recommended for production): create one and upload the public part:
  ```bash
  openssl req -x509 -newkey rsa:2048 -nodes -days 365 -subj "/CN=m365-mailer" \
    -keyout m365-mailer.key -out m365-mailer.crt
  cat m365-mailer.key m365-mailer.crt > m365-mailer.pem   # private key for the tool; keep it out of git
  ```
  Upload `m365-mailer.crt` under **Certificates & secrets › Certificates**, then set `M365_CERT_PATH` to the `.pem` and `M365_CERT_THUMBPRINT` to the thumbprint shown in the portal.

### 3. Let the app send mail, from the right mailbox only

An app with Graph `Mail.Send` **application** permission can send as *any* mailbox in the tenant, so scope it down. Microsoft's current way to do this is [RBAC for Applications in Exchange Online](https://learn.microsoft.com/Exchange/permissions-exo/application-rbac), which grants the permission only over mailboxes you choose.

**Option A, scoped (recommended).** Don't add `Mail.Send` in Entra. In Exchange Online PowerShell:

```powershell
Connect-ExchangeOnline

# Ids come from Entra › Enterprise applications › m365-mailer (Application ID and Object ID)
New-ServicePrincipal -AppId <application-client-id> -ObjectId <enterprise-app-object-id> -DisplayName "m365-mailer"

# Put the sending mailbox in a mail-enabled security group (here: m365-mailer-senders), then scope to that group
New-ManagementScope -Name "m365-mailer senders" `
  -RecipientRestrictionFilter "MemberOfGroup -eq '<distinguished-name-of-m365-mailer-senders>'"

New-ManagementRoleAssignment -App <application-client-id> -Role "Application Mail.Send" `
  -CustomResourceScope "m365-mailer senders"

# Check it: should say InScope = True for the sender and False for anyone else
Test-ServicePrincipalAuthorization -Identity <application-client-id> -Resource notifications@yourdomain.com
```

**Option B, tenant-wide (labs and dev tenants only).** **API permissions › Add a permission › Microsoft Graph › Application permissions › Mail.Send**, then **Grant admin consent**.

Permission changes can take 30 minutes to an hour to apply. Then run `m365-mailer auth-check` and a `--redirect-to` test.

## Templates

A template is a text or HTML file with an optional header block. Files ending in `.html`/`.htm` are sent as HTML (values are HTML-escaped automatically). Anything else is sent as plain text.

```html
---
subject: Welcome to the {{ program }} program, {{ first_name }}!
---
<p>Hi {{ first_name }},</p>
<p>Your first session is on <strong>{{ start_date }}</strong>.</p>
```

Available placeholders:

| Placeholder | Value |
|---|---|
| `{{ first_name }}`, `{{ last_name }}`, `{{ email }}` | Required CSV columns |
| `{{ full_name }}` | First and last name |
| `{{ any_other_column }}` | Any extra CSV column, in snake_case (`Start Date` → `{{ start_date }}`) |

The `examples/` folder has three templates:

| File | What it shows |
|---|---|
| `welcome.html` | Dark-theme HTML email built with email-safe tables and inline styles (works in Outlook, Gmail and mobile clients) |
| `welcome.txt` | The same message as plain text, for recipients or tenants that strip HTML |
| `reminder.txt` | A short plain-text reminder |

Graph sends one body per message (HTML or text, not both), so pick the HTML or plain-text version per run.

Templates use [Jinja2](https://jinja.palletsprojects.com/), so conditionals and defaults also work: `{% if company %}at {{ company }}{% endif %}`, `{{ title | default("there") }}`. `--subject` overrides the header.

## Recipients CSV

```csv
First Name,Last Name,Email,Program,Start Date
Ada,Lovelace,ada.lovelace@example.com,Data Foundations,January 12
```

Required columns are email, first name and last name. Common header spellings are recognized (`Email Address`, `E-mail`, `FirstName`, `Given Name`, `Surname`, and so on). Rows with a bad or missing email, a missing first name, or an email already seen (case-insensitive) are skipped and listed.

## Command reference

```text
m365-mailer validate   -t TEMPLATE -r CSV [--subject S] [--limit N]
m365-mailer auth-check [--sender EMAIL] [--env-file PATH]
m365-mailer send       -t TEMPLATE -r CSV [options]
```

| `send` option | What it does |
|---|---|
| `--dry-run` | Render only; send nothing |
| `--preview-dir DIR` | With `--dry-run`, write each email as an HTML file |
| `--redirect-to EMAIL` | Deliver everything to a test inbox (no confirmation prompt) |
| `--sender EMAIL` | Mailbox to send from (overrides `M365_SENDER`) |
| `--reply-to EMAIL` | Reply-To address |
| `--attach FILE` | Attach a file, repeatable, each under 3 MB |
| `--rate N` | Max emails per minute (default 30) |
| `--log PATH` | Results log (default `send-log.csv`) |
| `--resume` | Skip recipients the log marks as sent |
| `--max-failures N` | Stop after N failures (default 10, 0 = never) |
| `--no-save-sent` | Don't keep copies in Sent Items |
| `--limit N` | Only the first N recipients |
| `-y, --yes` | Skip the "type send" confirmation, for scheduled jobs |

Exit codes: `0` all sent, `1` setup or input error, `2` some emails failed or the run stopped early.

## Sending limits

Exchange Online limits apply to the sending mailbox: about **30 messages per minute** and **10,000 recipients per day**. The default `--rate 30` stays under the first. For larger lists, split the CSV across days and use `--resume` with the same log. For marketing-scale volumes, use a dedicated email service instead, since Microsoft 365 is built for business mail and enforces these limits.

## How it works

| Module | Role |
|---|---|
| `config.py` | Reads settings from the environment or `.env`, validates secret vs. certificate |
| `auth.py` | MSAL `ConfidentialClientApplication`, client-credentials token for `https://graph.microsoft.com/.default`, cached in memory |
| `recipients.py` | CSV parsing, header aliases, validation, de-duplication |
| `template.py` | Header block parsing, Jinja2 rendering with `StrictUndefined`, HTML autoescape |
| `graph.py` | `POST /users/{sender}/sendMail`, retry on 429/5xx with `Retry-After` and jittered backoff |
| `sender.py` | Rate limiter, dry run and previews, CSV results log, resume, fail-fast rules |
| `cli.py` | `validate`, `send`, `auth-check` commands |

## Development

```bash
pip install -e ".[dev]"
ruff check . && ruff format --check .
pytest
```

The tests mock Microsoft Graph (with [`responses`](https://github.com/getsentry/responses)) and MSAL, so they need no tenant or network. GitHub Actions runs the lint check, the tests and a dry run of the examples on Python 3.10 and 3.13 for every push and pull request.

## Security notes

- `.env`, `*.pem`, `*.key` and `*.pfx` are git-ignored. Don't commit secrets; in CI, pass them as environment variables.
- Prefer a certificate over a client secret, and scope `Mail.Send` to the sending mailbox (Option A above).
- Rotate client secrets before they expire, and keep the app's permissions to `Mail.Send` only.

## License

[MIT](LICENSE)
