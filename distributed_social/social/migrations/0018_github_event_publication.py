from django.db import migrations, models


def refresh_github_snapshots(apps, schema_editor):
    state = apps.get_model('social', 'GitHubSyncState')
    state.objects.using(schema_editor.connection.alias).update(etag='', next_poll_at=None)


class Migration(migrations.Migration):
    dependencies = [('social', '0017_pending_follow_removal')]

    operations = [
        migrations.AddField(
            model_name='githubimportedevent',
            name='was_published',
            field=models.BooleanField(default=None, null=True),
        ),
        migrations.RunPython(refresh_github_snapshots, migrations.RunPython.noop),
    ]
