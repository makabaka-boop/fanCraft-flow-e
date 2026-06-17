from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils import timezone


class User(AbstractUser):
    ROLE_ADMIN = 'admin'
    ROLE_CRAFTSMAN = 'craftsman'
    ROLE_CHOICES = [
        (ROLE_ADMIN, '管理员'),
        (ROLE_CRAFTSMAN, '工匠'),
    ]
    role = models.CharField('角色', max_length=20, choices=ROLE_CHOICES, default=ROLE_CRAFTSMAN)

    class Meta:
        verbose_name = '用户'
        verbose_name_plural = '用户'


class Fan(models.Model):
    fan_number = models.CharField('折扇编号', max_length=64, unique=True)
    bone_material = models.CharField('扇骨材质', max_length=64)
    surface_type = models.CharField('扇面类型', max_length=64)
    baking_station = models.CharField('烘整工位', max_length=64)
    responsible_person = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='responsible_fans', verbose_name='责任人',
    )
    maintenance_cycle = models.PositiveIntegerField('保养周期(天)', default=90)
    is_active = models.BooleanField('是否启用', default=True)
    created_at = models.DateTimeField('创建时间', auto_now_add=True)
    updated_at = models.DateTimeField('更新时间', auto_now=True)

    class Meta:
        verbose_name = '折扇'
        verbose_name_plural = '折扇'
        ordering = ['-created_at']

    def __str__(self):
        return self.fan_number


class WorkOrder(models.Model):
    STATUS_PENDING = 'pending'
    STATUS_BAKING = 'baking'
    STATUS_REINSPECT = 'reinspect'
    STATUS_REWORK = 'rework'
    STATUS_DELIVERABLE = 'deliverable'
    STATUS_SUSPENDED = 'suspended'
    STATUS_CHOICES = [
        (STATUS_PENDING, '待入工'),
        (STATUS_BAKING, '烘整中'),
        (STATUS_REINSPECT, '待复检'),
        (STATUS_REWORK, '返修中'),
        (STATUS_DELIVERABLE, '可交付'),
        (STATUS_SUSPENDED, '停用留置'),
    ]

    PRIORITY_LOW = 'low'
    PRIORITY_MEDIUM = 'medium'
    PRIORITY_HIGH = 'high'
    PRIORITY_CHOICES = [
        (PRIORITY_LOW, '低'),
        (PRIORITY_MEDIUM, '中'),
        (PRIORITY_HIGH, '高'),
    ]

    fan = models.ForeignKey(Fan, on_delete=models.CASCADE, related_name='work_orders', verbose_name='折扇')
    status = models.CharField('状态', max_length=20, choices=STATUS_CHOICES, default=STATUS_PENDING)
    craftsman = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='work_orders', verbose_name='工匠',
    )
    entry_time = models.DateTimeField('入工时间', null=True, blank=True)
    baking_start = models.DateTimeField('烘整开始', null=True, blank=True)
    pressing_done = models.DateTimeField('压平完成', null=True, blank=True)
    completed_at = models.DateTimeField('完成时间', null=True, blank=True)
    hinge_loose = models.BooleanField('合页松动', default=False)
    reinspection_updated_at = models.DateTimeField('复检结论更新时间', null=True, blank=True)
    rework_started_at = models.DateTimeField('返修开始时间', null=True, blank=True)
    hinge_adjustment = models.TextField('合页调整', blank=True, default='')
    crack_note = models.TextField('裂口备注', blank=True, default='')
    reinspection_result = models.TextField('复检结果', blank=True, default='')
    delivery_note = models.TextField('交付说明', blank=True, default='')
    last_operation_summary = models.CharField('最近操作摘要', max_length=255, blank=True, default='')
    reinspection_priority = models.CharField(
        '复检优先级', max_length=10, choices=PRIORITY_CHOICES,
        blank=True, default='',
    )
    priority_manual = models.BooleanField('手动调整优先级', default=False)
    priority_note = models.TextField('优先级调整说明', blank=True, default='')
    priority_updated_at = models.DateTimeField('优先级更新时间', null=True, blank=True)
    priority_updated_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='priority_updated_orders', verbose_name='优先级调整人',
    )
    created_at = models.DateTimeField('创建时间', auto_now_add=True)
    updated_at = models.DateTimeField('更新时间', auto_now=True)

    class Meta:
        verbose_name = '工单'
        verbose_name_plural = '工单'
        ordering = ['-created_at']
        constraints = [
            models.UniqueConstraint(
                fields=['fan'],
                condition=models.Q(status__in=[
                    'pending', 'baking', 'reinspect', 'rework',
                ]),
                name='unique_active_work_order_per_fan',
            ),
        ]

    def __str__(self):
        return f'{self.fan.fan_number}-{self.get_status_display()}'

    def update_last_operation_summary(self, log):
        self.last_operation_summary = f'{log.get_action_type_display()}: {log.remark}' if log.remark else log.get_action_type_display()
        self.save(update_fields=['last_operation_summary', 'updated_at'])

    def get_reinspect_wait_days(self):
        ref_time = self.pressing_done or self.baking_start or self.entry_time or self.created_at
        if not ref_time:
            return 0
        return (timezone.now() - ref_time).days

    def get_material_risk_level(self):
        from django.db.models import Count
        material = self.fan.bone_material
        total = WorkOrder.objects.filter(fan__bone_material=material).count()
        if total == 0:
            return 'low'
        hinge_count = WorkOrder.objects.filter(
            fan__bone_material=material, hinge_loose=True
        ).count()
        rate = hinge_count / total
        if rate >= 0.3:
            return 'high'
        elif rate >= 0.15:
            return 'medium'
        return 'low'

    def calculate_reinspection_priority(self):
        if self.status not in (WorkOrder.STATUS_REINSPECT, WorkOrder.STATUS_REWORK):
            return ''

        score = 0

        wait_days = self.get_reinspect_wait_days()
        if wait_days >= 14:
            score += 3
        elif wait_days >= 7:
            score += 2
        elif wait_days >= 3:
            score += 1

        if self.hinge_loose:
            score += 2

        if self.crack_note and self.crack_note.strip():
            score += 2

        material_risk = self.get_material_risk_level()
        if material_risk == 'high':
            score += 2
        elif material_risk == 'medium':
            score += 1

        if score >= 5:
            return WorkOrder.PRIORITY_HIGH
        elif score >= 3:
            return WorkOrder.PRIORITY_MEDIUM
        else:
            return WorkOrder.PRIORITY_LOW

    def update_reinspection_priority(self, auto=True, note='', user=None):
        if auto and self.priority_manual:
            return

        priority = self.calculate_reinspection_priority()
        if not priority:
            if self.reinspection_priority:
                self.reinspection_priority = ''
                self.priority_manual = False
                self.priority_note = ''
                self.priority_updated_at = None
                self.priority_updated_by = None
                self.save(update_fields=[
                    'reinspection_priority', 'priority_manual',
                    'priority_note', 'priority_updated_at',
                    'priority_updated_by', 'updated_at',
                ])
            return

        if auto:
            self.reinspection_priority = priority
            self.priority_manual = False
            self.priority_note = ''
            self.priority_updated_at = timezone.now()
            self.priority_updated_by = None
        else:
            self.reinspection_priority = priority
            self.priority_manual = True
            self.priority_note = note
            self.priority_updated_at = timezone.now()
            self.priority_updated_by = user

        self.save(update_fields=[
            'reinspection_priority', 'priority_manual',
            'priority_note', 'priority_updated_at',
            'priority_updated_by', 'updated_at',
        ])


class WorkOrderLog(models.Model):
    ACTION_ENTRY = 'entry'
    ACTION_START_BAKING = 'start_baking'
    ACTION_FINISH_PRESSING = 'finish_pressing'
    ACTION_ADJUST_HINGE = 'adjust_hinge'
    ACTION_SUBMIT_REINSPECT = 'submit_reinspect'
    ACTION_REWORK = 'rework'
    ACTION_FINISH_REWORK = 'finish_rework'
    ACTION_DELIVER = 'deliver'
    ACTION_SUSPEND = 'suspend'
    ACTION_CHOICES = [
        (ACTION_ENTRY, '入工'),
        (ACTION_START_BAKING, '开始烘整'),
        (ACTION_FINISH_PRESSING, '压平完成'),
        (ACTION_ADJUST_HINGE, '合页调整'),
        (ACTION_SUBMIT_REINSPECT, '提交复检'),
        (ACTION_REWORK, '返修'),
        (ACTION_FINISH_REWORK, '返修完成'),
        (ACTION_DELIVER, '交付'),
        (ACTION_SUSPEND, '停用留置'),
    ]

    work_order = models.ForeignKey(WorkOrder, on_delete=models.CASCADE, related_name='logs', verbose_name='工单')
    operator = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='work_order_logs', verbose_name='操作人',
    )
    action_type = models.CharField('操作类型', max_length=30, choices=ACTION_CHOICES)
    old_status = models.CharField('变更前状态', max_length=20, choices=WorkOrder.STATUS_CHOICES, blank=True, default='')
    new_status = models.CharField('变更后状态', max_length=20, choices=WorkOrder.STATUS_CHOICES, blank=True, default='')
    remark = models.TextField('备注内容', blank=True, default='')
    created_at = models.DateTimeField('操作时间', auto_now_add=True)

    class Meta:
        verbose_name = '工单操作日志'
        verbose_name_plural = '工单操作日志'
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.work_order}-{self.get_action_type_display()}'
