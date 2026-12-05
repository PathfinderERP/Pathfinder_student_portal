from rest_framework import viewsets, permissions, status
from rest_framework.decorators import action
from rest_framework.response import Response
from .models import ChapterTestResult
from .serializers import ChapterTestResultSerializer

class ChapterTestResultViewSet(viewsets.ModelViewSet):
    serializer_class = ChapterTestResultSerializer
    permission_classes = [permissions.IsAuthenticated]

    def list(self, request, *args, **kwargs):
        if str(request.query_params.get('grouped', '')).lower() != 'true' and 'page' not in request.query_params:
            return super().list(request, *args, **kwargs)

        queryset = self.filter_queryset(self.get_queryset())
        serialized = self.get_serializer(queryset, many=True).data

        if str(request.query_params.get('grouped', '')).lower() == 'true':
            grouped_map = {}
            for r in serialized:
                key = r.get('student') or r.get('student_name')
                if key not in grouped_map:
                    grouped_map[key] = {
                        'studentId': key,
                        'studentName': r.get('first_name') or r.get('student_name'),
                        'lastName': r.get('last_name') or '',
                        'email': r.get('email') or r.get('student_name'),
                        'admissionNumber': r.get('admission_number'),
                        'centreName': r.get('centre_name') or 'No Centre',
                        'className': r.get('class_name') or 'No Class',
                        'targetExam': r.get('target_exam') or 'No Exam',
                        'totalTests': 0,
                        'totalScore': 0,
                        'totalQuestions': 0,
                        'lastTestDate': r.get('created_at'),
                        'tests': [],
                    }
                s_data = grouped_map[key]
                s_data['totalTests'] += 1
                s_data['totalScore'] += r.get('score') or 0
                s_data['totalQuestions'] += r.get('total_questions') or 0
                s_data['tests'].append(r)
                if r.get('created_at') and (not s_data['lastTestDate'] or str(r['created_at']) > str(s_data['lastTestDate'])):
                    s_data['lastTestDate'] = r['created_at']

            grouped_list = sorted(
                grouped_map.values(),
                key=lambda s: str(s.get('lastTestDate') or ''),
                reverse=True,
            )

            filters_meta = {
                'classes': sorted({s['className'] for s in grouped_list if s.get('className')}),
                'centres': sorted({s['centreName'] for s in grouped_list if s.get('centreName')}),
                'exams': sorted({s['targetExam'] for s in grouped_list if s.get('targetExam')}),
            }

            search_q = (request.query_params.get('search') or '').strip().lower()
            sel_class = (request.query_params.get('class_name') or '').strip()
            sel_centre = (request.query_params.get('centre') or '').strip()
            sel_exam = (request.query_params.get('exam') or '').strip()
            rev_filter = (request.query_params.get('review') or '').strip()

            filtered = []
            for s in grouped_list:
                if search_q:
                    name_l = (s.get('studentName') or '').lower()
                    adm_l = (s.get('admissionNumber') or '').lower()
                    if search_q not in name_l and search_q not in adm_l:
                        continue
                if sel_class and s.get('className') != sel_class:
                    continue
                if sel_centre and s.get('centreName') != sel_centre:
                    continue
                if sel_exam and s.get('targetExam') != sel_exam:
                    continue
                if rev_filter in ('reviewed', 'pending'):
                    has_rev = any(bool(t.get('reflections')) and len(t['reflections']) > 0 for t in s['tests'])
                    if rev_filter == 'reviewed' and not has_rev:
                        continue
                    if rev_filter == 'pending' and has_rev:
                        continue
                filtered.append(s)
            items_to_page = filtered
        else:
            filters_meta = None
            items_to_page = list(serialized)

        try:
            page_num = max(1, int(request.query_params.get('page', 1)))
        except (TypeError, ValueError):
            page_num = 1
        try:
            page_size = min(200, max(1, int(request.query_params.get('page_size', 20))))
        except (TypeError, ValueError):
            page_size = 20

        total_count = len(items_to_page)
        total_pages = max(1, (total_count + page_size - 1) // page_size) if total_count > 0 else 1
        if page_num > total_pages:
            page_num = total_pages
        start = (page_num - 1) * page_size
        payload = {
            'count': total_count,
            'page': page_num,
            'page_size': page_size,
            'total_pages': total_pages,
            'results': items_to_page[start:start + page_size],
        }
        if filters_meta is not None:
            payload['filters_meta'] = filters_meta
        return Response(payload)

    def get_queryset(self):
        user = self.request.user
        user_type = getattr(user, 'user_type', None)
        if user.is_staff or user.is_superuser or user_type in ('admin', 'superadmin', 'staff', 'teacher'):
            assigned = getattr(user, 'assigned_centres', None)
            if assigned and isinstance(assigned, list) and len(assigned) > 0 and user_type != 'superadmin' and not user.is_superuser:
                centre_keys = []
                for c in assigned:
                    if isinstance(c, dict):
                        if c.get('name'): centre_keys.append(str(c['name']).strip().lower())
                        if c.get('code'): centre_keys.append(str(c['code']).strip().lower())
                    elif isinstance(c, str):
                        centre_keys.append(c.strip().lower())
                
                all_results = ChapterTestResult.objects.select_related('student').all()
                if not centre_keys:
                    return all_results
                
                matching_ids = []
                for r in all_results:
                    std = getattr(r, 'student', None)
                    if std:
                        std_cname = (getattr(std, 'centre_name', '') or '').strip().lower()
                        std_ccode = (getattr(std, 'centre_code', '') or '').strip().lower()
                        if any(ck in std_cname or ck in std_ccode or (std_cname and std_cname in ck) for ck in centre_keys):
                            matching_ids.append(r.pk)
                
                return ChapterTestResult.objects.filter(pk__in=matching_ids)

            return ChapterTestResult.objects.all()
        # Only return results for the logged-in student
        return ChapterTestResult.objects.filter(student=user)

    @action(detail=True, methods=['post'], url_path='save_reflections')
    def save_reflections(self, request, pk=None):
        result = self.get_object()
        user = request.user
        user_type = getattr(user, 'user_type', None)
        is_staff_or_admin = user.is_staff or user.is_superuser or user_type in ('admin', 'superadmin', 'staff', 'teacher')
        
        # Check permissions: student can only update their own result unless admin/staff
        if not is_staff_or_admin and result.student != user:
            return Response({'error': 'Permission denied'}, status=status.HTTP_403_FORBIDDEN)

        reflections_data = request.data.get('reflections')
        question_id = request.data.get('question_id')
        reflection = request.data.get('reflection')

        current = result.reflections or {}
        if not isinstance(current, dict):
            current = {}

        if isinstance(reflections_data, dict):
            for q_id, r_val in reflections_data.items():
                current[str(q_id)] = r_val
        elif question_id:
            current[str(question_id)] = reflection or ''
        else:
            return Response({'error': 'No reflections provided'}, status=status.HTTP_400_BAD_REQUEST)

        result.reflections = current
        result.save()
        return Response({'status': 'success', 'reflections': result.reflections})
