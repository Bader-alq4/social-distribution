"""Bounded, batched previews for URL-related entry comments and likes."""
from django.db.models import CharField, Case, Count, F, Value, When, Window
from django.db.models.functions import RowNumber

from .models import Author, Comment, Like, VisibilityType

COMMENT_PAGE_SIZE = 5
LIKE_PAGE_SIZE = 50


def web_url(fqid):
    return fqid.replace('/api/', '/', 1)


def collections_visible(entry, context):
    if entry.visibility in (VisibilityType.PUBLIC, VisibilityType.UNLISTED):
        return True
    if entry.visibility == VisibilityType.DELETED:
        return False
    from .visibility import can_view_entry
    request = context.get('request')
    user = getattr(request, 'user', None) or context.get('requester')
    if not user or not user.is_authenticated:
        return False
    return can_view_entry(user, entry, user.is_staff or user.is_superuser)


def collection_page(queryset, kind, target_id, web, *, page_number=1, size=None):
    """Build the collection envelope consumed by nested and endpoint serializers."""
    size = size or (COMMENT_PAGE_SIZE if kind == 'comments' else LIKE_PAGE_SIZE)
    count = queryset.count()
    start = (page_number - 1) * size
    return {'type': kind, 'id': target_id.rstrip('/') + '/' + kind, 'web': web,
            'page_number': page_number, 'size': size, 'count': count,
            'src': list(queryset.order_by('-published', '-id')[start:start + size])}


def likes_for(target_id):
    return Like.objects.filter(object__in={target_id, web_url(target_id)})


def prepare_previews(entries, context):
    """Use window queries to load only a bounded preview per URL relationship."""
    entries = [entry for entry in entries if collections_visible(entry, context)]
    cache = context.setdefault('collection_previews', {})
    entry_ids = [entry.id for entry in entries]
    comments = list(Comment.objects.filter(entry__in=entry_ids).annotate(
        preview_count=Window(Count('id'), partition_by=F('entry')),
        preview_row=Window(RowNumber(), partition_by=F('entry'), order_by=[F('published').desc(), F('id').desc()]),
    ).filter(preview_row__lte=COMMENT_PAGE_SIZE)) if entry_ids else []
    for entry_id in entry_ids:
        cache[('comments', entry_id)] = {'count': 0, 'src': []}
    for comment in comments:
        page = cache[('comments', comment.entry)]
        page['count'] = comment.preview_count
        page['src'].append(comment)
    for page in cache.values():
        page['src'].sort(key=lambda obj: (obj.published, obj.id), reverse=True)

    target_ids = entry_ids + [comment.id for comment in comments]
    aliases = {web_url(target): target for target in target_ids}
    targets = set(target_ids) | set(aliases)
    likes = list(Like.objects.filter(object__in=targets).annotate(
        preview_target=Case(*[When(object=alias, then=Value(target)) for alias, target in aliases.items()], default=F('object'), output_field=CharField(max_length=2048)),
    ).annotate(
        preview_count=Window(Count('id'), partition_by=F('preview_target')),
        preview_row=Window(RowNumber(), partition_by=F('preview_target'), order_by=[F('published').desc(), F('id').desc()]),
    ).filter(preview_row__lte=LIKE_PAGE_SIZE)) if targets else []
    for target in target_ids:
        cache[('likes', target)] = {'count': 0, 'src': []}
    for like in likes:
        page = cache[('likes', like.preview_target)]
        page['count'] = like.preview_count
        page['src'].append(like)
    for page in cache.values():
        page['src'].sort(key=lambda obj: (obj.published, obj.id), reverse=True)
    author_ids = {obj.author for obj in entries + comments + likes}
    profiles = context.setdefault('authors', {})
    for author in Author.objects.filter(id__in=author_ids):
        profiles.setdefault(author.id, author)
    for author_id in author_ids:
        profiles.setdefault(author_id, None)
