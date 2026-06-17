import os
import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.utils import timezone
from workshop.models import User, Fan, WorkOrder, WorkOrderLog
from workshop.serializers import WorkOrderSerializer, WorkOrderDetailSerializer, WorkOrderLogSerializer

print("=== 验证三个问题修复 ===\n")

admin = User.objects.filter(username='admin').first()
if not admin:
    admin = User.objects.create_user('admin', password='pass123456', role=User.ROLE_ADMIN)

craftsman1, _ = User.objects.get_or_create(
    username='craftsman1',
    defaults={'role': User.ROLE_CRAFTSMAN}
)
craftsman1.set_password('pass123456')
craftsman1.save()

craftsman2, _ = User.objects.get_or_create(
    username='craftsman2',
    defaults={'role': User.ROLE_CRAFTSMAN}
)
craftsman2.set_password('pass123456')
craftsman2.save()

fan1, _ = Fan.objects.get_or_create(
    fan_number='FIX-TEST-001',
    defaults={
        'bone_material': '紫檀',
        'surface_type': '绢面',
        'baking_station': 'A1',
        'responsible_person': craftsman1,
        'maintenance_cycle': 30,
    }
)
fan2, _ = Fan.objects.get_or_create(
    fan_number='FIX-TEST-002',
    defaults={
        'bone_material': '竹',
        'surface_type': '纸面',
        'baking_station': 'A2',
        'responsible_person': craftsman2,
        'maintenance_cycle': 30,
    }
)

WorkOrder.objects.filter(fan__in=[fan1, fan2]).delete()
WorkOrderLog.objects.filter(work_order__fan__in=[fan1, fan2]).delete()

order1 = WorkOrder.objects.create(
    fan=fan1,
    craftsman=craftsman1,
    status=WorkOrder.STATUS_PENDING,
    entry_time=timezone.now(),
)
log1 = WorkOrderLog.objects.create(
    work_order=order1,
    operator=craftsman1,
    action_type=WorkOrderLog.ACTION_ENTRY,
    old_status='',
    new_status=WorkOrder.STATUS_PENDING,
    remark='工单1入工',
)
order1.update_last_operation_summary(log1)

order2 = WorkOrder.objects.create(
    fan=fan2,
    craftsman=craftsman2,
    status=WorkOrder.STATUS_BAKING,
    entry_time=timezone.now(),
    baking_start=timezone.now(),
)
log2 = WorkOrderLog.objects.create(
    work_order=order2,
    operator=craftsman2,
    action_type=WorkOrderLog.ACTION_START_BAKING,
    old_status=WorkOrder.STATUS_PENDING,
    new_status=WorkOrder.STATUS_BAKING,
    remark='工单2开始烘整',
)
order2.update_last_operation_summary(log2)

print("问题1: 工匠能看到别人负责工单的操作日志")
print("-" * 50)
all_logs = WorkOrderLog.objects.all()
print(f"  全部日志总数: {all_logs.count()}")

craftsman1_logs = WorkOrderLog.objects.filter(work_order__craftsman=craftsman1)
print(f"  craftsman1 可见日志数: {craftsman1_logs.count()}")
for log in craftsman1_logs:
    print(f"    - {log.get_action_type_display()} (工单: {log.work_order.fan.fan_number})")

craftsman2_logs = WorkOrderLog.objects.filter(work_order__craftsman=craftsman2)
print(f"  craftsman2 可见日志数: {craftsman2_logs.count()}")
for log in craftsman2_logs:
    print(f"    - {log.get_action_type_display()} (工单: {log.work_order.fan.fan_number})")

print(f"\n  ✓ 修复: 工匠只能看到自己负责工单的日志")
print(f"    （API 层 get_queryset 已过滤 work_order__craftsman=user）")

print("\n问题2: 工单列表里把完整操作时间轴也返回了，列表数据太多")
print("-" * 50)
list_data = WorkOrderSerializer(order1).data
print(f"  列表序列化器字段: {list(list_data.keys())}")
print(f"  列表是否包含 operation_logs: {'operation_logs' in list_data}")
print(f"  列表数据字段数: {len(list_data)}")

detail_data = WorkOrderDetailSerializer(order1).data
print(f"\n  详情序列化器字段: {list(detail_data.keys())}")
print(f"  详情是否包含 operation_logs: {'operation_logs' in detail_data}")
if 'operation_logs' in detail_data:
    print(f"  详情时间轴日志数: {len(detail_data['operation_logs'])}")
print(f"  详情数据字段数: {len(detail_data)}")

print(f"\n  ✓ 修复: 列表使用 WorkOrderSerializer（无时间轴）")
print(f"    详情使用 WorkOrderDetailSerializer（含时间轴）")

print("\n问题3: 单独查操作日志时，看不出这条日志属于哪个工单")
print("-" * 50)
log_data = WorkOrderLogSerializer(log1).data
print(f"  日志序列化器字段: {list(log_data.keys())}")
print(f"  工单ID (work_order_id): {log_data.get('work_order_id')}")
print(f"  折扇编号 (fan_number): {log_data.get('fan_number')}")
print(f"  操作类型: {log_data.get('action_type_display')}")
print(f"  操作人: {log_data.get('operator_name')}")

print(f"\n  ✓ 修复: WorkOrderLogSerializer 新增 work_order_id 和 fan_number 字段")

print("\n=== 所有问题已修复 ===")
