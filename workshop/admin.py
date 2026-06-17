from django.contrib import admin
from .models import User, Fan, WorkOrder, WorkOrderLog


@admin.register(User)
class UserAdmin(admin.ModelAdmin):
    list_display = ['username', 'role', 'is_active']
    list_filter = ['role']


@admin.register(Fan)
class FanAdmin(admin.ModelAdmin):
    list_display = ['fan_number', 'bone_material', 'surface_type', 'baking_station', 'responsible_person', 'is_active']
    list_filter = ['bone_material', 'baking_station', 'is_active']
    search_fields = ['fan_number']


@admin.register(WorkOrder)
class WorkOrderAdmin(admin.ModelAdmin):
    list_display = [
        'id', 'fan', 'status', 'reinspection_priority', 'priority_manual',
        'craftsman', 'last_operation_summary', 'entry_time', 'created_at',
    ]
    list_filter = ['status', 'reinspection_priority', 'priority_manual']
    search_fields = ['fan__fan_number']
    readonly_fields = [
        'last_operation_summary', 'reinspection_priority', 'priority_manual',
        'priority_note', 'priority_updated_at', 'priority_updated_by',
    ]


@admin.register(WorkOrderLog)
class WorkOrderLogAdmin(admin.ModelAdmin):
    list_display = ['id', 'work_order', 'action_type', 'operator', 'old_status', 'new_status', 'created_at']
    list_filter = ['action_type', 'old_status', 'new_status', 'created_at']
    search_fields = ['work_order__fan__fan_number', 'operator__username', 'remark']
    readonly_fields = ['work_order', 'operator', 'action_type', 'old_status', 'new_status', 'remark', 'created_at']

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
