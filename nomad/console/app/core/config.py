"""Application configuration.

Every setting can be supplied by environment variable with the
NOMAD_CONSOLE_ prefix — e.g. NOMAD_CONSOLE_COMBINED_DB — or in a .env file
beside the backend. Defaults reproduce the previous hard-coded behaviour, so
an existing deployment keeps working without configuration.
"""

from pathlib import Path

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    APP_NAME: str = "NØMAÐ Console"
    DEBUG: bool = False
    # Serve /docs, /redoc and /openapi.json. Off by default: they answer
    # without a login and map every route.
    API_DOCS: bool = False
    # The demo (fix 57): with NOMAD_CONSOLE_DEMO=true and a database made by
    # `nomad demo --console` (it says so in its demo_info table), the sign-in
    # page offers the demo's cast, one click each, with no password. On any
    # other database it does nothing, so it can't open a real Console.
    DEMO: bool = False

    CORS_ORIGINS: list[str] = ["http://localhost:5173"]

    # JWT
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRE_MINUTES: int = 1440  # 24 hours (no longer how long a session lasts: fix 77)
    # Sessions (fix 77): signed out after IDLE_MINUTES without use (the page
    # asks for a new token only while the person is using it, and warns
    # first), and after SESSION_HOURS whatever happens.
    IDLE_MINUTES: int = 30
    SESSION_HOURS: int = 12
    # Saving a script on a cluster (fix 78) asks the person to say it is them
    # again: their password. Campus sign-in counts instead only where the web
    # server in front makes the identity provider ask for the password again
    # on /api/auth/sso/start (OIDC prompt=login, SAML ForceAuthn): an
    # administrator's say, off unless set. Without either, the person isn't
    # offered saving.
    CONFIRM_BY_SIGNIN: bool = False

    # --- Data ---------------------------------------------------------------
    # The combined cross-site database produced by `nomad sync` on the hub.
    # Person-centric pages (Recommendations, Trajectory, Reports, Explain) read
    # this, because a recommendation spans sources. Point it wherever the hub
    # writes — including an NFS path when the Console runs on a different host
    # than the hub.
    COMBINED_DB: Path = Path.home() / ".nomad" / "combined.db"

    # Default active (per-site) database for operational pages before any
    # cluster is picked from the header dropdown.
    ACTIVE_DB: Path = Path.home() / "nomad_demo.db"

    # Where per-cluster SSH/sync definitions live.
    CLUSTERS_FILE: Path = Path.home() / ".nomad" / "clusters.json"
    SYNC_DIR: Path = Path.home() / ".nomad" / "clusters"

    # --- Authentication -----------------------------------------------------
    # Identity and authentication are separate concerns and institutions
    # combine them differently, so they are configured independently.
    # AUTH_VERIFY: how a password is checked —
    #   local      (hashes in users.json; the default, and the demo's mode)
    #   kerberos   (obtain a TGT; used where LDAP holds identity but a KDC
    #               verifies passwords, which is the common campus pattern)
    #   ldap_bind  (bind to the directory as the user)
    #   none       (authentication happens upstream, e.g. an SSO proxy)
    AUTH_VERIFY: str = "local"
    # AUTH_DIRECTORY: where users and groups are looked up — none | ldap
    AUTH_DIRECTORY: str = "none"

    AUTH_KRB5_REALM: str = ""

    AUTH_LDAP_URI: str = ""
    AUTH_LDAP_USER_BASE: str = ""
    AUTH_LDAP_USER_ATTR: str = "uid"
    AUTH_LDAP_GROUP_BASE: str = ""
    AUTH_LDAP_BIND_DN: str = ""
    # The NAME of an environment variable holding the bind password — never
    # the password itself, since config files get committed and backed up.
    AUTH_LDAP_BIND_PASSWORD_ENV: str = "NOMAD_CONSOLE_LDAP_BIND_PASSWORD"

    # Members of this directory group are granted the admin role on first
    # login. Empty means roles are assigned manually in users.json.
    AUTH_ADMIN_GROUP: str = ""
    # Role given to a directory user with no users.json record yet.
    AUTH_DEFAULT_ROLE: str = "viewer"

    # Campus sign-in (SSO) through a web server in front of the Console, which
    # signs people in with the university's identity provider and passes the
    # name on (app/services/sso.py says how, and what the web server must do).
    # Off unless SSO is true AND the shared secret file holds at least 32
    # characters and is readable by this account only.
    SSO: bool = False
    SSO_SECRET_FILE: Path = Path.home() / ".nomad" / "proxy.secret"
    # "example.edu": names arrive as netid@example.edu and any other domain
    # is refused. Empty: names arrive bare, and a name with "@" is refused.
    SSO_DOMAIN: str = ""
    # The sign-in button's text. Empty: "Sign in with <institution>", the
    # institution from [console.branding] or [support] in nomad.toml, else
    # "Sign in with your university account".
    SSO_LABEL: str = ""
    # Where Sign out sends the browser after ending the Console's session: a
    # path on this site, such as the web server's own logout
    # ("/oidc/redirect?logout=https%3A%2F%2Fnomad.example.edu%2F"). Empty: back
    # to the sign-in page (the identity provider's session stays open).
    SSO_LOGOUT_URL: str = ""
    # Password sign-in:
    #   on     local accounts and the directory (AUTH_VERIFY), as before SSO
    #   local  local accounts only (the break-glass); with SSO, only from
    #          outside the web server, e.g. an ssh tunnel. The Console then
    #          never sees a campus password.
    #   off    none
    # Empty: on without SSO, local with it.
    PASSWORD_LOGIN: str = ""

    # --- Groups ---------------------------------------------------------------
    # Which groups represent research units. Every site names these
    # differently, so both are configurable. GROUPS_EXCLUDE drops system and
    # role groups that everyone belongs to and that say nothing about who does
    # what; GROUPS_PATTERN, when set, keeps only groups matching it (e.g.
    # "^.+\\$$" where a trailing $ marks a faculty group).
    GROUPS_EXCLUDE: list[str] = [
        "people", "managed", "users", "wheel", "student", "faculty",
        "staff", "localuser", "domain users",
    ]
    GROUPS_PATTERN: str = ""

    # --- Serving ------------------------------------------------------------
    # Default bind address is loopback: the Console shows institutional data
    # and its own login is not the primary access control. Widen deliberately.
    HOST: str = "127.0.0.1"
    PORT: int = 8000

    class Config:
        env_file = ".env"
        env_prefix = "NOMAD_CONSOLE_"


settings = Settings()
