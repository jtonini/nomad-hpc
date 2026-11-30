"""Probe the configured auth provider. Usage: python test_auth.py <username>

Reports each step separately so a misconfiguration is visible, rather than
surfacing later as an unexplained login failure.
"""
import getpass
import sys

sys.path.insert(0, ".")
from nomad.console.app.core.config import settings
from nomad.console.app.services import auth_providers

username = sys.argv[1] if len(sys.argv) > 1 else input("username: ")
print(f"  verify provider:  {settings.AUTH_VERIFY}")
print(f"  directory:        {settings.AUTH_DIRECTORY}")
print(f"  kerberos realm:   {settings.AUTH_KRB5_REALM or '(unset)'}")
print(f"  ldap uri:         {settings.AUTH_LDAP_URI or '(unset)'}")
print()

password = getpass.getpass(f"password for {username}: ")
try:
    ok = auth_providers.verify_password(username, password)
    print(f"  verify:  {'SUCCESS' if ok else 'rejected (bad credentials)'}")
except auth_providers.AuthUnavailable as exc:
    print(f"  verify:  UNAVAILABLE — {exc}")

groups = auth_providers.lookup_groups(username)
print(f"  groups:  {groups or '(none found / directory not configured)'}")
