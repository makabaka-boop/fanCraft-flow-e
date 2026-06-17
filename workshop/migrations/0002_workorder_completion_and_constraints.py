from django.db import migrations, models
from django.db.models import Q


class Migration(migrations.Migration):

    dependencies = [
        ('workshop', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='workorder',
            name='completed_at',
            field=models.DateTimeField(blank=True, null=True, verbose_name='完成时间'),
        ),
        migrations.AddField(
            model_name='workorder',
            name='hinge_loose',
            field=models.BooleanField(default=False, verbose_name='合页松动'),
        ),
        migrations.AddField(
            model_name='workorder',
            name='reinspection_updated_at',
            field=models.DateTimeField(blank=True, null=True, verbose_name='复检结论更新时间'),
        ),
        migrations.AddField(
            model_name='workorder',
            name='rework_started_at',
            field=models.DateTimeField(blank=True, null=True, verbose_name='返修开始时间'),
        ),
        migrations.AddConstraint(
            model_name='workorder',
            constraint=models.UniqueConstraint(
                condition=Q(status__in=['pending', 'baking', 'reinspect', 'rework']),
                fields=('fan',),
                name='unique_active_work_order_per_fan',
            ),
        ),
    ]
