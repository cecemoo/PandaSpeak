"""Email-address screening used at registration.

Cece (2026-12-26): bogus registrations keep arriving from throwaway
inboxes (e.g. fufnaomtbkl@1hostoff.biz). Two checks run inside
CreateUserForm.clean_email, before any account or pending registration
exists:

- the domain (or any parent of it) is on the disposable-domain
  blocklist in disposable_domains.txt, or
- the domain cannot receive mail at all: no MX record and no A/AAAA
  record. A DNS failure (timeout, resolver error) never blocks a
  signup — only a definitive "this domain has no mail route" does.
"""
import logging
import os

from django.core.cache import cache

logger = logging.getLogger(__name__)

_LIST_PATH = os.path.join(os.path.dirname(__file__), 'disposable_domains.txt')
_disposable_domains = None


def _load_disposable_domains():
    global _disposable_domains
    if _disposable_domains is None:
        domains = set()
        try:
            with open(_LIST_PATH, encoding='utf-8') as handle:
                for line in handle:
                    line = line.strip().lower()
                    if line and not line.startswith('#'):
                        domains.add(line)
        except OSError:
            logger.exception('Could not read disposable domain blocklist')
        _disposable_domains = domains
    return _disposable_domains


def is_disposable_domain(domain):
    """True when the domain or any of its parents is blocklisted."""
    domain = (domain or '').strip().lower().rstrip('.')
    blocked = _load_disposable_domains()
    parts = domain.split('.')
    for start in range(len(parts) - 1):
        if '.'.join(parts[start:]) in blocked:
            return True
    return False


def domain_can_receive_mail(domain):
    """True unless the domain provably has no MX and no A/AAAA record.

    Results are cached for an hour so a busy registration page does not
    hammer DNS. Any resolver error returns True (allow): a DNS hiccup
    must never lock out a real student.
    """
    domain = (domain or '').strip().lower().rstrip('.')
    if not domain:
        return False
    cache_key = f'mail_route:{domain}'
    cached = cache.get(cache_key)
    if cached is not None:
        return cached
    try:
        import dns.resolver

        resolver = dns.resolver.Resolver()
        resolver.lifetime = 4.0
        try:
            answers = resolver.resolve(domain, 'MX')
            result = len(answers) > 0
        except (dns.resolver.NoAnswer, dns.resolver.NXDOMAIN):
            result = False
            for rdtype in ('A', 'AAAA'):
                try:
                    if len(resolver.resolve(domain, rdtype)) > 0:
                        result = True
                        break
                except Exception:
                    continue
    except Exception:
        logger.warning('Mail-route check unavailable for %s; allowing', domain, exc_info=True)
        return True
    cache.set(cache_key, result, 3600)
    return result
