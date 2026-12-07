from rest_framework import viewsets, permissions, status, pagination
from rest_framework.decorators import action
from rest_framework.response import Response
from django.db.models import Q
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.utils.decorators import method_decorator
from .models import Question, QuestionImage
from .serializers import QuestionSerializer, QuestionImageSerializer
from master_data.models import ClassLevel, Subject, Topic, ExamType, TargetExam
from bson import ObjectId
import csv
import io
import os
import json
import re
import uuid
from datetime import datetime, timedelta
import fitz  # PyMuPDF
import PIL.Image
import google.generativeai as genai
from django.core.files.base import ContentFile
from rest_framework.views import APIView
from rest_framework.parsers import MultiPartParser, FormParser

class QuestionPagination(pagination.PageNumberPagination):
    page_size = 20

class QuestionViewSet(viewsets.ModelViewSet):
    queryset = Question.objects.all()
    serializer_class = QuestionSerializer
    permission_classes = [permissions.IsAuthenticated]
    pagination_class = None

    @staticmethod
    def _parse_json_field(val, default=None):
        if val is None:
            return [] if default is None else default
        if isinstance(val, (list, dict)):
            return val
        if isinstance(val, str):
            try:
                parsed = json.loads(val)
                return parsed if parsed is not None else ([] if default is None else default)
            except Exception:
                return [] if default is None else default
        return [] if default is None else default

    @classmethod
    def _serialize_mongo_question(cls, doc):
        def _fmt_dt(dt):
            if hasattr(dt, 'isoformat'):
                s = dt.isoformat()
                return s.replace('+00:00', 'Z')
            return dt

        return {
            'id': str(doc.get('_id', '')),
            'class_level': doc.get('class_level_id'),
            'subject': doc.get('subject_id'),
            'chapter': doc.get('chapter_id'),
            'topic': doc.get('topic_id'),
            'exam_type': doc.get('exam_type_id'),
            'target_exam': doc.get('target_exam_id'),
            'test_name': doc.get('test_name_id'),
            'class_levels': cls._parse_json_field(doc.get('class_levels'), []),
            'subjects': cls._parse_json_field(doc.get('subjects'), []),
            'chapters': cls._parse_json_field(doc.get('chapters'), []),
            'topics': cls._parse_json_field(doc.get('topics'), []),
            'exam_types': cls._parse_json_field(doc.get('exam_types'), []),
            'target_exams': cls._parse_json_field(doc.get('target_exams'), []),
            'test_names': cls._parse_json_field(doc.get('test_names'), []),
            'difficulty_levels': cls._parse_json_field(doc.get('difficulty_levels'), []),
            'question_type': doc.get('question_type') or 'SINGLE_CHOICE',
            'difficulty_level': doc.get('difficulty_level') or '1',
            'solve_time': doc.get('solve_time') if doc.get('solve_time') is not None else 60,
            'content': doc.get('content') or '',
            'image_1': doc.get('image_1'),
            'image_2': doc.get('image_2'),
            'solution': doc.get('solution'),
            'question_options': cls._parse_json_field(doc.get('question_options'), []),
            'answer_from': doc.get('answer_from'),
            'answer_to': doc.get('answer_to'),
            'has_calculator': bool(doc.get('has_calculator', False)),
            'use_numeric_options': bool(doc.get('use_numeric_options', False)),
            'is_wrong': bool(doc.get('is_wrong', False)),
            'created_at': _fmt_dt(doc.get('created_at')),
            'updated_at': _fmt_dt(doc.get('updated_at')),
        }

    @staticmethod
    def _build_mongo_question_query(params):
        from master_data.models import Subject, Chapter, Topic
        and_conditions = []

        fk_fields = [
            ('class_level', 'class_level_id', 'class_levels'),
            ('subject', 'subject_id', 'subjects'),
            ('chapter', 'chapter_id', 'chapters'),
            ('topic', 'topic_id', 'topics'),
            ('exam_type', 'exam_type_id', 'exam_types'),
            ('target_exam', 'target_exam_id', 'target_exams'),
            ('test_name', 'test_name_id', 'test_names'),
        ]

        for param, db_col, json_col in fk_fields:
            raw = params.get(param)
            if not raw:
                continue
            tokens = [t.strip() for t in str(raw).split(',') if t.strip()]
            if not tokens:
                continue

            include_null = any(t.lower() == 'null' or t == '__NULL__' for t in tokens)
            val_tokens = [t for t in tokens if t.lower() != 'null' and t != '__NULL__']
            or_clauses = []

            if include_null:
                or_clauses.append({
                    '$and': [
                        {'$or': [{db_col: None}, {db_col: {'$exists': False}}]},
                        {'$or': [{json_col: None}, {json_col: []}, {json_col: '[]'}, {json_col: ''}, {json_col: {'$exists': False}}]},
                    ]
                })

            if val_tokens:
                match_vals = []
                for t in val_tokens:
                    match_vals.append(t)
                    if t.isdigit():
                        match_vals.append(int(t))
                match_vals = list(set(match_vals))
                or_clauses.append({db_col: {'$in': match_vals}})
                or_clauses.append({json_col: {'$in': match_vals}})
                for t in val_tokens:
                    esc = re.escape(t)
                    or_clauses.append({json_col: {'$regex': rf'(?:^|[\[, ])"?{esc}"?(?:[\], ]|$)'}})

            if len(or_clauses) == 1:
                and_conditions.append(or_clauses[0])
            elif or_clauses:
                and_conditions.append({'$or': or_clauses})

        diff_raw = params.get('difficulty_level')
        if diff_raw:
            level_key_to_num = {
                'very_easy': '1',
                'easy': '2',
                'moderate': '3',
                'hard': '4',
                'very_hard': '5',
            }
            level_num_to_key = {v: k for k, v in level_key_to_num.items()}
            diff_tokens = [t.strip().lower() for t in str(diff_raw).split(',') if t.strip()]
            expanded = set()
            for dt_val in diff_tokens:
                expanded.add(dt_val)
                if dt_val in level_key_to_num:
                    expanded.add(level_key_to_num[dt_val])
                if dt_val in level_num_to_key:
                    expanded.add(level_num_to_key[dt_val])
            if expanded:
                exp_list = list(expanded)
                diff_or = [
                    {'difficulty_level': {'$in': exp_list}},
                    {'difficulty_levels': {'$in': exp_list}},
                ]
                for dv in exp_list:
                    diff_or.append({'difficulty_levels': {'$regex': re.escape(dv), '$options': 'i'}})
                and_conditions.append({'$or': diff_or})

        q_type = params.get('question_type')
        if q_type:
            and_conditions.append({'question_type': q_type})

        is_wrong = params.get('is_wrong')
        if is_wrong is not None and is_wrong != '':
            and_conditions.append({'is_wrong': str(is_wrong).lower() == 'true'})

        filter_date = params.get('filter_date')
        if filter_date:
            try:
                start_dt = datetime.strptime(filter_date.strip(), '%Y-%m-%d')
                end_dt = start_dt + timedelta(days=1)
                and_conditions.append({'created_at': {'$gte': start_dt, '$lt': end_dt}})
            except ValueError:
                pass

        search_raw = (params.get('search') or '').strip()
        if search_raw:
            search_lower = search_raw.lower()
            norm_search = re.sub(r'[^a-z0-9]', '', search_lower)
            search_or = [{'content': {'$regex': re.escape(search_raw), '$options': 'i'}}]

            if ObjectId.is_valid(search_raw):
                search_or.append({'_id': ObjectId(search_raw)})

            def _matching_master_ids(model_cls):
                ids = []
                for obj_id, name in model_cls.objects.values_list('id', 'name'):
                    if not name:
                        continue
                    n_low = str(name).lower()
                    if search_lower in n_low or (norm_search and norm_search in re.sub(r'[^a-z0-9]', '', n_low)):
                        ids.append(obj_id)
                        ids.append(str(obj_id))
                return ids

            sub_ids = _matching_master_ids(Subject)
            if sub_ids:
                search_or.append({'subject_id': {'$in': sub_ids}})
            chap_ids = _matching_master_ids(Chapter)
            if chap_ids:
                search_or.append({'chapter_id': {'$in': chap_ids}})
            top_ids = _matching_master_ids(Topic)
            if top_ids:
                search_or.append({'topic_id': {'$in': top_ids}})

            and_conditions.append({'$or': search_or})

        if len(and_conditions) > 1:
            return {'$and': and_conditions}
        return and_conditions[0] if and_conditions else {}

    def _list_paginated_pymongo(self, request):
        import hashlib
        from django.core.cache import cache
        from api.db_utils import get_db

        force_refresh = str(request.query_params.get('refresh', '')).lower() == 'true'
        ver = cache.get("question_bank_page_ver_v1", 1)
        param_items = sorted(
            (k, v) for k, v in request.query_params.items() if k != 'refresh'
        )
        param_hash = hashlib.md5(json.dumps(param_items, sort_keys=True).encode()).hexdigest()
        page_cache_key = f"question_bank_pg_v{ver}_{param_hash}"

        if not force_refresh:
            cached_payload = cache.get(page_cache_key)
            if cached_payload is not None:
                return Response(cached_payload)

        db = get_db()
        if db is None:
            return None

        col = db['questions_question']
        mongo_query = self._build_mongo_question_query(request.query_params)
        sort_by = request.query_params.get('sort_by', 'newest')
        sort_dir = 1 if sort_by == 'oldest' else -1

        if str(request.query_params.get('ids_only', '')).lower() == 'true':
            ids = [str(d['_id']) for d in col.find(mongo_query, {'_id': 1}).sort([('created_at', sort_dir), ('_id', sort_dir)])]
            payload = {'ids': ids, 'count': len(ids)}
            cache.set(page_cache_key, payload, 3600)
            return Response(payload)

        try:
            page_num = max(1, int(request.query_params.get('page', 1)))
        except (TypeError, ValueError):
            page_num = 1

        try:
            page_size = min(200, max(1, int(request.query_params.get('page_size', 20))))
        except (TypeError, ValueError):
            page_size = 20

        total_count = col.estimated_document_count() if not mongo_query else col.count_documents(mongo_query)
        total_pages = max(1, (total_count + page_size - 1) // page_size) if total_count > 0 else 1
        if page_num > total_pages:
            page_num = total_pages

        skip = (page_num - 1) * page_size
        docs = list(col.find(mongo_query).sort([('created_at', sort_dir), ('_id', sort_dir)]).skip(skip).limit(page_size))
        results = [self._serialize_mongo_question(d) for d in docs]

        payload = {
            'count': total_count,
            'page': page_num,
            'page_size': page_size,
            'total_pages': total_pages,
            'results': results,
        }
        cache.set(page_cache_key, payload, 3600)
        return Response(payload)

    def list(self, request, *args, **kwargs):
        if 'page' in request.query_params or str(request.query_params.get('ids_only', '')).lower() == 'true':
            paginated_resp = self._list_paginated_pymongo(request)
            if paginated_resp is not None:
                return paginated_resp

        from django.core.cache import cache
        is_unfiltered = len(request.query_params) == 0
        cache_key = "question_bank_all_v1"

        if is_unfiltered:
            cached_data = cache.get(cache_key)
            if cached_data is not None:
                return Response(cached_data)

        queryset = self.filter_queryset(self.get_queryset())
        page = self.paginate_queryset(queryset)
        if page is not None:
            serializer = self.get_serializer(page, many=True)
            return self.get_paginated_response(serializer.data)

        serializer = self.get_serializer(queryset, many=True)
        data = serializer.data

        if is_unfiltered:
            cache.set(cache_key, data, 86400 * 7) # 7-day cache, invalidated on mutation

        return Response(data)
    
    def get_queryset(self):
        queryset = Question.objects.all()
        
        # Extended Filtering Logic
        filters = {
            'subject': 'subject__id',
            'topic': 'topic__id',
            'class_level': 'class_level',
            'exam_type': 'exam_type__id',
            'exam_type_name': 'exam_type__name__iexact',
            'target_exam': 'target_exam__id',
            'test_name': 'test_name__id',
            'chapter': 'chapter__id',
            'is_wrong': 'is_wrong'
        }

        for param, field in filters.items():
            val = self.request.query_params.get(param)
            if val:
                if val.lower() == 'null':
                    queryset = queryset.filter(**{f"{field.split('__')[0]}__isnull": True})
                elif param == 'is_wrong':
                    queryset = queryset.filter(is_wrong=val.lower() == 'true')
                elif param == 'class_level':
                    # Allow questions explicitly tagged for this class OR general questions without class restriction
                    queryset = queryset.filter(Q(class_level=val) | Q(class_level__isnull=True))
                elif param == 'target_exam':
                    # Support dual stream (JEE+NEET) and questions without specific target exam restriction
                    from master_data.models import TargetExam
                    te_obj = TargetExam.objects.filter(pk=val).first()
                    te_name = te_obj.name if te_obj else ''
                    if 'JEE' in te_name.upper() and 'NEET' in te_name.upper():
                        dual_ids = list(TargetExam.objects.filter(
                            Q(name__icontains='NEET') | Q(name__icontains='JEE')
                        ).values_list('pk', flat=True))
                        queryset = queryset.filter(Q(target_exam__id__in=dual_ids) | Q(target_exam__id=val) | Q(target_exam__isnull=True))
                    else:
                        queryset = queryset.filter(Q(target_exam__id=val) | Q(target_exam__isnull=True))
                else:
                    queryset = queryset.filter(**{field: val})

        # Difficulty level filter (direct CharField, not a FK)
        difficulty = self.request.query_params.get('difficulty_level')
        if difficulty:
            queryset = queryset.filter(difficulty_level=difficulty)

        return queryset.order_by('-created_at')

    def get_object(self):
        """
        Override get_object to explicitly handle ObjectId conversion which Djongo sometimes misses in ViewSets.
        """
        queryset = self.filter_queryset(self.get_queryset())
        lookup_url_kwarg = self.lookup_url_kwarg or self.lookup_field
        pk = self.kwargs.get(lookup_url_kwarg)

        if pk:
            try:
                # Try converting to ObjectId
                if ObjectId.is_valid(pk):
                    obj = queryset.get(pk=ObjectId(pk))
                    self.check_object_permissions(self.request, obj)
                    return obj
            except (Question.DoesNotExist, Exception):
                pass
        
        # Fallback to default behavior (which might raise 404)
        return super().get_object()

    @action(detail=False, methods=['get'], url_path='chapters-with-questions')
    def chapters_with_questions(self, request):
        """
        Returns distinct chapter IDs that have at least one question.
        Accepts optional ?subject=<id> to scope results to a subject.
        Response: [{"id": <chapter_id>, "name": <chapter_name>}, ...]

        NOTE: We materialize chapter_ids into a Python list before the second
        query to avoid Djongo's inability to handle IN (SELECT ...) subqueries.








































        """
        from master_data.models import Chapter

        qs = Question.objects.filter(chapter__isnull=False)

        subject_id = request.query_params.get('subject')
        class_level = request.query_params.get('class_level')
        target_exam = request.query_params.get('target_exam')
        exam_type_name = request.query_params.get('exam_type_name')

        if subject_id:
            qs = qs.filter(subject__id=subject_id)
        if class_level:
            qs = qs.filter(Q(class_level=class_level) | Q(class_level__isnull=True))
        if target_exam:
            from master_data.models import TargetExam
            te_obj = TargetExam.objects.filter(pk=target_exam).first()
            te_name = te_obj.name if te_obj else ''
            if 'JEE' in te_name.upper() and 'NEET' in te_name.upper():
                dual_ids = list(TargetExam.objects.filter(
                    Q(name__icontains='NEET') | Q(name__icontains='JEE')
                ).values_list('pk', flat=True))
                qs = qs.filter(Q(target_exam__id__in=dual_ids) | Q(target_exam__id=target_exam) | Q(target_exam__isnull=True))
            else:
                qs = qs.filter(Q(target_exam__id=target_exam) | Q(target_exam__isnull=True))
        if exam_type_name:
            qs = qs.filter(exam_type__name__iexact=exam_type_name)

        # ── Step 1: pull IDs into Python memory (avoids Djongo subquery bug) ──
        chapter_ids = list(qs.values_list('chapter_id', flat=True).distinct())

        if not chapter_ids:
            return Response([])

        # ── Step 2: fetch Chapter objects using the plain list ─────────────────
        chapters = (
            Chapter.objects
            .filter(pk__in=chapter_ids)
            .values('id', 'name')
            .order_by('name')
        )
        return Response(list(chapters))

    @action(detail=False, methods=['get'])
    def stats(self, request):

        from django.core.cache import cache
        force_refresh = request.query_params.get('refresh', 'false').lower() == 'true'
        cache_key = "dashboard_question_stats_v1"
        
        if not force_refresh:
            cached = cache.get(cache_key)
            if cached:
                return Response(cached)

        total = Question.objects.count()
        
        # This Month
        now = timezone.now()
        first_day_of_month = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        this_month_count = Question.objects.filter(created_at__gte=first_day_of_month).count()
        
        # Last Batch (Last created question time)
        last_question = Question.objects.order_by('-created_at').only('created_at').first()
        if last_question:
            diff = now - last_question.created_at
            if diff.days > 0:
                last_batch = f"{diff.days} days ago"
            elif diff.seconds > 3600:
                last_batch = f"{diff.seconds // 3600} hours ago"
            elif diff.seconds > 60:
                last_batch = f"{diff.seconds // 60} mins ago"
            else:
                last_batch = "Just now"
        else:
            last_batch = "No data"
            
        data = {
            "total": total,
            "thisMonth": this_month_count,
            "lastBatch": last_batch
        }
        cache.set(cache_key, data, 3600) # 1 hour cache
        return Response(data)

    @action(detail=True, methods=['post'])
    def mark_wrong(self, request, pk=None):
        question = self.get_object()
        question.is_wrong = not question.is_wrong
        question.save(update_fields=['is_wrong'])
        self._clear_global_caches()
        return Response({
            'status': 'marked as wrong',
            'is_wrong': question.is_wrong
        })

    @action(detail=False, methods=['post'], url_path='bulk-delete')
    def bulk_delete(self, request):
        ids = request.data.get('ids', [])
        if not ids:
            return Response({"error": "No IDs provided"}, status=400)
        
        object_ids = []
        for id_str in ids:
            if ObjectId.is_valid(id_str):
                object_ids.append(ObjectId(id_str))
            else:
                try:
                    object_ids.append(int(id_str))
                except: pass
        
        deleted_count, _ = Question.objects.filter(pk__in=object_ids).delete()
        self._clear_global_caches()
        return Response({"message": f"Successfully deleted {deleted_count} questions"})

    @action(detail=False, methods=['post'], url_path='bulk-update')
    def bulk_update(self, request):
        ids = request.data.get('ids', [])
        updates = request.data.get('updates', {})
        
        if not ids or not updates:
            return Response({"error": "No IDs or updates provided"}, status=400)
            
        object_ids = []
        for id_str in ids:
            if ObjectId.is_valid(id_str):
                object_ids.append(ObjectId(id_str))
            else:
                try:
                    object_ids.append(int(id_str))
                except: pass
        
        allowed_fields = ['difficulty_level', 'subject', 'chapter', 'topic', 'class_level', 'exam_type', 'target_exam', 'test_name', 'is_wrong', 'solve_time']
        clean_updates = {k: v for k, v in updates.items() if k in allowed_fields and v != ''}
        
        if not clean_updates:
            return Response({"error": "No valid fields to update"}, status=400)

        try:
            final_updates = {}
            for k, v in clean_updates.items():
                if k in ['subject', 'chapter', 'topic', 'class_level', 'exam_type', 'target_exam', 'test_name']:
                    final_updates[f"{k}_id"] = ObjectId(v) if ObjectId.is_valid(v) else v
                    plural_key = 'class_levels' if k == 'class_level' else f"{k}s"
                    final_updates[plural_key] = [str(v)]
                elif k == 'difficulty_level':
                    final_updates['difficulty_level'] = str(v)
                    final_updates['difficulty_levels'] = [str(v)]
                elif k == 'is_wrong':
                    final_updates[k] = v.lower() == 'true' if isinstance(v, str) else bool(v)
                elif k == 'solve_time':
                    try:
                        final_updates[k] = int(v)
                    except ValueError:
                        final_updates[k] = v
                else:
                    final_updates[k] = v
                    
            updated_count = Question.objects.filter(pk__in=object_ids).update(**final_updates)
            self._clear_global_caches()
            return Response({"message": f"Successfully updated {updated_count} questions"})
        except Exception as e:
            return Response({"error": str(e)}, status=500)

    @action(detail=False, methods=['post'], url_path='bulk-upload')
    def bulk_upload(self, request):
        file_obj = request.FILES.get('file')
        if not file_obj:
            return Response({"error": "No file provided"}, status=status.HTTP_400_BAD_REQUEST)
        
        try:
            decoded_file = file_obj.read().decode('utf-8')
            io_string = io.StringIO(decoded_file)
            reader = csv.reader(io_string)
            headers = next(reader) # skip headers
            
            created_count = 0
            errors = []
            
            for row_idx, row in enumerate(reader, start=2):
                try:
                    if not row or len(row) < 18:
                        if any(row):
                            errors.append(f"Row {row_idx}: Incomplete data (expected at least 18 columns)")
                        continue
                        
                    class_name = row[1].strip()
                    subject_name = row[2].strip()
                    topic_name = row[3].strip()
                    exam_type_name = row[4].strip()
                    target_exam_name = row[5].strip()
                    q_type = row[6].strip()
                    level = row[7].strip()
                    has_calc = row[8].strip().lower() == 'yes'
                    is_numeric = row[9].strip().lower() == 'yes'
                    question_text = row[10].strip()
                    image_url_1 = row[11].strip() if len(row) > 11 else ""
                    image_url_2 = row[12].strip() if len(row) > 12 else ""
                    
                    ans1 = row[13].strip()
                    ans2 = row[14].strip()
                    ans3 = row[15].strip()
                    ans4 = row[16].strip()
                    correct_ans = row[17].strip()
                    
                    if not subject_name or not topic_name or not q_type or not question_text:
                        errors.append(f"Row {row_idx}: Missing required fields (Subject, Topic, Type, or Question)")
                        continue

                    class_level = ClassLevel.objects.filter(name__iexact=class_name).first() if class_name else None
                    subject = Subject.objects.filter(name__iexact=subject_name).first() if subject_name else None
                    topic = Topic.objects.filter(name__iexact=topic_name).first() if topic_name else None
                    exam_type = ExamType.objects.filter(name__iexact=exam_type_name).first() if exam_type_name else None
                    target_exam = TargetExam.objects.filter(name__iexact=target_exam_name).first() if target_exam_name else None
                    
                    options = []
                    if q_type in ['SINGLE_CHOICE', 'MULTI_CHOICE']:
                        ans_list = [ans1, ans2, ans3, ans4]
                        for i, ans in enumerate(ans_list, 1):
                            if ans:
                                label = chr(64 + i)
                                is_correct = False
                                if q_type == 'SINGLE_CHOICE':
                                    is_correct = (correct_ans.upper() == label)
                                elif q_type == 'MULTI_CHOICE':
                                    is_correct = label in correct_ans.upper()
                                
                                options.append({
                                    "id": i,
                                    "content": ans,
                                    "isCorrect": is_correct
                                })
                    
                    q_obj = Question(
                        class_level=class_level,
                        subject=subject,
                        topic=topic,
                        exam_type=exam_type,
                        target_exam=target_exam,
                        question_type=q_type,
                        difficulty_level=level if level else '1',
                        content=question_text,
                        image_1=image_url_1,
                        image_2=image_url_2,
                        question_options=options,
                        has_calculator=has_calc,
                        use_numeric_options=is_numeric
                    )
                    
                    if q_type in ['NUMERICAL', 'INTEGER_TYPE'] and correct_ans:
                        try:
                            if '-' in correct_ans:
                                start, end = correct_ans.split('-')
                                q_obj.answer_from = float(start)
                                q_obj.answer_to = float(end)
                            else:
                                val = float(correct_ans)
                                q_obj.answer_from = val
                                q_obj.answer_to = val
                        except ValueError:
                            pass
                            
                    q_obj.save()
                    created_count += 1
                    
                except Exception as e:
                    errors.append(f"Row {row_idx}: {str(e)}")
            
            self._clear_global_caches()
            return Response({
                "message": f"Successfully imported {created_count} questions",
                "errors": errors
            }, status=status.HTTP_201_CREATED if created_count > 0 else status.HTTP_200_OK)
        except Exception as e:
            return Response({"error": f"Failed to process file: {str(e)}"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    def _clear_global_caches(self):
        from django.core.cache import cache
        from django.utils import timezone
        cache.delete("dashboard_question_stats_v1")
        cache.delete("dashboard_section_stats_v1")
        cache.delete("question_bank_all_v1")
        try:
            cache.incr("question_bank_page_ver_v1")
        except Exception:
            v = cache.get("question_bank_page_ver_v1", 1)
            cache.set("question_bank_page_ver_v1", v + 1, 86400 * 30)
        cache.set("global_test_update_v1", timezone.now().timestamp(), 86400 * 30)

    def _sync_single_and_multi_fields(self, instance):
        updated = False
        # Sync class_level <-> class_levels
        if instance.class_levels and not instance.class_level_id:
            try:
                from master_data.models import ClassLevel
                first_id = instance.class_levels[0]
                instance.class_level = ClassLevel.objects.filter(pk=first_id).first()
                updated = True
            except: pass
        elif instance.class_level_id and not instance.class_levels:
            instance.class_levels = [str(instance.class_level_id)]
            updated = True

        # Sync subject <-> subjects
        if instance.subjects and not instance.subject_id:
            try:
                from master_data.models import Subject
                first_id = instance.subjects[0]
                instance.subject = Subject.objects.filter(pk=first_id).first()
                updated = True
            except: pass
        elif instance.subject_id and not instance.subjects:
            instance.subjects = [str(instance.subject_id)]
            updated = True

        # Sync chapter <-> chapters
        if instance.chapters and not instance.chapter_id:
            try:
                from master_data.models import Chapter
                first_id = instance.chapters[0]
                instance.chapter = Chapter.objects.filter(pk=first_id).first()
                updated = True
            except: pass
        elif instance.chapter_id and not instance.chapters:
            instance.chapters = [str(instance.chapter_id)]
            updated = True

        # Sync topic <-> topics
        if instance.topics and not instance.topic_id:
            try:
                from master_data.models import Topic
                first_id = instance.topics[0]
                instance.topic = Topic.objects.filter(pk=first_id).first()
                updated = True
            except: pass
        elif instance.topic_id and not instance.topics:
            instance.topics = [str(instance.topic_id)]
            updated = True

        # Sync exam_type <-> exam_types
        if instance.exam_types and not instance.exam_type_id:
            try:
                from master_data.models import ExamType
                first_id = instance.exam_types[0]
                instance.exam_type = ExamType.objects.filter(pk=first_id).first()
                updated = True
            except: pass
        elif instance.exam_type_id and not instance.exam_types:
            instance.exam_types = [str(instance.exam_type_id)]
            updated = True

        # Sync target_exam <-> target_exams
        if instance.target_exams and not instance.target_exam_id:
            try:
                from master_data.models import TargetExam
                first_id = instance.target_exams[0]
                instance.target_exam = TargetExam.objects.filter(pk=first_id).first()
                updated = True
            except: pass
        elif instance.target_exam_id and not instance.target_exams:
            instance.target_exams = [str(instance.target_exam_id)]
            updated = True

        # Sync test_name <-> test_names
        if instance.test_names and not instance.test_name_id:
            try:
                from master_data.models import ExamDetail
                first_id = instance.test_names[0]
                instance.test_name = ExamDetail.objects.filter(pk=first_id).first()
                updated = True
            except: pass
        elif instance.test_name_id and not instance.test_names:
            instance.test_names = [str(instance.test_name_id)]
            updated = True

        # Sync difficulty_level <-> difficulty_levels
        if instance.difficulty_levels and not instance.difficulty_level:
            instance.difficulty_level = str(instance.difficulty_levels[0])
            updated = True
        elif instance.difficulty_level and not instance.difficulty_levels:
            instance.difficulty_levels = [str(instance.difficulty_level)]
            updated = True

        if updated:
            instance.save()

    @staticmethod
    def _normalize_fk_id(val):
        if val is None or isinstance(val, bool):
            return None
        if isinstance(val, int):
            return val
        s = str(val).strip()
        if not s or s.lower() in ('null', 'none', '__null__'):
            return None
        if s.isdigit():
            return int(s)
        if ObjectId.is_valid(s):
            return ObjectId(s)
        return s

    @classmethod
    def _prepare_mongo_question_fields(cls, data, partial=False, now=None):
        now = now or timezone.now()
        fields = {'updated_at': now}
        if not partial:
            fields['created_at'] = now

        def _clean_list(raw):
            parsed = cls._parse_json_field(raw, []) if isinstance(raw, str) else (list(raw) if isinstance(raw, (list, tuple)) else [])
            cleaned = []
            for item in parsed:
                if item is None:
                    continue
                if isinstance(item, str) and item.strip().lower() in ('', 'null', 'none', '__null__'):
                    continue
                cleaned.append(item)
            return cleaned

        fk_pairs = [
            ('class_level', 'class_level_id', 'class_levels'),
            ('subject', 'subject_id', 'subjects'),
            ('chapter', 'chapter_id', 'chapters'),
            ('topic', 'topic_id', 'topics'),
            ('exam_type', 'exam_type_id', 'exam_types'),
            ('target_exam', 'target_exam_id', 'target_exams'),
            ('test_name', 'test_name_id', 'test_names'),
        ]

        for single_key, db_col, multi_key in fk_pairs:
            if not partial or single_key in data or multi_key in data:
                single_val = cls._normalize_fk_id(data.get(single_key))
                multi_list = _clean_list(data.get(multi_key)) if multi_key in data else []
                if multi_list and single_val is None:
                    single_val = cls._normalize_fk_id(multi_list[0])
                elif single_val is not None and not multi_list:
                    multi_list = [single_val if isinstance(single_val, int) else str(single_val)]
                fields[db_col] = single_val
                fields[multi_key] = json.dumps(multi_list)

        if not partial or 'difficulty_level' in data or 'difficulty_levels' in data:
            diff_val = data.get('difficulty_level')
            diff_list = [str(x) for x in _clean_list(data.get('difficulty_levels'))] if 'difficulty_levels' in data else []
            if diff_list and not diff_val:
                diff_val = str(diff_list[0])
            elif diff_val and not diff_list:
                diff_list = [str(diff_val)]
            if not partial and not diff_val:
                diff_val = '1'
            if diff_val is not None:
                fields['difficulty_level'] = str(diff_val)
            fields['difficulty_levels'] = json.dumps(diff_list)

        if not partial or 'question_type' in data:
            fields['question_type'] = data.get('question_type') or 'SINGLE_CHOICE'

        if not partial or 'solve_time' in data:
            raw_st = data.get('solve_time', 60)
            try:
                fields['solve_time'] = int(raw_st) if raw_st not in (None, '') else 60
            except (TypeError, ValueError):
                fields['solve_time'] = 60

        for text_key, default_val in (('content', ''), ('solution', ''), ('image_1', None), ('image_2', None)):
            if not partial or text_key in data:
                val = data.get(text_key, default_val)
                fields[text_key] = default_val if val is None else val

        if not partial or 'question_options' in data:
            opts = data.get('question_options', [])
            if isinstance(opts, str):
                opts = cls._parse_json_field(opts, [])
            fields['question_options'] = json.dumps(opts if isinstance(opts, list) else [])

        for num_key in ('answer_from', 'answer_to'):
            if not partial or num_key in data:
                val = data.get(num_key)
                if val in (None, ''):
                    fields[num_key] = None
                else:
                    try:
                        fields[num_key] = float(val)
                    except (TypeError, ValueError):
                        fields[num_key] = None

        for bool_key in ('has_calculator', 'use_numeric_options', 'is_wrong'):
            if not partial or bool_key in data:
                val = data.get(bool_key, False)
                fields[bool_key] = (val.lower() == 'true') if isinstance(val, str) else bool(val)

        return fields

    def create(self, request, *args, **kwargs):
        from api.db_utils import get_db
        db = get_db()
        if db is None:
            return super().create(request, *args, **kwargs)

        col = db['questions_question']
        if isinstance(request.data, list):
            if not request.data:
                return Response([], status=status.HTTP_201_CREATED)
            base_now = timezone.now()
            docs = []
            for idx, item in enumerate(request.data):
                doc = {'_id': ObjectId()}
                # Increment by 1ms per item so MongoDB Date precision preserves exact upload order
                item_now = base_now + timedelta(milliseconds=idx)
                doc.update(self._prepare_mongo_question_fields(item, partial=False, now=item_now))
                docs.append(doc)
            col.insert_many(docs)
            self._clear_global_caches()
            return Response([self._serialize_mongo_question(d) for d in docs], status=status.HTTP_201_CREATED)

        doc = {'_id': ObjectId()}
        doc.update(self._prepare_mongo_question_fields(request.data, partial=False))
        col.insert_one(doc)
        self._clear_global_caches()
        return Response(self._serialize_mongo_question(doc), status=status.HTTP_201_CREATED)

    def update(self, request, *args, **kwargs):
        from pymongo import ReturnDocument
        from api.db_utils import get_db

        partial = kwargs.pop('partial', False)
        db = get_db()
        if db is None:
            kwargs['partial'] = partial
            return super().update(request, *args, **kwargs)

        lookup_url_kwarg = self.lookup_url_kwarg or self.lookup_field
        pk = self.kwargs.get(lookup_url_kwarg)
        if not pk:
            return Response({'detail': 'Not found.'}, status=status.HTTP_404_NOT_FOUND)

        if ObjectId.is_valid(str(pk)):
            oid = ObjectId(str(pk))
        elif str(pk).isdigit():
            oid = int(pk)
        else:
            oid = pk

        update_fields = self._prepare_mongo_question_fields(request.data, partial=partial)
        updated_doc = db['questions_question'].find_one_and_update(
            {'_id': oid},
            {'$set': update_fields},
            return_document=ReturnDocument.AFTER,
        )
        if updated_doc is None:
            return Response({'detail': 'Not found.'}, status=status.HTTP_404_NOT_FOUND)

        self._clear_global_caches()
        return Response(self._serialize_mongo_question(updated_doc), status=status.HTTP_200_OK)

    def perform_create(self, serializer):
        instance = serializer.save()
        self._sync_single_and_multi_fields(instance)
        self._clear_global_caches()

    def perform_update(self, serializer):
        instance = serializer.save()
        self._sync_single_and_multi_fields(instance)
        self._clear_global_caches()

    def perform_destroy(self, instance):
        instance.delete()
        self._clear_global_caches()

class ExtractAIView(APIView):
    parser_classes = (MultiPartParser, FormParser)
    permission_classes = [permissions.IsAuthenticated]

    def _load_images_and_text_from_file(self, file_obj):
        file_bytes = file_obj.read()
        filename = file_obj.name.lower() if file_obj.name else ''
        images = []
        extracted_text = ""
        
        if filename.endswith('.pdf') or file_obj.content_type == 'application/pdf':
            doc = fitz.open(stream=file_bytes, filetype="pdf")
            for page_num in range(len(doc)):
                page = doc.load_page(page_num)
                page_text = page.get_text()
                if page_text:
                    extracted_text += f"\n--- Page {page_num + 1} ---\n" + page_text
                pix = page.get_pixmap(dpi=150)
                img_bytes = pix.tobytes("png")
                images.append(PIL.Image.open(io.BytesIO(img_bytes)))
            doc.close()
        else:
            images.append(PIL.Image.open(io.BytesIO(file_bytes)))
            
        return images, extracted_text

    def post(self, request, *args, **kwargs):
        try:
            question_file = request.FILES.get('question_file') or request.FILES.get('file')
            answer_file = request.FILES.get('answer_file')

            if not question_file:
                return Response({"status": "error", "message": "Question file is required"}, status=status.HTTP_400_BAD_REQUEST)

            api_key = os.getenv("GEMINI_API_KEY")
            if not api_key:
                return Response({"status": "error", "message": "GEMINI_API_KEY not configured"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

            genai.configure(api_key=api_key)
            primary_model_name = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")
            candidate_models = [primary_model_name, "gemini-2.0-flash", "gemini-1.5-pro", "gemini-1.5-flash", "gemini-2.5-flash", "gemini-pro-latest"]
            candidate_models = list(dict.fromkeys([m for m in candidate_models if m]))
            # Deduplicate while preserving order
            try:
                question_images, _ = self._load_images_and_text_from_file(question_file)
            except Exception as e:
                return Response({"status": "error", "message": f"Failed to parse question file: {str(e)}"}, status=status.HTTP_400_BAD_REQUEST)

            has_answer_file = bool(answer_file)
            answer_images = []
            answer_text = ""
            if has_answer_file:
                try:
                    answer_images, answer_text = self._load_images_and_text_from_file(answer_file)
                except Exception as e:
                    return Response({"status": "error", "message": f"Failed to parse answer file: {str(e)}"}, status=status.HTTP_400_BAD_REQUEST)

            all_questions = []
            raw_texts = []

            answer_prompt_section = ""
            if has_answer_file:
                text_part = f"""
            --- ATTACHED ANSWER KEY / SOLUTION DOCUMENT TEXT ---
            {answer_text.strip()[:100000]}
            --- END OF ANSWER KEY DOCUMENT TEXT ---
            """ if answer_text.strip() else ""

                answer_prompt_section = f"""
            {text_part}
            MANDATORY ANSWER KEY & SOLUTION EXTRACTION INSTRUCTIONS:
            An Answer Key / Solution document is provided (via text above and/or attached answer images).
            For EVERY question extracted from the Question Paper:
            1. Locate its corresponding question number (e.g. Question 45, (45), 45.) in the Answer Key / Solution document.
            2. Set "correctAnswer" strictly matching the answer key for that question number (e.g. "A", "B", "C", "D", "1", "2", "3", "4", or numeric answer).
            3. Extract the COMPLETE, EXACT explanation / rationale / step-by-step solution from the Answer Key document directly into the "solution" field:
               - YOU MUST FAITHFULLY EXTRACT the exact wording, biological/scientific/mathematical explanations, reasons, and derivations given in the answer key.
               - DO NOT summarize, DO NOT shorten, and DO NOT rewrite or replace the provided explanation with your own generated words.
               - DO NOT hallucinate or invent your own solution when an explanation exists in the answer key document.
               - Convert any inline mathematical formulas, variables, subscripts, or chemical equations to proper LaTeX notation ($...$ for inline, $$...$$ for block math).
            4. ONLY if the answer key gives just the option letter without any explanation text, should you provide a clear, accurate step-by-step solution in the "solution" field.
            """
            else:
                answer_prompt_section = """
            Extract the correct answer if visible or indicated in the question document. If not explicitly given, solve the question accurately, specify the correct answer ("A", "B", "C", "D", etc.), and provide a clear step-by-step solution in the "solution" field.
            If the question document contains explanations or solutions (e.g. at the bottom of the question or end of the document), extract that exact explanation verbatim.
            """

            prompt = f"""
            You are an AI assistant parsing exam questions.
            Look at the uploaded Question Paper image(s). It may contain one or MORE multiple-choice or subjective questions.
            Extract EVERY question text, its options, its correct answer, and its solution.
            
            {answer_prompt_section}
            
            CRITICAL FORMATTING RULES:
            1. FAITHFUL EXTRACTION: When extracting questions, options, and solutions, preserve the complete original text and all explanation details. DO NOT truncate, condense, or omit explanation sentences.
            2. For ANY mathematical equations, formulas, fractions, subscripts, superscripts, or special symbols, you MUST format them using standard LaTeX mathematical notation wrapped in $ for inline math (e.g., $x^2 + y^2 = r^2$) or $$ for block math.
            3. BECAUSE you are returning JSON, you MUST double-escape all backslashes in your LaTeX so the JSON is valid. For example, you must output "\\\\frac{{n-1}}{{a_1a_{{n+1}}}}" instead of "\\frac{{n-1}}{{a_1a_{{n+1}}}}". Do NOT output raw plain text formulas.
            4. If a question contains a diagram, chart, or icon, you must provide its bounding box coordinates in the format [ymin, xmin, ymax, xmax] relative to the question image.
               The coordinates MUST be integers between 0 and 1000, representing the relative position in the question image.
               If there is no diagram for a question, set "diagramBox" to null.
            
            Return ONLY a valid JSON ARRAY of objects in this exact structure without markdown formatting or code blocks:
            [
              {{
                "question": "Question text here with $math$...",
                "options": ["$Option A$", "Option B", "Option C", "Option D"],
                "correctAnswer": "A",
                "solution": "Exact step-by-step explanation with $$math$$ here...",
                "diagramBox": [200, 100, 400, 300]
              }}
            ]
            """

            for idx, q_image in enumerate(question_images):
                image_width, image_height = q_image.size
                raw_text = ""
                try:
                    inputs = [prompt, q_image]
                    # Pass answer images as additional context if answer file was provided
                    if has_answer_file and len(answer_images) > 0:
                        inputs.extend(answer_images[:15])

                    response = None
                    last_gen_error = None
                    for m_name in candidate_models:
                        try:
                            model = genai.GenerativeModel(
                                m_name,
                                generation_config=genai.GenerationConfig(
                                    response_mime_type="application/json",
                                    temperature=0.1
                                )
                            )
                            response = model.generate_content(inputs)
                            if response and response.text:
                                break
                        except Exception as m_err:
                            last_gen_error = m_err
                            continue

                    if not response or not response.text:
                        raise last_gen_error or Exception("No response received from Gemini AI models.")

                    raw_text = response.text.strip()
                    raw_texts.append(f"--- PAGE {idx + 1} ---\n{raw_text}")
                    
                    if raw_text.startswith("```json"):
                        raw_text = raw_text.replace("```json", "", 1).replace("```", "")
                    elif raw_text.startswith("```"):
                        raw_text = raw_text.replace("```", "", 1).replace("```", "")
                        
                    import re
                    # Add missing comma between string values and the next key
                    raw_text = re.sub(r'("\s*)\n\s*(?="[a-zA-Z0-9_]+"\s*:)', r'\1,\n', raw_text)
                    # Add missing comma between null/numbers/booleans and the next key
                    raw_text = re.sub(r'(null|true|false|\d+)\s*\n\s*(?="[a-zA-Z0-9_]+"\s*:)', r'\1,\n', raw_text)
                    # Add missing comma between closing brackets and the next key
                    raw_text = re.sub(r'([\]}])\s*\n\s*(?="[a-zA-Z0-9_]+"\s*:)', r'\1,\n', raw_text)
                    # Add missing comma between objects in array
                    raw_text = re.sub(r'}\s*\n\s*\{', '},\n{', raw_text)
                    
                    questions = json.loads(raw_text.strip())
                    
                    for q in questions:
                        box = q.get("diagramBox")
                        if box and isinstance(box, list) and len(box) == 4:
                            ymin, xmin, ymax, xmax = box
                            left = (xmin / 1000.0) * image_width
                            top = (ymin / 1000.0) * image_height
                            right = (xmax / 1000.0) * image_width
                            bottom = (ymax / 1000.0) * image_height
                            
                            padding = 40
                            left = max(0, left - padding)
                            top = max(0, top - padding)
                            right = min(image_width, right + padding)
                            bottom = min(image_height, bottom + padding)
                            
                            cropped_img = q_image.crop((left, top, right, bottom))
                            img_io = io.BytesIO()
                            cropped_img.save(img_io, format='PNG')
                            img_io.seek(0)
                            
                            unique_filename = f"diagram_{uuid.uuid4().hex[:8]}.png"
                            q_image_obj = QuestionImage.objects.create(image=ContentFile(img_io.read(), name=unique_filename))
                            
                            # Use build_absolute_uri to provide full path to frontend
                            q["diagramUrl"] = request.build_absolute_uri(q_image_obj.image.url)
                        
                        if "diagramBox" in q:
                            del q["diagramBox"]

                    all_questions.extend(questions)
                    
                except Exception as e:
                    import traceback
                    tb = traceback.format_exc()
                    with open("extract_error.log", "w") as f:
                        f.write(f"Error on page {idx+1}:\n{str(e)}\n\n{tb}\n\nRAW TEXT:\n{raw_text}")
                    return Response({"status": "error", "message": f"Error on page {idx + 1}: {str(e)}", "traceback": tb}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

            return Response({"status": "success", "data": all_questions})
        except Exception as e:
            import traceback
            tb = traceback.format_exc()
            with open("extract_error.log", "w") as f:
                f.write(f"Outer Exception:\n{str(e)}\n\n{tb}")
            return Response({"status": "error", "message": str(e), "traceback": tb}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


@method_decorator(csrf_exempt, name='dispatch')
class QuestionImageViewSet(viewsets.ModelViewSet):
    queryset = QuestionImage.objects.all()
    serializer_class = QuestionImageSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_object(self):
        """
        Override get_object to explicitly handle ObjectId conversion for QuestionImage.
        """
        queryset = self.filter_queryset(self.get_queryset())
        lookup_url_kwarg = self.lookup_url_kwarg or self.lookup_field
        pk = self.kwargs.get(lookup_url_kwarg)

        if pk:
            try:
                if ObjectId.is_valid(pk):
                    obj = queryset.get(pk=ObjectId(pk))
                    self.check_object_permissions(self.request, obj)
                    return obj
            except (QuestionImage.DoesNotExist, Exception):
                pass
        
        return super().get_object()

    def get_queryset(self):
        queryset = QuestionImage.objects.select_related(
            'class_level', 'subject', 'topic', 'exam_type', 'target_exam'
        ).all()
        class_id = self.request.query_params.get('class_level', None)
        subject_id = self.request.query_params.get('subject', None)
        topic_id = self.request.query_params.get('topic', None)

        if class_id:
            queryset = queryset.filter(class_level__id=class_id)
        if subject_id:
            queryset = queryset.filter(subject__id=subject_id)
        if topic_id:
            queryset = queryset.filter(topic__id=topic_id)
            
        return queryset.order_by('-created_at')
