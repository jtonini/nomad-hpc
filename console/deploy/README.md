# Serving the Console at its own web address

This is how the Console goes from "open an ssh tunnel, then
http://localhost:8000" to `https://nomad.example.edu`, where people sign in
with their university account. It takes a web server in front of the
Console (Apache here; the same idea works with nginx) and two stages, each
useful on its own.

```
browser ──HTTPS──▶ Apache on the Console's host ──▶ Console on 127.0.0.1:8000
                   · TLS certificate                · its own session (24 h)
                   · campus sign-in (stage 2)       · roles in ~/.nomad/users.json
                   · adds the shared secret         · labs from nomad.toml
```

The Console keeps listening on 127.0.0.1 only. Apache runs on the same host,
so nothing between them crosses the network.

## Stage 1: HTTPS

1. A DNS name for the host, a certificate for it, and port 443 open (80 too,
   if plain-http visits should be redirected). Opening it to the campus
   network and VPN only, at first, is a reasonable start.
2. Apache with mod_ssl, mod_proxy, mod_proxy_http and mod_headers.
3. `apache/nomad-console.conf`, with the name and certificate paths filled
   in. `apachectl configtest`, then reload Apache.

Nothing changes in the Console. People sign in on its own page as they do
today (a university password where the Console checks one against Kerberos
or LDAP), now over HTTPS instead of through a tunnel.

## Stage 2: campus sign-in

The web server signs people in with the university's identity provider and
passes the Console one request, `GET /api/auth/sso/start`, with the name it
signed in. The Console never sees a campus password.

1. **Register the Console with the identity provider.**
   - OpenID Connect (Entra ID, Okta, Google, ...): redirect URI
     `https://nomad.example.edu/oidc/redirect`, scopes `openid email profile`.
     The registration gives a client ID and a client secret. Template:
     `apache/sso-oidc.conf` (mod_auth_openidc).
   - SAML (Shibboleth, InCommon): the service provider's metadata is at
     `https://nomad.example.edu/Shibboleth.sso/Metadata` once shibd runs.
     Template: `apache/sso-shib.conf` (mod_shib).

   Either way, the name should arrive as `netid@example.edu`.

2. **Make the shared secret**, once:

       python3 -c 'import secrets; print(secrets.token_urlsafe(32))'

   It goes in two files, each readable by its owner only:
   - Apache's: `/etc/httpd/nomad/secrets.conf`, from
     `apache/secrets.conf.example` (root, mode 600);
   - the Console's: `~/.nomad/proxy.secret` of the account that runs the
     Console (mode 600; the Console turns campus sign-in off, and says why in
     its log, if anyone else can read it).

3. **Tell the Console**, where its other `NOMAD_CONSOLE_` settings are set
   (its start script, or a `.env` beside the backend), then restart it:

       NOMAD_CONSOLE_SSO=true
       NOMAD_CONSOLE_SSO_DOMAIN=example.edu

   Optional: `NOMAD_CONSOLE_SSO_LABEL` (the button's text),
   `NOMAD_CONSOLE_SSO_LOGOUT_URL` (below), `NOMAD_CONSOLE_PASSWORD_LOGIN`
   (below), `NOMAD_CONSOLE_SSO_SECRET_FILE`. The name always comes in
   `X-Remote-User`, as the templates send it; that is not a setting.

4. **Turn it on in Apache:** the filled-in SSO template as
   `/etc/httpd/nomad/sso.conf`, the `Include` line in `nomad-console.conf`
   uncommented, `apachectl configtest`, reload.

5. **Check:**

       curl -s https://nomad.example.edu/api/auth/status
       # {"auth_enabled":true,"sso":true,...,"password":"off"}
       curl -s http://127.0.0.1:8000/api/auth/status      # on the host itself
       # {"auth_enabled":true,"sso":false,...,"password":"local"}

   Then sign in from a browser, and run `scripts/check_scoping.py` on the
   host as after any Console change (it signs in over 127.0.0.1 with a local
   admin account).

## Your institution on the sign-in page

The sign-in page names the institution, with its logo, from nomad.toml on
the Console's host (read on every visit, so an edit needs no restart):

```toml
[console.branding]
institution = "Example University"     # default: institution under [support]
unit = "Research Computing"            # optional second line: who runs it
logo = "/home/nomad/.config/nomad/branding/logo.png"
# logo_dark = "/home/nomad/.config/nomad/branding/logo-dark.png"
```

The logo is a PNG, JPEG, WebP or SVG file of up to 1 MB, readable by the
Console's account; a full path. In the dark theme it sits on a white plate,
which suits a logo drawn for white paper, unless `logo_dark` gives a version
for dark backgrounds. The campus sign-in button then reads "Sign in with
Example University" (`NOMAD_CONSOLE_SSO_LABEL` replaces it). Your
institution's guidelines say which version of its logo web pages may use.

## Submitting jobs from the Console

Submit a job (and each ended job's "Run it again") is open to staff only by
default, while it is polished. To open it to everyone signed in, in
nomad.toml on the Console's host (read each time it is asked, so an edit needs
no restart):

```toml
[console]
submit = "everyone"      # default "staff": admins and operators only
```

Everyone else then submits with sbatch on the cluster, as before; their jobs'
pages here still show how each did and what to ask for next time.

## Other people's jobs on a node

A node's panel on Nodes shows everyone the jobs running there as Slurm's
squeue shows anyone signed in to the cluster: the job, its person and name,
partition, cores, memory and times (never what they use, and not as links:
a job's page and a person's are theirs). Other people's ended jobs stay
unnamed. On a cluster whose Slurm hides other people's jobs from squeue
(`PrivateData` includes `jobs`: `scontrol show config | grep PrivateData`),
list it so its running jobs stay unnamed too:

```toml
[console]
private_queues = ["hpc0"]     # default: none
```

## Policies

Help > Policies lists research computing's policy documents for everyone who
signs in, to read in the page or save (fix 129, with nomad 1.48.3). Each is a
file on this machine the Console serves (a PDF, HTML, Markdown or text file of
at most 25 MB; only the files listed), or a link. Put the files where the
Console's account can read them, and list them with nomad on this machine:

```bash
sudo install -d -m 755 /etc/nomad/policies
sudo install -m 644 usage-policy.pdf /etc/nomad/policies/
sudo /opt/nomad/venv/bin/nomad -c /etc/nomad/nomad.toml console policy "Research computing usage policy" \
    --file /etc/nomad/policies/usage-policy.pdf --about "Who may use the clusters, and what each lab gets" \
    --updated 2026-09-01 --apply
sudo /opt/nomad/venv/bin/nomad -c /etc/nomad/nomad.toml console policies
```

That writes `[[console.policies]]` in nomad.toml (a backup first; the same
entry again changes nothing). The Console reads the list each time: no
restart. Until one is listed, only staff see Policies in the menu, with how to
add one; a document whose file isn't there or can't be read is shown to staff
with why, and to no one else. HTML is shown in a frame that runs nothing.

## Who gets in, and as what

- Anyone the identity provider signs in, with a name in the right domain.
  The first sign-in creates a viewer (`NOMAD_CONSOLE_AUTH_DEFAULT_ROLE`): they
  see their own work, and a PI also sees their lab (from `[console.labs]` in
  nomad.toml). An admin raises roles; the change applies at once.
- An account that already exists keeps its role (one first made by a
  Kerberos sign-in, say).
- Campus sign-in never takes over one of the Console's own accounts (those
  with a password in users.json, such as the first `admin`), whatever the
  identity provider calls someone.

## Passwords

`NOMAD_CONSOLE_PASSWORD_LOGIN` decides which passwords the Console's own
sign-in form takes:

| value   | takes                                                                   |
|---------|-------------------------------------------------------------------------|
| `on`    | the Console's own accounts and university passwords (Kerberos, LDAP)    |
| `local` | the Console's own accounts only; with campus sign-in, only from outside the web server |
| `off`   | none                                                                    |

Unset, it is `on` without campus sign-in and `local` with it. With `local`,
the public address takes no password at all (the SSO templates also refuse
`/api/auth/login` in Apache), and the Console's own admin account stays the
way in when the identity provider or Apache is down, over an ssh tunnel to
the host:

    ssh -N -L 8000:localhost:8000 you@console-host     # then http://localhost:8000

The Console decides "public address" by the shared secret and by the
forwarding headers Apache adds (`X-Forwarded-For` and the like). So a
secret that is missing, unreadable or different from Apache's turns campus
sign-in off without opening the public address to passwords: through
Apache, nobody can sign in until it is fixed, and the tunnel still works.

`on` with campus sign-in also needs the `/api/auth/login` block taken out
of the SSO template; otherwise Apache refuses the form the Console offers.

Five wrong passwords for one name within 15 minutes stop that name for 15
minutes, and anyone who can open a tunnel to the port can do that to the
admin account on purpose. Once people sign in at the web address, let only
the staff who need the break-glass forward the port (sshd's `PermitOpen`,
in a `Match Group` block for them).

## Signing out

Sign out ends the Console's session. The identity provider's session stays
open in that browser, so the next "Sign in with your university account"
goes straight through. To end Apache's session too, set
`NOMAD_CONSOLE_SSO_LOGOUT_URL` to its logout path, e.g.
`/oidc/redirect?logout=https%3A%2F%2Fnomad.example.edu%2F`
(mod_auth_openidc) or `/Shibboleth.sso/Logout` (Shibboleth). Only a path on
the same site is accepted.

## Why the shared secret

The Console honours the name header only when the request also carries the
secret Apache adds. Without it, anything that can reach 127.0.0.1:8000 on
the host -- a local account, or an ssh tunnel such as the break-glass one --
could send `X-Remote-User: someone` and become them. The peer address cannot
tell those apart from Apache: all of them arrive from 127.0.0.1. The same
secret is how the Console knows a request came through the public address,
and so whether to take a password from it.

Apache removes any `X-Remote-User` or `X-Nomad-Proxy-Auth` a browser sends,
sets the name only on `/api/auth/sso/start`, and passes nothing else from the
identity provider (no claims, no tokens).

## How a sign-in goes

1. The sign-in page stores a random value and sends the browser to
   `/api/auth/sso/start?state=<that value>`.
2. Apache signs the person in with the identity provider (or finds them
   already signed in), then passes the request on with the name and the
   secret.
3. The Console checks the secret, the domain and the name, and answers with
   a redirect to `/sso-complete#code=...&state=...`: a one-time code, good
   for 60 seconds, in the URL fragment, which never reaches a server log.
4. The page checks the value it stored came back, and exchanges the code
   for a session (`POST /api/auth/sso/exchange`). The code is spent on its
   first use. A code from someone else's sign-in, slipped into another
   browser, fails the check in step 4.

Every sign-in, and every refusal, is in the Console's Audit Log
(`login` with method "campus sign-in", or `sso_refused` with the reason).

## When something is wrong

- The Console's log says `campus sign-in is off: ...` with the reason: the
  secret file missing, too short, not a plain file, or readable by others.
  The page through Apache then says sign-in is not available.
- The sign-in page shows the reason in words: another domain, a name the
  Console cannot use, a local account's name, a sign-in that did not start
  from that browser, or one that expired.
- A 403 from Apache at `/api/auth/login` through the public address is the
  SSO template refusing passwords there, as intended.
- Apache and the Console on different hosts is not covered here: the name
  and the secret would then cross the network, and that link needs TLS of
  its own.
