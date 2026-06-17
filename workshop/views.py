from datetime import timedelta

from django.db.models import Count, Avg, F, Q, ExpressionWrapper, fields
from django.utils import timezone
from rest_framework import viewsets, status, permissions, serializers as drf_serializers
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated, AllowAny
from drf_spectacular.utils import extend_schema

from .models import User, Fan, WorkOrder, WorkOrderLog
from .serializers import (
    UserSerializer, FanSerializer, WorkOrderSerializer, WorkOrderDetailSerializer,
    WorkOrderLogSerializer,
    WorkOrderTransitionSerializer, AdjustPrioritySerializer, HighRiskMaterialSerializer,
    PendingReinspectSerializer, StationTurnoverSerializer, AlertSerializer,
)


class IsAdmin(permissions.BasePermission):
    def has_permission(self, request, view):
        return request.user.is_authenticated and request.user.role == User.ROLE_ADMIN


class IsCraftsman(permissions.BasePermission):
    def has_permission(self, request, view):
        return request.user.is_authenticated and request.user.role == User.ROLE_CRAFTSMAN


class FanViewSet(viewsets.ModelViewSet):
    queryset = Fan.objects.all()
    serializer_class = FanSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        params = self.request.query_params
        if params.get('bone_material'):
            qs = qs.filter(bone_material=params['bone_material'])
        if params.get('baking_station'):
            qs = qs.filter(baking_station=params['baking_station'])
        if params.get('responsible_person'):
            qs = qs.filter(responsible_person_id=params['responsible_person'])
        if params.get('is_active') is not None:
            qs = qs.filter(is_active=params['is_active'].lower() in ('true', '1', 'yes'))
        return qs

    def get_permissions(self):
        if self.action in ('create', 'update', 'partial_update', 'destroy'):
            return [IsAuthenticated(), IsAdmin()]
        return [IsAuthenticated()]


class WorkOrderViewSet(viewsets.ModelViewSet):
    queryset = WorkOrder.objects.select_related('fan', 'craftsman').all()
    serializer_class = WorkOrderSerializer

    def get_serializer_class(self):
        if self.action == 'retrieve':
            return WorkOrderDetailSerializer
        return WorkOrderSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        params = self.request.query_params
        if params.get('status'):
            qs = qs.filter(status=params['status'])
        if params.get('reinspect_priority'):
            qs = qs.filter(reinspect_priority=params['reinspect_priority'])
        if params.get('bone_material'):
            qs = qs.filter(fan__bone_material=params['bone_material'])
        if params.get('baking_station'):
            qs = qs.filter(fan__baking_station=params['baking_station'])
        if params.get('responsible_person'):
            qs = qs.filter(fan__responsible_person_id=params['responsible_person'])
        if params.get('craftsman'):
            qs = qs.filter(craftsman_id=params['craftsman'])
        if params.get('date_from'):
            qs = qs.filter(created_at__date__gte=params['date_from'])
        if params.get('date_to'):
            qs = qs.filter(created_at__date__lte=params['date_to'])
        return qs

    def get_permissions(self):
        if self.action == 'create':
            return [IsAuthenticated(), IsCraftsman()]
        return super().get_permissions()

    def update(self, request, *args, **kwargs):
        return Response({'detail': '工单不允许直接修改，请使用流转接口'}, status=status.HTTP_405_METHOD_NOT_ALLOWED)

    def partial_update(self, request, *args, **kwargs):
        return Response({'detail': '工单不允许直接修改，请使用流转接口'}, status=status.HTTP_405_METHOD_NOT_ALLOWED)

    def destroy(self, request, *args, **kwargs):
        return Response({'detail': '工单不允许删除'}, status=status.HTTP_405_METHOD_NOT_ALLOWED)

    def perform_create(self, serializer):
        fan = serializer.validated_data['fan']
        active_statuses = [
            WorkOrder.STATUS_PENDING, WorkOrder.STATUS_BAKING,
            WorkOrder.STATUS_REINSPECT, WorkOrder.STATUS_REWORK,
        ]
        if WorkOrder.objects.filter(fan=fan, status__in=active_statuses).exists():
            raise drf_serializers.ValidationError(
                {'fan': f'折扇 {fan.fan_number} 存在活跃工单，不能重复入工'}
            )
        serializer.save(
            craftsman=self.request.user,
            status=WorkOrder.STATUS_PENDING,
            entry_time=timezone.now(),
        )

    @extend_schema(
        request=WorkOrderTransitionSerializer,
        responses={200: WorkOrderSerializer},
        description='工匠提交工单流转操作',
    )
    @action(detail=True, methods=['post'], permission_classes=[IsAuthenticated, IsCraftsman])
    def transition(self, request, pk=None):
        order = self.get_object()
        if order.craftsman_id != request.user.id:
            return Response({'detail': '只能操作自己负责的工单'}, status=status.HTTP_403_FORBIDDEN)

        ser = WorkOrderTransitionSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        action_type = ser.validated_data['action']

        transitions = {
            'start_baking': (WorkOrder.STATUS_PENDING, WorkOrder.STATUS_BAKING),
            'finish_pressing': (WorkOrder.STATUS_BAKING, WorkOrder.STATUS_REINSPECT),
            'adjust_hinge': (WorkOrder.STATUS_BAKING, WorkOrder.STATUS_BAKING),
            'submit_reinspect': (WorkOrder.STATUS_REINSPECT, WorkOrder.STATUS_REINSPECT),
            'rework': (WorkOrder.STATUS_REINSPECT, WorkOrder.STATUS_REWORK),
            'finish_rework': (WorkOrder.STATUS_REWORK, WorkOrder.STATUS_REINSPECT),
            'deliver': (WorkOrder.STATUS_REINSPECT, WorkOrder.STATUS_DELIVERABLE),
            'suspend': (WorkOrder.STATUS_PENDING, WorkOrder.STATUS_SUSPENDED),
        }

        if action_type not in transitions:
            return Response({'detail': f'无效操作: {action_type}'}, status=status.HTTP_400_BAD_REQUEST)

        expected_current, new_status = transitions[action_type]
        if order.status != expected_current and action_type != 'suspend':
            return Response(
                {'detail': f'当前状态为 {order.get_status_display()}，无法执行此操作'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if action_type == 'suspend':
            if order.status not in (WorkOrder.STATUS_PENDING, WorkOrder.STATUS_BAKING):
                return Response(
                    {'detail': '仅待入工或烘整中状态可停用留置'},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            order.status = WorkOrder.STATUS_SUSPENDED

        elif action_type == 'start_baking':
            order.status = WorkOrder.STATUS_BAKING
            order.baking_start = timezone.now()

        elif action_type == 'finish_pressing':
            order.status = WorkOrder.STATUS_REINSPECT
            order.pressing_done = timezone.now()

        elif action_type == 'adjust_hinge':
            order.hinge_adjustment = ser.validated_data.get('hinge_adjustment', '') or order.hinge_adjustment
            order.hinge_loose = True

        elif action_type == 'submit_reinspect':
            order.reinspection_result = ser.validated_data.get('reinspection_result', '') or order.reinspection_result
            order.reinspection_updated_at = timezone.now()

        elif action_type == 'rework':
            order.status = WorkOrder.STATUS_REWORK
            order.crack_note = ser.validated_data.get('crack_note', '') or order.crack_note
            order.rework_started_at = timezone.now()

        elif action_type == 'finish_rework':
            reinspection_result = ser.validated_data.get('reinspection_result', '')
            if not reinspection_result:
                return Response({'detail': '返修完成必须填写复检结果'}, status=status.HTTP_400_BAD_REQUEST)
            order.status = WorkOrder.STATUS_REINSPECT
            order.reinspection_result = reinspection_result
            order.reinspection_updated_at = timezone.now()

        elif action_type == 'deliver':
            reinspection_result = ser.validated_data.get('reinspection_result', '') or order.reinspection_result
            delivery_note = ser.validated_data.get('delivery_note', '') or order.delivery_note
            if not reinspection_result or not delivery_note:
                return Response({'detail': '交付必须填写复检结果和交付说明'}, status=status.HTTP_400_BAD_REQUEST)
            order.status = WorkOrder.STATUS_DELIVERABLE
            order.completed_at = timezone.now()
            order.delivery_note = delivery_note
            order.reinspection_result = reinspection_result
            order.reinspection_updated_at = timezone.now()

        order.save()

        if new_status == WorkOrder.STATUS_REINSPECT:
            order.update_reinspect_priority(now=timezone.now())

        return Response(WorkOrderSerializer(order).data)

    @extend_schema(
        request=AdjustPrioritySerializer,
        responses={200: WorkOrderSerializer},
        description='管理员手动调整复检优先级',
    )
    @action(detail=True, methods=['post'], permission_classes=[IsAuthenticated, IsAdmin], url_path='adjust-priority')
    def adjust_priority(self, request, pk=None):
        order = self.get_object()
        if order.status != WorkOrder.STATUS_REINSPECT:
            return Response(
                {'detail': '仅待复检状态的工单可调整优先级'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        ser = AdjustPrioritySerializer(data=request.data)
        ser.is_valid(raise_exception=True)

        order.reinspect_priority = ser.validated_data['priority']
        order.priority_manual = True
        order.priority_adjust_note = ser.validated_data['adjust_note']
        order.priority_adjusted_at = timezone.now()
        order.priority_adjusted_by = request.user
        order.save(update_fields=[
            'reinspect_priority', 'priority_manual', 'priority_adjust_note',
            'priority_adjusted_at', 'priority_adjusted_by', 'updated_at',
        ])

        return Response(WorkOrderSerializer(order).data)


class WorkOrderLogViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = WorkOrderLog.objects.select_related('work_order', 'work_order__fan', 'operator').all()
    serializer_class = WorkOrderLogSerializer

    def get_permissions(self):
        return [IsAuthenticated()]

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user
        if user.role == User.ROLE_CRAFTSMAN:
            qs = qs.filter(work_order__craftsman=user)
        return qs


@extend_schema(tags=['报表分析'], responses={200: HighRiskMaterialSerializer(many=True)})
@api_view(['GET'])
@permission_classes([IsAuthenticated])
def high_risk_materials(request):
    orders = WorkOrder.objects.all()
    if request.query_params.get('bone_material'):
        orders = orders.filter(fan__bone_material=request.query_params['bone_material'])
    if request.query_params.get('baking_station'):
        orders = orders.filter(fan__baking_station=request.query_params['baking_station'])

    all_materials = orders.values('fan__bone_material').annotate(
        total_orders=Count('id'),
    )
    hinge_materials = orders.filter(hinge_loose=True).values('fan__bone_material').annotate(
        hinge_issue_count=Count('id'),
    )
    hinge_map = {m['fan__bone_material']: m['hinge_issue_count'] for m in hinge_materials}
    result = []
    for item in all_materials:
        hinge_count = hinge_map.get(item['fan__bone_material'], 0)
        rate = hinge_count / item['total_orders'] if item['total_orders'] else 0
        result.append({
            'bone_material': item['fan__bone_material'],
            'total_orders': item['total_orders'],
            'hinge_issue_count': hinge_count,
            'hinge_issue_rate': round(rate, 4),
        })
    result.sort(key=lambda x: x['hinge_issue_rate'], reverse=True)
    return Response(HighRiskMaterialSerializer(result, many=True).data)


@extend_schema(tags=['报表分析'], responses={200: PendingReinspectSerializer(many=True)})
@api_view(['GET'])
@permission_classes([IsAuthenticated])
def pending_reinspect_list(request):
    orders = WorkOrder.objects.filter(
        status=WorkOrder.STATUS_REINSPECT
    ).select_related('fan', 'fan__responsible_person')

    params = request.query_params
    if params.get('reinspect_priority'):
        orders = orders.filter(reinspect_priority=params['reinspect_priority'])
    if params.get('baking_station'):
        orders = orders.filter(fan__baking_station=params['baking_station'])
    if params.get('bone_material'):
        orders = orders.filter(fan__bone_material=params['bone_material'])

    result = []
    now = timezone.now()
    for order in orders:
        ref_time = order.pressing_done or order.baking_start or order.entry_time or order.created_at
        days = (now - ref_time).days if ref_time else 0
        if not order.reinspect_priority:
            order.update_reinspect_priority(now=now)
        result.append({
            'id': order.id,
            'fan_number': order.fan.fan_number,
            'status': order.status,
            'status_display': order.get_status_display(),
            'baking_station': order.fan.baking_station,
            'responsible_person_name': (
                order.fan.responsible_person.username if order.fan.responsible_person else None
            ),
            'entry_time': order.entry_time,
            'days_pending': days,
            'reinspect_priority': order.reinspect_priority,
            'reinspect_priority_display': order.get_reinspect_priority_display() if order.reinspect_priority else None,
            'priority_manual': order.priority_manual,
            'hinge_loose': order.hinge_loose,
            'has_crack_note': bool(order.crack_note and order.crack_note.strip()),
            'bone_material': order.fan.bone_material,
        })
    result.sort(key=lambda x: {
        WorkOrder.PRIORITY_HIGH: 0,
        WorkOrder.PRIORITY_MEDIUM: 1,
        WorkOrder.PRIORITY_LOW: 2,
        None: 3,
    }.get(x['reinspect_priority'], 3))
    return Response(PendingReinspectSerializer(result, many=True).data)


@extend_schema(tags=['报表分析'], responses={200: StationTurnoverSerializer(many=True)})
@api_view(['GET'])
@permission_classes([IsAuthenticated])
def station_turnover(request):
    active_statuses = [
        WorkOrder.STATUS_PENDING, WorkOrder.STATUS_BAKING,
        WorkOrder.STATUS_REINSPECT, WorkOrder.STATUS_REWORK,
    ]
    completed_statuses = [WorkOrder.STATUS_DELIVERABLE, WorkOrder.STATUS_SUSPENDED]

    stations = Fan.objects.values_list('baking_station', flat=True).distinct()
    result = []
    for station in stations:
        fan_ids = Fan.objects.filter(baking_station=station).values_list('id', flat=True)
        station_orders = WorkOrder.objects.filter(fan_id__in=fan_ids)
        total = station_orders.count()
        active = station_orders.filter(status__in=active_statuses).count()
        completed = station_orders.filter(status__in=completed_statuses).count()

        completed_with_times = station_orders.filter(
            status__in=completed_statuses,
            entry_time__isnull=False,
            pressing_done__isnull=False,
        )
        avg_days = None
        if completed_with_times.exists():
            avg_result = completed_with_times.annotate(
                duration=ExpressionWrapper(
                    F('pressing_done') - F('entry_time'),
                    output_field=fields.DurationField(),
                )
            ).aggregate(avg=Avg('duration'))['avg']
            if avg_result:
                avg_days = round(avg_result.total_seconds() / 86400, 1)

        result.append({
            'baking_station': station,
            'total_orders': total,
            'active_orders': active,
            'completed_orders': completed,
            'avg_days': avg_days,
        })
    return Response(StationTurnoverSerializer(result, many=True).data)


@extend_schema(tags=['智能告警'], responses={200: AlertSerializer(many=True)})
@api_view(['GET'])
@permission_classes([IsAuthenticated])
def auto_alerts(request):
    alerts = []
    now = timezone.now()

    all_materials = WorkOrder.objects.values('fan__bone_material').annotate(
        total=Count('id'),
    )
    hinge_materials = WorkOrder.objects.filter(hinge_loose=True).values('fan__bone_material').annotate(
        hinge_count=Count('id'),
    )
    hinge_map = {m['fan__bone_material']: m['hinge_count'] for m in hinge_materials}
    for item in all_materials:
        hinge_count = hinge_map.get(item['fan__bone_material'], 0)
        rate = hinge_count / item['total'] if item['total'] else 0
        if rate >= 0.3:
            alerts.append({
                'alert_type': 'high_hinge_rate',
                'details': f"材质 {item['fan__bone_material']} 合页松动率达 {rate:.0%}，超过 30% 阈值",
                'related_fan_number': None,
                'related_order_id': None,
            })

    reinspect_orders = WorkOrder.objects.filter(
        status=WorkOrder.STATUS_REINSPECT,
    ).select_related('fan')
    high_priority_count = 0
    medium_priority_count = 0
    for order in reinspect_orders:
        if not order.reinspect_priority:
            order.update_reinspect_priority(now=now)
        if order.reinspect_priority == WorkOrder.PRIORITY_HIGH:
            high_priority_count += 1
        elif order.reinspect_priority == WorkOrder.PRIORITY_MEDIUM:
            medium_priority_count += 1

        ref_time = order.pressing_done or order.baking_start or order.entry_time or order.created_at
        if ref_time and (now - ref_time).days > order.fan.maintenance_cycle:
            priority_label = order.get_reinspect_priority_display() if order.reinspect_priority else '未评定'
            alerts.append({
                'alert_type': 'reinspect_overdue',
                'details': f"折扇 {order.fan.fan_number} 复检已超期 {(now - ref_time).days} 天（保养周期 {order.fan.maintenance_cycle} 天），当前优先级：{priority_label}",
                'related_fan_number': order.fan.fan_number,
                'related_order_id': order.id,
            })

    if high_priority_count > 0:
        alerts.append({
            'alert_type': 'high_priority_reinspect',
            'details': f"当前有 {high_priority_count} 个高优先级待复检工单，请优先处理",
            'related_fan_number': None,
            'related_order_id': None,
        })
    if medium_priority_count > 0:
        alerts.append({
            'alert_type': 'medium_priority_reinspect',
            'details': f"当前有 {medium_priority_count} 个中优先级待复检工单",
            'related_fan_number': None,
            'related_order_id': None,
        })

    active_statuses = [
        WorkOrder.STATUS_PENDING, WorkOrder.STATUS_BAKING,
        WorkOrder.STATUS_REINSPECT, WorkOrder.STATUS_REWORK,
    ]
    station_counts = {}
    for order in WorkOrder.objects.filter(status__in=active_statuses).select_related('fan'):
        station = order.fan.baking_station
        station_counts.setdefault(station, []).append(order)
    for station, orders in station_counts.items():
        if len(orders) >= 5:
            high_in_station = sum(1 for o in orders if o.reinspect_priority == WorkOrder.PRIORITY_HIGH)
            extra = f"，其中高优先级 {high_in_station} 个" if high_in_station > 0 else ""
            alerts.append({
                'alert_type': 'station_backlog',
                'details': f"工位 {station} 积压 {len(orders)} 个活跃工单{extra}",
                'related_fan_number': None,
                'related_order_id': None,
            })

    rework_no_conclusion = WorkOrder.objects.filter(
        status=WorkOrder.STATUS_REWORK,
    ).select_related('fan')
    for order in rework_no_conclusion:
        if not order.reinspection_updated_at or (
            order.rework_started_at and order.reinspection_updated_at < order.rework_started_at
        ):
            alerts.append({
                'alert_type': 'rework_no_conclusion',
                'details': f"折扇 {order.fan.fan_number} 返修后未更新复检结论或交付说明",
                'related_fan_number': order.fan.fan_number,
                'related_order_id': order.id,
            })

    return Response(AlertSerializer(alerts, many=True).data)


class RegisterSerializer(drf_serializers.Serializer):
    username = drf_serializers.CharField(max_length=150)
    password = drf_serializers.CharField(write_only=True)
    role = drf_serializers.ChoiceField(choices=[User.ROLE_ADMIN, User.ROLE_CRAFTSMAN])


@extend_schema(tags=['认证'], request=RegisterSerializer, responses={201: UserSerializer})
@api_view(['POST'])
@permission_classes([AllowAny])
def register(request):
    if User.objects.exists() and not (request.user.is_authenticated and request.user.role == User.ROLE_ADMIN):
        return Response({'detail': '仅管理员可继续创建用户'}, status=status.HTTP_403_FORBIDDEN)

    serializer = RegisterSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    user = User.objects.create_user(
        username=serializer.validated_data['username'],
        password=serializer.validated_data['password'],
        role=serializer.validated_data['role'],
    )
    return Response(UserSerializer(user).data, status=status.HTTP_201_CREATED)
