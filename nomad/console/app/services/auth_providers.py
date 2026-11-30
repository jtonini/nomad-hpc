"""Pluggable authentication and directory providers.

Identity and authentication are separate concerns, and institutions combine
them differently. At one site an LDAP bind both identifies and authenticates;
at another (the one this was built against) LDAP holds identity while Kerberos
verifies passwords; a third may sit behind an SSO proxy and want the Console to
handle no passwords at all. So the two steps are configured independently:

    [console.auth] verify    = local | kerberos | ldap_bind | none
    [console.auth] directory = none  | ldap

Whatever the configuration, roles are nomad.toml's [console.roles] for the people
it names and users.json's for the rest (app.services.roles), and a local account
with a stored password hash can always log in. That break-glass matters: if the only
path to the Console is a directory that has become unreachable, nobody can log
in — including to find out why.
"""

import logging
import os
import subprocess
import tempfile

from nomad.console.app.core.config import settings

log = logging.getLogger("nomad.console.auth")


class AuthUnavailable(Exception):
    """The configured provider could not be reached.

    Distinct from bad credentials: callers must NOT treat this as a failed
    login and fall through to another provider, because silently downgrading
    authentication is how accidental access happens.
    """


def _verify_kerberos(username: str, password: str) -> bool:
    """Verify by obtaining a TGT. Success getting one IS the authentication.

    Uses a throwaway credential cache so concurrent logins cannot collide and
    nothing is left on disk afterwards.
    """
    realm = settings.AUTH_KRB5_REALM
    if not realm:
        raise AuthUnavailable("no Kerberos realm configured")

    # '@' or '/' would name another realm or an instance principal, and a
    # leading '-' would be read by kinit as an option. Login already refuses
    # such names; this keeps the provider safe on its own.
    if not username or username.startswith("-") or "@" in username or "/" in username:
        return False
    principal = f"{username}@{realm}"
    with tempfile.TemporaryDirectory() as tmp:
        ccache = os.path.join(tmp, "ccache")
        env = dict(os.environ, KRB5CCNAME=f"FILE:{ccache}")
        try:
            result = subprocess.run(
                ["kinit", principal],
                input=password.encode(),
                capture_output=True,
                timeout=15,
                env=env,
            )
        except FileNotFoundError as exc:
            raise AuthUnavailable("kinit is not installed") from exc
        except subprocess.TimeoutExpired as exc:
            raise AuthUnavailable("the KDC did not respond") from exc

        if result.returncode == 0:
            subprocess.run(["kdestroy"], env=env, capture_output=True)
            return True

        # Never log the password, and never log stderr verbatim in case it
        # echoes the principal in a form that identifies more than intended.
        err = (result.stderr or b"").decode(errors="replace").strip()
        # A name the KDC does not know is a rejected login, not an outage:
        # reporting it as "service unavailable" sends people looking for a
        # fault when they have mistyped their NetID.
        if ("Password incorrect" in err or "Preauthentication failed" in err
                or "not found in Kerberos database" in err):
            return False
        raise AuthUnavailable(err[:200] or "kinit failed")


def _verify_ldap_bind(username: str, password: str) -> bool:
    """Verify by binding to the directory as the user."""
    try:
        import ldap3
    except ImportError as exc:
        raise AuthUnavailable("ldap3 is not installed") from exc

    uri = settings.AUTH_LDAP_URI
    base = settings.AUTH_LDAP_USER_BASE
    attr = settings.AUTH_LDAP_USER_ATTR
    if not (uri and base):
        raise AuthUnavailable("LDAP is not configured")

    if not password:
        # Many directories treat a bind with an empty password as an
        # anonymous bind and report success. That is not authentication.
        return False
    from ldap3.utils.dn import escape_rdn
    user_dn = f"{attr}={escape_rdn(username)},{base}"
    try:
        server = ldap3.Server(uri, get_info=None, connect_timeout=10)
        conn = ldap3.Connection(server, user=user_dn, password=password)
        if conn.bind():
            conn.unbind()
            return True
        return False
    except ldap3.core.exceptions.LDAPException as exc:
        raise AuthUnavailable(str(exc)[:200]) from exc


def verify_password(username: str, password: str) -> bool:
    """Verify a password with the configured provider.

    Raises AuthUnavailable when the provider itself is unreachable, which the
    caller must surface as such rather than as a rejected login.
    """
    mode = (settings.AUTH_VERIFY or "local").lower()
    if mode == "local":
        return False  # the caller checks the local hash itself
    if mode == "kerberos":
        return _verify_kerberos(username, password)
    if mode == "ldap_bind":
        return _verify_ldap_bind(username, password)
    if mode == "none":
        # Authentication happens upstream (an SSO proxy). Refuse to accept a
        # password here so a misconfiguration cannot become an open door.
        raise AuthUnavailable(
            "password login is disabled; authentication is handled upstream")
    raise AuthUnavailable(f"unknown auth provider: {mode}")


def _groups_from_system(username: str) -> list:
    """Group membership as the host itself resolves it.

    Where a machine is already joined to the directory (sssd, nslcd), the OS
    knows more than an LDAP query from outside it does — and knows it without
    any bind credentials, because that lookup is how people log in. On a host
    that is not joined this returns nothing, which is the correct answer.
    """
    import grp
    import pwd
    try:
        entry = pwd.getpwnam(username)
    except KeyError:
        return []
    groups = {grp.getgrgid(entry.pw_gid).gr_name}
    groups.update(g.gr_name for g in grp.getgrall() if username in g.gr_mem)
    return sorted(groups)


def lookup_groups(username: str) -> list:
    """The user's groups from the directory, or [] when none is configured."""
    directory = (settings.AUTH_DIRECTORY or "none").lower()
    if directory == "system":
        return _groups_from_system(username)
    if directory != "ldap":
        return []
    try:
        import ldap3
    except ImportError:
        log.warning("AUTH_DIRECTORY=ldap but ldap3 is not installed")
        return []

    uri = settings.AUTH_LDAP_URI
    group_base = settings.AUTH_LDAP_GROUP_BASE
    if not (uri and group_base):
        return []

    bind_dn = settings.AUTH_LDAP_BIND_DN or None
    bind_pw = os.environ.get(settings.AUTH_LDAP_BIND_PASSWORD_ENV, "") or None

    try:
        server = ldap3.Server(uri, get_info=None, connect_timeout=10)
        conn = ldap3.Connection(server, user=bind_dn, password=bind_pw,
                                auto_bind=True)
        from ldap3.utils.conv import escape_filter_chars
        conn.search(group_base, f"(memberUid={escape_filter_chars(username)})",
                    attributes=["cn"])
        groups = [str(e["cn"]) for e in conn.entries]
        conn.unbind()
        return groups
    except Exception as exc:  # directory problems must not break login
        log.warning("LDAP group lookup failed for %s: %s", username, exc)
        return []
