from .models import HOST_PREFIX, API_PREFIX, AUTHORS_PREFIX, ENTRY_PREFIX

# Rebuilding an author's FQID from the trailing UUID segment used in URL's
def rebuild_author_fqid(author_serial):
    return HOST_PREFIX + API_PREFIX + AUTHORS_PREFIX + author_serial

# Rebuilding an entry's FQID from its author's serial and its own serial
def rebuild_fqid(author_serial, entry_serial):
    author_fqid = rebuild_author_fqid(author_serial)
    return author_fqid.rstrip('/') + '/' + ENTRY_PREFIX + entry_serial

def serial_from_fqid(fqid):
    return fqid.split('/')[-1]