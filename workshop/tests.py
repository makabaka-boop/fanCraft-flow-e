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
