from datetime import timedelta

from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from .models import Fan, User, WorkOrder


class WorkshopApiTests(APITestCase):
    def setUp(self):
        self.admin = User.objects.create_user('admin', password='pass123456', role=User.ROLE_ADMIN)
        self.craftsman = User.objects.create_user('craft', password='pass123456', role=User.ROLE_CRAFTSMAN)
        self.other_craftsman = User.objects.create_user('other', password='pass123456', role=User.ROLE_CRAFTSMAN)
        self.fan = Fan.objects.create(
            fan_number='FS-001',
            bone_material='紫檀',
            surface_type='绢面',
            baking_station='A1',
            responsible_person=self.craftsman,
            maintenance_cycle=1,
        )

    def test_existing_users_require_admin_to_register(self):
        response = self.client.post('/api/auth/register/', {
            'username': 'evil',
            'password': 'pass123456',
            'role': User.ROLE_ADMIN,
        })

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_fan_responsible_person_must_be_craftsman(self):
        self.client.force_authenticate(self.admin)

        response = self.client.post('/api/fans/', {
            'fan_number': 'FS-002',
            'bone_material': '竹',
            'surface_type': '纸面',
            'baking_station': 'A2',
            'responsible_person': self.admin.id,
            'maintenance_cycle': 30,
        })

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_work_order_direct_update_and_delete_are_blocked(self):
        order = WorkOrder.objects.create(fan=self.fan, craftsman=self.craftsman, entry_time=timezone.now())
        self.client.force_authenticate(self.admin)

        patch_response = self.client.patch(f'/api/work-orders/{order.id}/', {'status': WorkOrder.STATUS_DELIVERABLE})
        delete_response = self.client.delete(f'/api/work-orders/{order.id}/')

        self.assertEqual(patch_response.status_code, status.HTTP_405_METHOD_NOT_ALLOWED)
        self.assertEqual(delete_response.status_code, status.HTTP_405_METHOD_NOT_ALLOWED)

    def test_only_assigned_craftsman_can_transition_order(self):
        order = WorkOrder.objects.create(fan=self.fan, craftsman=self.craftsman, entry_time=timezone.now())
        self.client.force_authenticate(self.other_craftsman)

        response = self.client.post(f'/api/work-orders/{order.id}/transition/', {'action': 'start_baking'})

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_adjust_hinge_requires_baking_status(self):
        order = WorkOrder.objects.create(fan=self.fan, craftsman=self.craftsman, entry_time=timezone.now())
        self.client.force_authenticate(self.craftsman)

        response = self.client.post(f'/api/work-orders/{order.id}/transition/', {
            'action': 'adjust_hinge',
            'hinge_adjustment': '检查正常',
        })

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_rework_can_be_finished_with_new_conclusion(self):
        order = WorkOrder.objects.create(
            fan=self.fan,
            craftsman=self.craftsman,
            status=WorkOrder.STATUS_REWORK,
            entry_time=timezone.now(),
            rework_started_at=timezone.now(),
        )
        self.client.force_authenticate(self.craftsman)

        response = self.client.post(f'/api/work-orders/{order.id}/transition/', {
            'action': 'finish_rework',
            'reinspection_result': '返修后合格',
        })

        order.refresh_from_db()
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(order.status, WorkOrder.STATUS_REINSPECT)
        self.assertEqual(order.reinspection_result, '返修后合格')
        self.assertIsNotNone(order.reinspection_updated_at)

    def test_deliver_requires_reinspection_result_and_delivery_note(self):
        order = WorkOrder.objects.create(
            fan=self.fan,
            craftsman=self.craftsman,
            status=WorkOrder.STATUS_REINSPECT,
            entry_time=timezone.now(),
        )
        self.client.force_authenticate(self.craftsman)

        response = self.client.post(f'/api/work-orders/{order.id}/transition/', {'action': 'deliver'})

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_high_risk_material_uses_hinge_loose_flag_and_filters(self):
        other_fan = Fan.objects.create(
            fan_number='FS-002',
            bone_material='竹',
            surface_type='纸面',
            baking_station='A2',
            responsible_person=self.craftsman,
        )
        WorkOrder.objects.create(fan=self.fan, craftsman=self.craftsman, hinge_loose=False, hinge_adjustment='检查正常')
        WorkOrder.objects.create(fan=other_fan, craftsman=self.craftsman, hinge_loose=True, hinge_adjustment='松动已调整')
        self.client.force_authenticate(self.admin)

        response = self.client.get('/api/reports/high-risk-materials/?bone_material=竹')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data[0]['bone_material'], '竹')
        self.assertEqual(response.data[0]['hinge_issue_count'], 1)

    def test_reinspect_overdue_and_rework_alerts_are_detected(self):
        WorkOrder.objects.create(
            fan=self.fan,
            craftsman=self.craftsman,
            status=WorkOrder.STATUS_REINSPECT,
            entry_time=timezone.now() - timedelta(days=3),
            pressing_done=timezone.now() - timedelta(days=3),
        )
        fan2 = Fan.objects.create(
            fan_number='FS-002',
            bone_material='竹',
            surface_type='纸面',
            baking_station='A2',
            responsible_person=self.craftsman,
        )
        WorkOrder.objects.create(
            fan=fan2,
            craftsman=self.craftsman,
            status=WorkOrder.STATUS_REWORK,
            entry_time=timezone.now(),
            rework_started_at=timezone.now(),
            reinspection_result='旧结论',
            reinspection_updated_at=timezone.now() - timedelta(days=1),
        )
        self.client.force_authenticate(self.admin)

        response = self.client.get('/api/alerts/')

        alert_types = {item['alert_type'] for item in response.data}
        self.assertIn('reinspect_overdue', alert_types)
        self.assertIn('rework_no_conclusion', alert_types)

    def test_priority_auto_calculated_when_entering_reinspect(self):
        order = WorkOrder.objects.create(
            fan=self.fan,
            craftsman=self.craftsman,
            status=WorkOrder.STATUS_BAKING,
            entry_time=timezone.now(),
            baking_start=timezone.now(),
        )
        self.client.force_authenticate(self.craftsman)

        response = self.client.post(f'/api/work-orders/{order.id}/transition/', {
            'action': 'finish_pressing',
        })

        order.refresh_from_db()
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(order.status, WorkOrder.STATUS_REINSPECT)
        self.assertIsNotNone(order.reinspect_priority)
        self.assertIn(order.reinspect_priority, [
            WorkOrder.PRIORITY_LOW, WorkOrder.PRIORITY_MEDIUM, WorkOrder.PRIORITY_HIGH
        ])

    def test_priority_calculation_with_hinge_loose_and_crack_note(self):
        order = WorkOrder.objects.create(
            fan=self.fan,
            craftsman=self.craftsman,
            status=WorkOrder.STATUS_REINSPECT,
            entry_time=timezone.now(),
            pressing_done=timezone.now(),
            hinge_loose=True,
            crack_note='扇面有小裂口',
        )

        priority = order.calculate_reinspect_priority()

        self.assertEqual(priority, WorkOrder.PRIORITY_HIGH)

    def test_work_order_filter_by_priority(self):
        order_high = WorkOrder.objects.create(
            fan=self.fan,
            craftsman=self.craftsman,
            status=WorkOrder.STATUS_REINSPECT,
            entry_time=timezone.now(),
            pressing_done=timezone.now() - timedelta(days=10),
            hinge_loose=True,
            crack_note='裂口严重',
            reinspect_priority=WorkOrder.PRIORITY_HIGH,
        )
        fan2 = Fan.objects.create(
            fan_number='FS-002',
            bone_material='竹',
            surface_type='纸面',
            baking_station='A2',
            responsible_person=self.craftsman,
            maintenance_cycle=30,
        )
        order_low = WorkOrder.objects.create(
            fan=fan2,
            craftsman=self.craftsman,
            status=WorkOrder.STATUS_REINSPECT,
            entry_time=timezone.now(),
            pressing_done=timezone.now(),
            reinspect_priority=WorkOrder.PRIORITY_LOW,
        )
        self.client.force_authenticate(self.admin)

        response = self.client.get('/api/work-orders/?reinspect_priority=high')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['count'], 1)
        self.assertEqual(response.data['results'][0]['id'], order_high.id)
        self.assertEqual(response.data['results'][0]['reinspect_priority'], 'high')

    def test_pending_reinspect_report_includes_priority(self):
        WorkOrder.objects.create(
            fan=self.fan,
            craftsman=self.craftsman,
            status=WorkOrder.STATUS_REINSPECT,
            entry_time=timezone.now(),
            pressing_done=timezone.now() - timedelta(days=5),
            hinge_loose=True,
            crack_note='有裂口',
        )
        self.client.force_authenticate(self.admin)

        response = self.client.get('/api/reports/pending-reinspect/')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertGreater(len(response.data), 0)
        self.assertIn('reinspect_priority', response.data[0])
        self.assertIn('reinspect_priority_display', response.data[0])
        self.assertIn('priority_manual', response.data[0])
        self.assertIn('hinge_loose', response.data[0])
        self.assertIn('has_crack_note', response.data[0])
        self.assertIn('bone_material', response.data[0])

    def test_admin_can_manually_adjust_priority(self):
        order = WorkOrder.objects.create(
            fan=self.fan,
            craftsman=self.craftsman,
            status=WorkOrder.STATUS_REINSPECT,
            entry_time=timezone.now(),
            pressing_done=timezone.now(),
            reinspect_priority=WorkOrder.PRIORITY_LOW,
        )
        self.client.force_authenticate(self.admin)

        response = self.client.post(f'/api/work-orders/{order.id}/adjust-priority/', {
            'priority': 'high',
            'adjust_note': '客户急需，需优先处理',
        })

        order.refresh_from_db()
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(order.reinspect_priority, WorkOrder.PRIORITY_HIGH)
        self.assertTrue(order.priority_manual)
        self.assertEqual(order.priority_adjust_note, '客户急需，需优先处理')
        self.assertIsNotNone(order.priority_adjusted_at)
        self.assertEqual(order.priority_adjusted_by, self.admin)

    def test_craftsman_cannot_adjust_priority(self):
        order = WorkOrder.objects.create(
            fan=self.fan,
            craftsman=self.craftsman,
            status=WorkOrder.STATUS_REINSPECT,
            entry_time=timezone.now(),
            pressing_done=timezone.now(),
            reinspect_priority=WorkOrder.PRIORITY_LOW,
        )
        self.client.force_authenticate(self.craftsman)

        response = self.client.post(f'/api/work-orders/{order.id}/adjust-priority/', {
            'priority': 'high',
            'adjust_note': '想调高优先级',
        })

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_manual_priority_not_overridden_by_auto_calc(self):
        order = WorkOrder.objects.create(
            fan=self.fan,
            craftsman=self.craftsman,
            status=WorkOrder.STATUS_REINSPECT,
            entry_time=timezone.now(),
            pressing_done=timezone.now(),
            reinspect_priority=WorkOrder.PRIORITY_HIGH,
            priority_manual=True,
        )

        result = order.update_reinspect_priority(force=False)

        order.refresh_from_db()
        self.assertEqual(result, WorkOrder.PRIORITY_HIGH)
        self.assertTrue(order.priority_manual)

    def test_alerts_include_priority_summary(self):
        WorkOrder.objects.create(
            fan=self.fan,
            craftsman=self.craftsman,
            status=WorkOrder.STATUS_REINSPECT,
            entry_time=timezone.now(),
            pressing_done=timezone.now() - timedelta(days=10),
            hinge_loose=True,
            crack_note='严重裂口',
            reinspect_priority=WorkOrder.PRIORITY_HIGH,
        )
        self.client.force_authenticate(self.admin)

        response = self.client.get('/api/alerts/')

        alert_types = {item['alert_type'] for item in response.data}
        self.assertIn('high_priority_reinspect', alert_types)
