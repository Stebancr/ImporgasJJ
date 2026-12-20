from django.db import migrations, models

class Migration(migrations.Migration):
    dependencies = [('AppVisits', '0011_temporary_visit_evidence')]
    operations = [
        migrations.AddField('visitatecnica', 'whatsapp_authorized_phone', models.CharField(max_length=12, blank=True, default='')),
        migrations.AddField('visitatecnica', 'whatsapp_authorized_at', models.DateTimeField(null=True, blank=True)),
        migrations.AddField('visitatecnica', 'whatsapp_revoked_at', models.DateTimeField(null=True, blank=True)),
        migrations.AddField('visitatecnica', 'whatsapp_consent_source', models.CharField(max_length=200, blank=True, default='')),
        migrations.AddField('visitatecnica', 'whatsapp_operation_id', models.UUIDField(null=True, blank=True, unique=True, editable=False)),
        migrations.AddField('visitatecnica', 'whatsapp_attempts', models.PositiveIntegerField(default=0, editable=False)),
        migrations.AddField('visitatecnica', 'whatsapp_last_attempt', models.DateTimeField(null=True, blank=True, editable=False)),
        migrations.AddField('visitatecnica', 'whatsapp_sent_at', models.DateTimeField(null=True, blank=True, editable=False)),
    ]
