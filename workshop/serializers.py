from rest_framework import serializers
from .models import User, Fan, WorkOrder, WorkOrderLog


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ['id', 'username', 'role', 'is_active']
        read_only_fields = ['id']


class FanSerializer(serializers.ModelSerializer):
    responsible_person_name = serializers.CharField(source='responsible_person.username', read_only=True, default=None)

    class Meta:
        model = Fan
        fields = [
            'id', 'fan_number', 'bone_material', 'surface_type',
            'baking_station', 'responsible_person', 'responsible_person_name',
            'maintenance_cycle', 'is_active', 'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']

    def validate_responsible_person(self, value):
        if value and value.role != User.ROLE_CRAFTSMAN:
            raise serializers.ValidationError('责任人必须是工匠')
        return value


class WorkOrderSerializer(serializers.ModelSerializer):
    fan_number = serializers.CharField(source='fan.fan_number', read_only=True)
    craftsman_name = serializers.CharField(source='craftsman.username', read_only=True, default=None)
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    reinspect_priority_display = serializers.CharField(source='get_reinspect_priority_display', read_only=True, default=None)
    priority_adjusted_by_name = serializers.CharField(source='priority_adjusted_by.username', read_only=True, default=None)

    class Meta:
        model = WorkOrder
        fields = [
            'id', 'fan', 'fan_number', 'status', 'status_display',
            'craftsman', 'craftsman_name',
            'entry_time', 'baking_start', 'pressing_done',
            'last_operation_summary',
            'hinge_adjustment', 'crack_note', 'reinspection_result', 'delivery_note',
            'reinspect_priority', 'reinspect_priority_display',
            'priority_manual', 'priority_adjust_note', 'priority_adjusted_at', 'priority_adjusted_by', 'priority_adjusted_by_name',
            'created_at', 'updated_at',
        ]
        read_only_fields = [
            'id', 'created_at', 'updated_at',
            'reinspect_priority', 'reinspect_priority_display',
            'priority_manual', 'priority_adjust_note', 'priority_adjusted_at', 'priority_adjusted_by', 'priority_adjusted_by_name',
        ]


class WorkOrderLogSerializer(serializers.ModelSerializer):
    work_order_id = serializers.IntegerField(source='work_order.id', read_only=True)
    fan_number = serializers.CharField(source='work_order.fan.fan_number', read_only=True)
    action_type_display = serializers.CharField(source='get_action_type_display', read_only=True)
    operator_name = serializers.CharField(source='operator.username', read_only=True, default=None)

    class Meta:
        model = WorkOrderLog
        fields = [
            'id', 'work_order_id', 'fan_number', 'operator', 'operator_name',
            'action_type', 'action_type_display', 'old_status', 'new_status',
            'remark', 'created_at',
        ]
        read_only_fields = fields


class WorkOrderDetailSerializer(WorkOrderSerializer):
    operation_logs = WorkOrderLogSerializer(source='logs', many=True, read_only=True)

    class Meta(WorkOrderSerializer.Meta):
        fields = WorkOrderSerializer.Meta.fields + ['operation_logs']


class WorkOrderTransitionSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=[
        'start_baking', 'finish_pressing', 'adjust_hinge',
        'submit_reinspect', 'rework', 'finish_rework', 'deliver', 'suspend',
    ])
    hinge_adjustment = serializers.CharField(required=False, allow_blank=True, default='')
    crack_note = serializers.CharField(required=False, allow_blank=True, default='')
    reinspection_result = serializers.CharField(required=False, allow_blank=True, default='')
    delivery_note = serializers.CharField(required=False, allow_blank=True, default='')


class AdjustPrioritySerializer(serializers.Serializer):
    priority = serializers.ChoiceField(choices=[
        ('low', '低'),
        ('medium', '中'),
        ('high', '高'),
    ])
    adjust_note = serializers.CharField(required=True, allow_blank=False)


class HighRiskMaterialSerializer(serializers.Serializer):
    bone_material = serializers.CharField()
    total_orders = serializers.IntegerField()
    hinge_issue_count = serializers.IntegerField()
    hinge_issue_rate = serializers.FloatField()


class PendingReinspectSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    fan_number = serializers.CharField()
    status = serializers.CharField()
    status_display = serializers.CharField()
    baking_station = serializers.CharField()
    responsible_person_name = serializers.CharField(allow_null=True, default=None)
    entry_time = serializers.DateTimeField()
    days_pending = serializers.IntegerField()
    reinspect_priority = serializers.CharField(allow_null=True, default=None)
    reinspect_priority_display = serializers.CharField(allow_null=True, default=None)
    priority_manual = serializers.BooleanField(default=False)
    hinge_loose = serializers.BooleanField(default=False)
    has_crack_note = serializers.BooleanField(default=False)
    bone_material = serializers.CharField()


class StationTurnoverSerializer(serializers.Serializer):
    baking_station = serializers.CharField()
    total_orders = serializers.IntegerField()
    active_orders = serializers.IntegerField()
    completed_orders = serializers.IntegerField()
    avg_days = serializers.FloatField(allow_null=True)


class AlertSerializer(serializers.Serializer):
    alert_type = serializers.CharField()
    details = serializers.CharField()
    related_fan_number = serializers.CharField(allow_null=True, default=None)
    related_order_id = serializers.IntegerField(allow_null=True, default=None)
