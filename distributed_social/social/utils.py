import re
from urllib.parse import unquote

from .models import HOST_PREFIX, API_PREFIX, AUTHORS_PREFIX, ENTRY_PREFIX

# matches "http:/x" or "https:/x" where a proxy collapsed the "//" after the scheme
_COLLAPSED_SCHEME = re.compile(r'^(https?):/(?!/)')

# Rebuilding an author's FQID from the trailing UUID segment used in URL's
def rebuild_author_fqid(author_serial):
    return HOST_PREFIX + API_PREFIX + AUTHORS_PREFIX + author_serial

# Rebuilding an entry's FQID from its author's serial and its own serial
def rebuild_fqid(author_serial, entry_serial):
    author_fqid = rebuild_author_fqid(author_serial)
    return author_fqid.rstrip('/') + '/' + ENTRY_PREFIX + entry_serial

def serial_from_fqid(fqid):
    return fqid.split('/')[-1]

# Turn the ENTRY_FQID path segment of /api/entries/{ENTRY_FQID} back into a full URL ID.
# Django already percent-decodes the path once; decoding again handles clients that
# double-encode, the trailing slash is dropped, and a collapsed "http:/" is repaired.
def normalize_fqid(raw):
    fqid = unquote(raw).strip().rstrip('/')
    return _COLLAPSED_SCHEME.sub(r'\1://', fqid)