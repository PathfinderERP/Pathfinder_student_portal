from rest_framework import viewsets, permissions, generics, status, response, views
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework_simplejwt.views import TokenObtainPairView
import logging

logger = logging.getLogger(__name__)

from .models import (
    UploadedFile, CustomUser, LoginLog, Grievance, StudyTask, Notice, 
    StudentPsychometricProfile, StudentStudyPlannerConfig, UserActivityLog, Doubt,
    ClassFeedback
)
from master_data.models import LibraryItem, Subject, Chapter, Topic
from django.db.models import Q
from .serializers import (
    UploadedFileSerializer, CustomTokenObtainPairSerializer, 
    UserSerializer, UserCreateSerializer, LoginLogSerializer,
    GrievanceSerializer, StudyTaskSerializer, NoticeSerializer,
    StudentPsychometricProfileSerializer, StudentStudyPlannerConfigSerializer,
    UserActivityLogSerializer, DoubtSerializer, ClassFeedbackSerializer
)

@api_view(['GET'])
@permission_classes([AllowAny])
def system_status(request):
    """Diagnose backend health and Cache/DB connectivity on AWS"""
    from django.core.cache import cache
    from django.conf import settings
    import os
    
    redis_url = os.getenv('REDIS_URL')
    cache_backend = cache.__class__.__name__
    
    # Test Redis connectivity
    redis_alive = False
    try:
        cache.set('health_check_ping', 'pong', timeout=10)
        redis_alive = (cache.get('health_check_ping') == 'pong')
    except Exception:
        pass
        
    print(f"📊 SYSTEM STATUS CHECK: Redis={redis_alive}, Backend={cache_backend}")
    return response.Response({
        "status": "online",
        "cache_backend": cache_backend,
        "redis_configured": bool(redis_url),
        "redis_alive": redis_alive,
        "database": "Atlas MongoDB (Direct)"
    })

class IsSuperAdmin(permissions.BasePermission):
    """
    Custom permission to only allow superadmins to create users.
    """
    def has_permission(self, request, view):
        return request.user and request.user.is_authenticated and getattr(request.user, 'user_type', None) == 'superadmin'

class CustomTokenObtainPairView(TokenObtainPairView):
    serializer_class = CustomTokenObtainPairSerializer

class LoginHistoryView(generics.ListAPIView):
    serializer_class = LoginLogSerializer
    permission_classes = [permissions.IsAuthenticated]

    def list(self, request, *args, **kwargs):
        from .db_utils import get_recent_logs_direct
        logs = get_recent_logs_direct(10)
        return response.Response(logs)

class ProfileView(generics.RetrieveUpdateAPIView):
    serializer_class = UserSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_object(self):
        return self.request.user

class RegisterView(generics.CreateAPIView):
    queryset = CustomUser.objects.all()
    serializer_class = UserCreateSerializer
    permission_classes = [IsSuperAdmin]
    
    def get_serializer_context(self):
        context = super().get_serializer_context()
        context['request'] = self.request
        return context

class UserViewSet(viewsets.ModelViewSet):
    queryset = CustomUser.objects.all()
    serializer_class = UserSerializer
    permission_classes = [permissions.IsAuthenticated]
    
    def get_queryset(self):
        queryset = super().get_queryset()
        user_types = self.request.query_params.get('user_types')
        user_type = self.request.query_params.get('user_type')
        if user_types:
            types_list = [t.strip() for t in user_types.split(',')]
            queryset = queryset.filter(user_type__in=types_list)
        elif user_type:
            queryset = queryset.filter(user_type=user_type)
        return queryset
        
    def get_object(self):
        """
        Override get_object to handle MongoDB ObjectId lookups properly with Djongo
        """
        from bson import ObjectId
        pk = self.kwargs.get('pk')
        try:
            # Try to get the user by _id (MongoDB ObjectId)
            return CustomUser.objects.get(_id=ObjectId(pk))
        except (CustomUser.DoesNotExist, Exception):
            # Fallback to default behavior
            return super().get_object()

    @action(detail=True, methods=['post'])
    def change_password(self, request, pk=None):
        user = self.get_object()
        password = request.data.get('password')
        if not password:
            return response.Response({'error': 'Password is required'}, status=400)
        user.set_password(password)
        user.save()
        return response.Response({'status': 'password set'})

class FileViewSet(viewsets.ModelViewSet):
    queryset = UploadedFile.objects.all()
    serializer_class = UploadedFileSerializer
    permission_classes = [permissions.IsAuthenticated]

class GrievanceViewSet(viewsets.ModelViewSet):
    queryset = Grievance.objects.all()
    serializer_class = GrievanceSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        # Minimal queryset needed for DRF routing — actual data served by list() override
        return Grievance.objects.all()

    def _format_doc(self, doc):
        """Convert a raw MongoDB document to a clean dict for JSON response."""
        def safe_str(val):
            return str(val) if val is not None else None

        date_val = doc.get('date')
        if date_val and hasattr(date_val, 'isoformat'):
            date_val = date_val.isoformat()
        
        # Fallback for centre info if missing in doc
        centre_code = doc.get('centre_code')
        # Fallback for centre and class info if missing in doc
        centre_code = doc.get('centre_code')
        centre_name = doc.get('centre_name')
        student_class = doc.get('student_class')
        
        if not centre_code or not centre_name or not student_class:
            try:
                from django.contrib.auth import get_user_model
                User = get_user_model()
                sid = doc.get('student_id')
                if sid:
                    from bson import ObjectId
                    # Normalize and try lookup
                    sid_norm = str(sid).lower().strip()
                    try:
                        # Djongo often requires actual ObjectId for pk lookups
                        user_obj = User.objects.filter(pk=ObjectId(sid_norm)).first()
                    except:
                        user_obj = None
                    
                    if not user_obj:
                        # Fallback for erp_student_id or admission_number
                        user_obj = User.objects.filter(erp_student_id=sid).first() or \
                                   User.objects.filter(admission_number=sid).first()
                    
                    if user_obj:
                        centre_code = centre_code or getattr(user_obj, 'centre_code', 'N/A')
                        centre_name = centre_name or getattr(user_obj, 'centre_name', 'N/A')
                        
                        # Combine all academic info for complete context
                        e_sec = getattr(user_obj, 'exam_section', '')
                        s_sec = getattr(user_obj, 'study_section', '')
                        c_lvl = getattr(user_obj.class_level, 'name', '') if user_obj.class_level else ''
                        t_exm = getattr(user_obj.target_exam, 'name', '') if user_obj.target_exam else ''
                        
                        # Clean up list-like strings if Djongo returned them as such
                        def clean_sec(s):
                            s = str(s).strip()
                            if s.startswith('[') and s.endswith(']'):
                                try:
                                    import ast
                                    parsed = ast.literal_eval(s)
                                    if isinstance(parsed, list): return ", ".join([str(x) for x in parsed if x])
                                except: pass
                            return s if s and s != '[]' else ''

                        sections = [clean_sec(s) for s in [c_lvl, t_exm, e_sec, s_sec] if clean_sec(s)]
                        student_class = student_class or (" - ".join(sections) if sections else 'N/A')
            except Exception as e:
                print(f"[GrievanceViewSet] Fallback lookup failed: {e}")

        return {
            'id':                   str(doc.get('_id')),
            'student_id':           str(doc.get('student_id') or ''),
            'student_name':         doc.get('student_name') or 'Student',
            'student_email':        getattr(user_obj, 'email', 'N/A') if 'user_obj' in locals() and user_obj else 'N/A',
            'admission_number':     getattr(user_obj, 'admission_number', 'N/A') if 'user_obj' in locals() and user_obj else 'N/A',
            'student_class':        student_class or 'N/A',
            'exam_tag':             getattr(user_obj.target_exam, 'name', 'N/A') if 'user_obj' in locals() and user_obj and user_obj.target_exam else 'N/A',
            'subject':              doc.get('subject') or 'General',
            'category':             doc.get('category') or 'Other',
            'description':          doc.get('description') or '',
            'priority':             doc.get('priority') or 'Medium',
            'status':               doc.get('status') or 'Pending',
            'date':                 date_val,
            'teacher_id':           safe_str(doc.get('teacher_id')),
            'teacher_name':         safe_str(doc.get('teacher_name')),
            'assign_date':          safe_str(doc.get('assign_date')),
            'solved_date':          safe_str(doc.get('solved_date')),
            'solution_description': doc.get('solution_description'),
            'centre_code':          safe_str(centre_code),
            'centre_name':          safe_str(centre_name),
        }

    def list(self, request, *args, **kwargs):
        """
        Bypass Djongo ORM completely for listing — use PyMongo directly.
        Djongo cannot read CharField values back from MongoDB reliably.
        """
        from .db_utils import get_db
        user = request.user
        user_type = getattr(user, 'user_type', '')
        db = get_db()

        if db is None:
            return response.Response([], status=200)

        try:
            collection = db['api_grievance']

            if user_type in ('admin', 'staff', 'superadmin'):
                docs = list(collection.find().sort('date', -1))
            else:
                student_id_str = str(user.pk)
                docs = list(collection.find({'student_id': student_id_str}).sort('date', -1))
                print(f"[GrievanceViewSet] PyMongo list: found {len(docs)} for student_id={student_id_str}")

            formatted = [self._format_doc(doc) for doc in docs]
            return response.Response(formatted)

        except Exception as e:
            print(f"[GrievanceViewSet] PyMongo list failed: {e}")
    def destroy(self, request, *args, **kwargs):
        """
        Block students from deleting grievances.
        """
        user = request.user
        user_type = getattr(user, 'user_type', '')
        
        if user_type == 'student':
            return response.Response(
                {"detail": "Once submitted, grievances cannot be deleted by students for administrative tracking purposes."},
                status=403
            )
        
        return super().destroy(request, *args, **kwargs)

    def perform_create(self, serializer):
        # Automatically set student info if they are a student
        extra_data = {}
        student_name = None
        student_id_str = None

        if self.request.user.user_type == 'student':
            student_name = f"{self.request.user.first_name} {self.request.user.last_name}".strip() if self.request.user.first_name else self.request.user.username
            student_id_str = str(self.request.user.pk)
            extra_data['student_name'] = student_name
            extra_data['student_id'] = student_id_str

            # Default status based on category if not provided
            if 'status' not in self.request.data:
                category = self.request.data.get('category', 'Academic')
                if category in ['Academic', 'Doubt Session']:
                    extra_data['status'] = 'Unassigned'
                else:
                    extra_data['status'] = 'Pending'
            
            # Fetch centre and class info from user
            extra_data['centre_code'] = self.request.user.centre_code
            extra_data['centre_name'] = self.request.user.centre_name
            
            # Combine all available academic info for permanent storage
            e_sec = getattr(self.request.user, 'exam_section', '')
            s_sec = getattr(self.request.user, 'study_section', '')
            c_lvl = getattr(self.request.user.class_level, 'name', '') if self.request.user.class_level else ''
            t_exm = getattr(self.request.user.target_exam, 'name', '') if self.request.user.target_exam else ''
            
            sections = [s for s in [c_lvl, t_exm, e_sec, s_sec] if s]
            extra_data['student_class'] = " - ".join(sections) if sections else 'N/A'

        instance = serializer.save(**extra_data)

        # Djongo silently drops ALL CharField/TextField values on save.
        # Patch the full document via PyMongo to write every field correctly.
        try:
            from .db_utils import get_db
            from datetime import datetime
            db = get_db()
            if db is not None:
                # Build the complete document payload from request + extra_data
                payload = {
                    'subject':      self.request.data.get('subject', ''),
                    'category':     self.request.data.get('category', 'Academic'),
                    'description':  self.request.data.get('description', ''),
                    'priority':     self.request.data.get('priority', 'Medium'),
                    'status':       extra_data.get('status', self.request.data.get('status', 'Pending')),
                    'centre_code':  extra_data.get('centre_code'),
                    'centre_name':  extra_data.get('centre_name'),
                    'student_class': extra_data.get('student_class'),
                }
                if student_id_str:
                    payload['student_id'] = student_id_str
                if student_name:
                    payload['student_name'] = student_name

                result = db['api_grievance'].update_one(
                    {'id': instance.pk},
                    {'$set': payload}
                )
                print(f"[GrievanceViewSet] PyMongo full patch on pk={instance.pk}, matched={result.matched_count}, fields={list(payload.keys())}")
        except Exception as e:
            print(f"[GrievanceViewSet] PyMongo patch failed: {e}")

    def partial_update(self, request, *args, **kwargs):
        """
        Handle partial update (e.g. replying or status changing) via PyMongo.
        """
        from .db_utils import get_db
        from bson import ObjectId
        from datetime import datetime

        pk = kwargs.get('pk')
        db = get_db()
        if db is not None:
            try:
                collection = db['api_grievance']
                target = None
                if ObjectId.is_valid(pk):
                    target = collection.find_one({'_id': ObjectId(pk)})
                if not target:
                    target = collection.find_one({'_id': str(pk)}) or collection.find_one({'id': pk})
                    if not target and str(pk).isdigit():
                        target = collection.find_one({'id': int(pk)})

                if target is None:
                    all_docs = list(collection.find())
                    target = next((d for d in all_docs if str(d.get('_id')) == str(pk) or str(d.get('id', '')) == str(pk)), None)

                if target is not None:
                    payload = {}
                    if 'status' in request.data:
                        payload['status'] = request.data['status']
                    if 'solution_description' in request.data:
                        payload['solution_description'] = request.data['solution_description']
                    if 'teacher_name' in request.data:
                        payload['teacher_name'] = request.data['teacher_name']
                    if 'teacher_id' in request.data:
                        payload['teacher_id'] = request.data['teacher_id']
                    if 'assign_date' in request.data:
                        payload['assign_date'] = request.data['assign_date']
                    if 'solved_date' in request.data:
                        payload['solved_date'] = request.data['solved_date']
                    elif request.data.get('status') == 'Resolved' and 'solved_date' not in payload:
                        payload['solved_date'] = datetime.utcnow().isoformat()
                    
                    for k, v in request.data.items():
                        if k not in payload and k != 'id':
                            payload[k] = v

                    collection.update_one({'_id': target['_id']}, {'$set': payload})
                    updated_doc = collection.find_one({'_id': target['_id']})
                    return response.Response(self._format_doc(updated_doc))
            except Exception as e:
                print(f"[GrievanceViewSet] PyMongo update failed: {e}")

        return super().partial_update(request, *args, **kwargs)

    def update(self, request, *args, **kwargs):
        return self.partial_update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        """
        Delete a grievance directly via PyMongo.
        Uses the same lookup strategy as list() — find by student_id, 
        match id in Python, then delete by MongoDB _id.
        """
        from .db_utils import get_db
        pk = kwargs.get('pk')           # string e.g. '84'
        user = request.user
        user_type = getattr(user, 'user_type', '')

        db = get_db()
        if db is not None:
            try:
                collection = db['api_grievance']

                if user_type in ('admin', 'staff', 'superadmin'):
                    # Admin: find all docs, match by id string comparison
                    all_docs = list(collection.find())
                    target = next(
                        (d for d in all_docs if str(d.get('id', '')) == str(pk)),
                        None
                    )
                else:
                    # Student: only search within their own docs (same as list())
                    student_id_str = str(user.pk)
                    student_docs = list(collection.find({'student_id': student_id_str}))
                    target = next(
                        (d for d in student_docs if str(d.get('id', '')) == str(pk)),
                        None
                    )
                    print(f"[GrievanceViewSet] Delete search: student has {len(student_docs)} docs, looking for id={pk!r}, found={target is not None}")

                if target is None:
                    return response.Response({'detail': 'Not found.'}, status=404)

                # Delete by MongoDB _id — always unique and reliable
                result = collection.delete_one({'_id': target['_id']})
                print(f"[GrievanceViewSet] Deleted pk={pk} by _id={target['_id']}, deleted_count={result.deleted_count}")

                # Cleanup ORM record (safe to fail)
                try:
                    Grievance.objects.get(pk=pk).delete()
                except Exception:
                    pass

                return response.Response(status=204)

            except Exception as e:
                print(f"[GrievanceViewSet] PyMongo delete failed: {e}")
                return response.Response({'detail': str(e)}, status=500)

        return super().destroy(request, *args, **kwargs)

class DoubtViewSet(viewsets.ModelViewSet):
    queryset = Doubt.objects.all()
    serializer_class = DoubtSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return Doubt.objects.all()

    @action(detail=False, methods=['get'])
    def unassigned_count(self, request):
        from .db_utils import get_db
        user = request.user
        user_type = getattr(user, 'user_type', '')
        if user_type not in ('admin', 'staff', 'superadmin'):
            return response.Response({'count': 0})
        
        db = get_db()
        if db is None:
            count = Doubt.objects.filter(status__in=['Unassigned', 'Pending']).count()
            return response.Response({'count': count})
        
        try:
            collection = db['api_doubt']
            count = collection.count_documents({'status': {'$in': ['Unassigned', 'Pending']}})
            return response.Response({'count': count})
        except Exception as e:
            print(f"[DoubtViewSet] count_documents failed: {e}")
            count = Doubt.objects.filter(status__in=['Unassigned', 'Pending']).count()
            return response.Response({'count': count})

    # Only fields the list view actually needs — keeps documents small over the wire
    _LIST_PROJECTION = {
        'id': 1, 'student_id': 1, 'student_name': 1, 'student_email': 1,
        'admission_number': 1, 'student_class': 1, 'exam_tag': 1,
        'subject': 1, 'chapter': 1, 'topic': 1, 'title': 1, 'description': 1,
        'status': 1, 'created_at': 1,
        'teacher_name': 1, 'teacher_id': 1, 'assign_date': 1,
        'teacher_reply': 1, 'resolved_at': 1,
        'image': 1, 'image2': 1, 'image3': 1, 'pdf': 1, 'voice_note': 1,
        'reply_image': 1, 'reply_image2': 1, 'reply_image3': 1,
        'reply_pdf': 1, 'reply_voice_note': 1,
        'centre_code': 1, 'centre_name': 1,
    }

    @staticmethod
    def _ensure_indexes(collection):
        """Create MongoDB indexes if they don't already exist. No-op if already present."""
        try:
            collection.create_index([('created_at', -1)], background=True)
            collection.create_index([('status', 1), ('created_at', -1)], background=True)
            collection.create_index([('student_id', 1), ('created_at', -1)], background=True)
            collection.create_index([('teacher_id', 1), ('created_at', -1)], background=True)
        except Exception as e:
            print(f"[DoubtViewSet] Index creation warning: {e}")

    def _build_user_lookup(self, docs):
        """
        Bulk-fetch every User referenced by the given docs in a SINGLE query,
        returning a dict keyed by every string form of the user pk.
        Eliminates the N+1 per-doubt DB query pattern.
        """
        from django.contrib.auth import get_user_model
        from bson import ObjectId as BsonObjectId

        User = get_user_model()
        student_ids = {str(doc.get('student_id', '')).strip() for doc in docs if doc.get('student_id')}
        if not student_ids:
            return {}

        oid_set, str_set = set(), set()
        for sid in student_ids:
            if len(sid) == 24:
                try:
                    oid_set.add(BsonObjectId(sid))
                    continue
                except Exception:
                    pass
            str_set.add(sid)

        from django.db.models import Q
        users = list(
            User.objects.filter(
                Q(pk__in=oid_set | str_set) |
                Q(username__in=str_set) |
                Q(erp_student_id__in=str_set) |
                Q(admission_number__in=str_set)
            ).select_related('class_level', 'target_exam')
        )

        lookup = {}
        for u in users:
            for key in [str(u.pk), u.username, u.erp_student_id, u.admission_number]:
                if key:
                    lookup[str(key).strip()] = u
        return lookup

    def _format_doc(self, doc, user_lookup=None):
        """Convert a raw MongoDB document to a clean dict for JSON response."""
        def safe_str(val, default=''):
            return str(val) if val is not None else default

        date_val = doc.get('created_at')
        if date_val and hasattr(date_val, 'isoformat'):
            date_val = date_val.isoformat()

        def get_full_url(path):
            if not path or str(path).strip() == '' or str(path) == 'None':
                return None
            path_str = str(path)
            if 'doubts/' in path_str:
                idx = path_str.find('doubts/')
                if idx != -1:
                    path_str = path_str[idx:]
            if path_str.startswith('http'):
                return path_str
            from django.conf import settings
            media_url = getattr(settings, 'MEDIA_URL', '/media/')
            s3_domain = getattr(settings, 'AWS_S3_CUSTOM_DOMAIN', None)
            if path_str.startswith(media_url):
                path_str = path_str[len(media_url):]
            if s3_domain:
                return f"https://{s3_domain}/{path_str.lstrip('/')}"
            req = self.request
            base_url = f"{req.scheme}://{req.get_host()}"
            return f"{base_url}{media_url}{path_str.lstrip('/')}"

        centre_code      = doc.get('centre_code')
        centre_name      = doc.get('centre_name')
        student_class    = doc.get('student_class')
        student_email    = doc.get('student_email')
        admission_number = doc.get('admission_number')
        exam_tag         = doc.get('exam_tag')

        # O(1) lookup from pre-built dict — no per-doc DB queries
        sid      = str(doc.get('student_id', '')).strip()
        user_obj = (user_lookup or {}).get(sid)

        if user_obj:
            centre_code      = centre_code      or getattr(user_obj, 'centre_code', None)
            centre_name      = centre_name      or getattr(user_obj, 'centre_name', None)
            student_email    = student_email    or getattr(user_obj, 'email', None)
            admission_number = admission_number or getattr(user_obj, 'admission_number', None)
            if not exam_tag or len(str(exam_tag)) == 24:
                try:
                    exam_tag = user_obj.target_exam.name if user_obj.target_exam else None
                except Exception:
                    pass
                exam_tag = exam_tag or getattr(user_obj, 'exam_tag_name', None) or 'N/A'
            if not student_class:
                try:
                    c_lvl = user_obj.class_level.name if user_obj.class_level else ''
                    t_exm = user_obj.target_exam.name if user_obj.target_exam else ''
                    student_class = f"{c_lvl} - {t_exm}".strip(' - ') or 'N/A'
                except Exception:
                    student_class = 'N/A'

        raw_status = doc.get('status', '')
        if raw_status == 'Pending':
            raw_status = 'Unassigned'
        elif raw_status == 'In Progress':
            raw_status = 'Assign'

        return {
            'id':               safe_str(doc.get('id')),
            'student_name':     safe_str(doc.get('student_name')),
            'student_id':       safe_str(doc.get('student_id')),
            'student_email':    student_email    or 'N/A',
            'admission_number': admission_number or 'N/A',
            'student_class':    student_class    or 'N/A',
            'exam_tag':         exam_tag         or 'N/A',
            'subject':          safe_str(doc.get('subject')),
            'chapter':          safe_str(doc.get('chapter')),
            'topic':            safe_str(doc.get('topic')),
            'title':            safe_str(doc.get('title')),
            'description':      safe_str(doc.get('description')),
            'image':            get_full_url(doc.get('image')),
            'image2':           get_full_url(doc.get('image2')),
            'image3':           get_full_url(doc.get('image3')),
            'pdf':              get_full_url(doc.get('pdf')),
            'voice_note':       get_full_url(doc.get('voice_note')),
            'status':           raw_status,
            'created_at':       date_val,
            'teacher_name':     safe_str(doc.get('teacher_name')),
            'teacher_id':       safe_str(doc.get('teacher_id')),
            'assign_date':      safe_str(doc.get('assign_date')),
            'teacher_reply':    safe_str(doc.get('teacher_reply')),
            'resolved_at':      safe_str(doc.get('resolved_at')),
            'reply_image':      get_full_url(doc.get('reply_image')),
            'reply_image2':     get_full_url(doc.get('reply_image2')),
            'reply_image3':     get_full_url(doc.get('reply_image3')),
            'reply_pdf':        get_full_url(doc.get('reply_pdf')),
            'reply_voice_note': get_full_url(doc.get('reply_voice_note')),
            'centre_code':      centre_code or 'N/A',
            'centre_name':      centre_name or 'N/A',
        }

    def list(self, request, *args, **kwargs):
        from .db_utils import get_db
        user      = request.user
        user_type = getattr(user, 'user_type', '')
        db        = get_db()

        if db is None:
            return response.Response([], status=200)

        try:
            collection = db['api_doubt']
            self._ensure_indexes(collection)

            # --- Build the MongoDB filter ---
            mongo_filter = {}

            # Optional status filter from query param (e.g. ?status=Unassigned)
            status_param = request.query_params.get('status', '').strip()
            if status_param:
                # Map frontend tab names → stored DB values
                status_map = {
                    'Unassigned': {'$in': ['Unassigned', 'Pending']},
                    'Assign':     {'$in': ['Assign', 'In Progress']},
                    'Resolved':   'Resolved',
                    'Rejected':   'Rejected',
                }
                mapped = status_map.get(status_param)
                if mapped:
                    mongo_filter['status'] = mapped

            if user_type in ('admin', 'staff', 'superadmin'):
                pass  # no extra filter — all doubts
            elif user_type == 'teacher':
                from django.core.cache import cache
                teachers_cache = cache.get('erp_all_teachers_v6') or []
                teacher_erp_id = None
                for t in teachers_cache:
                    if (t.get('email') and t.get('email').strip().lower() == user.email.strip().lower()) or \
                       (t.get('code') and t.get('code').strip().lower() == user.username.strip().lower()) or \
                       (t.get('code') and t.get('code').strip().lower() == getattr(user, 'employee_id', '').strip().lower()):
                        teacher_erp_id = t.get('id')
                        break

                t_name = f"{user.first_name} {user.last_name}".strip()
                or_queries = []
                if teacher_erp_id:
                    or_queries.append({'teacher_id': teacher_erp_id})
                if t_name:
                    or_queries.append({'teacher_name': {'$regex': f"^{t_name}$", '$options': 'i'}})
                if user.username:
                    or_queries.append({'teacher_name': {'$regex': f"^{user.username}$", '$options': 'i'}})

                if or_queries:
                    mongo_filter['$or'] = or_queries
                else:
                    mongo_filter['teacher_id'] = str(user.pk)
            else:
                mongo_filter['student_id'] = str(user.pk)

            # --- Single MongoDB query with projection ---
            docs = list(
                collection.find(mongo_filter, self._LIST_PROJECTION)
                          .sort('created_at', -1)
            )

            # --- Bulk-fetch all referenced users in ONE DB query ---
            user_lookup = self._build_user_lookup(docs)

            formatted = [self._format_doc(doc, user_lookup) for doc in docs]
            return response.Response(formatted)

        except Exception as e:
            print(f"[DoubtViewSet] PyMongo list failed: {e}")
            return response.Response([], status=200)

    def perform_create(self, serializer):
        student_name = f"{self.request.user.first_name} {self.request.user.last_name}".strip() if self.request.user.first_name else self.request.user.username
        student_id_str = str(self.request.user.pk)
        
        instance = serializer.save(
            student_name=student_name,
            student_id=student_id_str,
            status='Unassigned',
            centre_code=getattr(self.request.user, 'centre_code', ''),
            centre_name=getattr(self.request.user, 'centre_name', '')
        )

        # Djongo patch - Use instance data to be sure
        try:
            from .db_utils import get_db
            db = get_db()
            if db is not None:
                payload = {
                    'subject':      instance.subject,
                    'chapter':      instance.chapter,
                    'topic':        instance.topic,
                    'title':        instance.title,
                    'description':  instance.description,
                    'status':       'Unassigned',
                    'student_id':   student_id_str,
                    'student_name': student_name,
                    'centre_code':  getattr(self.request.user, 'centre_code', ''),
                    'centre_name':  getattr(self.request.user, 'centre_name', '')
                }
                
                for field in ['image', 'image2', 'image3', 'pdf', 'voice_note']:
                    val = getattr(instance, field, None)
                    if val:
                        try:
                            payload[field] = val.name
                        except:
                            payload[field] = str(val)

                db['api_doubt'].update_one(
                    {'id': instance.pk},
                    {'$set': payload}
                )
        except Exception as e:
            print(f"[DoubtViewSet] PyMongo patch failed: {e}")

    def _sync_to_mongo(self, instance):
        """Helper to ensure ORM updates are pushed to MongoDB PyMongo-style"""
        try:
            from .db_utils import get_db
            db = get_db()
            if db is not None:
                payload = {
                    'status':         instance.status,
                    'teacher_name':   instance.teacher_name,
                    'teacher_id':     instance.teacher_id,
                    'assign_date':    instance.assign_date.isoformat() if instance.assign_date and hasattr(instance.assign_date, 'isoformat') else instance.assign_date,
                    'teacher_reply':  instance.teacher_reply,
                    'resolved_at':    instance.resolved_at.isoformat() if instance.resolved_at and hasattr(instance.resolved_at, 'isoformat') else instance.resolved_at,
                }
                # Also include basic fields just in case they were edited
                for field in ['subject', 'chapter', 'topic', 'title', 'description']:
                    val = getattr(instance, field, None)
                    if val is not None:
                        payload[field] = val
                
                # Sync file URLs for student question attachments
                for field in ['image', 'image2', 'image3', 'pdf', 'voice_note',
                              'reply_image', 'reply_image2', 'reply_image3', 'reply_pdf', 'reply_voice_note']:
                    val = getattr(instance, field, None)
                    if val:
                        try:
                            payload[field] = val.name
                        except:
                            payload[field] = str(val)

                db['api_doubt'].update_one(
                    {'id': instance.pk},
                    {'$set': payload}
                )
        except Exception as e:
            print(f"[DoubtViewSet] Sync to Mongo failed: {e}")

    def perform_update(self, serializer):
        instance = serializer.save()
        self._sync_to_mongo(instance)

    def partial_update(self, request, *args, **kwargs):
        resp = super().partial_update(request, *args, **kwargs)
        # The super call triggers perform_update which calls our sync
        return resp

    def destroy(self, request, *args, **kwargs):
        from .db_utils import get_db
        pk = kwargs.get('pk')
        user = request.user
        user_type = getattr(user, 'user_type', '')

        db = get_db()
        if db is not None:
            try:
                collection = db['api_doubt']
                if user_type in ('admin', 'staff', 'superadmin'):
                    all_docs = list(collection.find())
                    target = next((d for d in all_docs if str(d.get('id', '')) == str(pk)), None)
                else:
                    student_id_str = str(user.pk)
                    student_docs = list(collection.find({'student_id': student_id_str}))
                    target = next((d for d in student_docs if str(d.get('id', '')) == str(pk)), None)

                if target:
                    collection.delete_one({'_id': target['_id']})
                    try:
                        Doubt.objects.get(pk=pk).delete()
                    except:
                        pass
                    return response.Response(status=204)
            except Exception as e:
                print(f"[DoubtViewSet] PyMongo delete failed: {e}")
        
        return super().destroy(request, *args, **kwargs)


class StudyTaskViewSet(viewsets.ModelViewSet):
    serializer_class = StudyTaskSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        # Only return tasks for the logged in user
        return StudyTask.objects.filter(user=self.request.user)

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)

class NoticeViewSet(viewsets.ModelViewSet):
    queryset = Notice.objects.all()
    serializer_class = NoticeSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        # Return all public notices AND private notices for this user
        # SIMPLIFICATION: usage of Q objects (OR) triggers RecursionError in some Djongo versions.
        # We will fetch potentially more data and filter in memory if needed, or just prioritize safety.
        try:
             # Try the standard OR query first
            from django.db.models import Q
            return Notice.objects.filter(Q(user__isnull=True) | Q(user=self.request.user))
        except Exception:
            # Fallback: just return all and let the serializer/frontend handle it, 
            # or return just user's notices to be safe.
            print("NoticeViewSet: Q-object query failed, falling back to simple filter")
            return Notice.objects.filter(user=self.request.user)

    def list(self, request, *args, **kwargs):
        # Check for upcoming tasks and generate notices
        try:
            if request.user.user_type == 'student':
                from datetime import datetime
                from django.utils import timezone
                
                now = timezone.now()
                # Use a simpler query to avoid Djongo recursion issues
                # Fetch tasks by date and user first
                date_tasks = StudyTask.objects.filter(
                    user=request.user,
                    date=now.date()
                )
                
                # In-memory filtering (safe from Djongo parser bugs)
                upcoming_tasks = [t for t in date_tasks if not t.completed]
                
                for task in upcoming_tasks:
                    # Combine date and time to compare
                    task_dt = datetime.combine(task.date, task.time)
                    if timezone.is_aware(now):
                        try:
                            # Try to make it timezone aware, assuming simple default
                            from django.utils.timezone import make_aware
                            task_dt = make_aware(task_dt)
                        except:
                            # Fallback if already aware or other issue
                            pass
                    
                    # Calculate difference in minutes
                    # Ensure both are offset-aware or offset-naive before subtracting
                    if task_dt.tzinfo is None and now.tzinfo is not None:
                         # Make task_dt aware
                         from django.utils.timezone import make_aware
                         # Provide a default timezone if unexpected
                         task_dt = make_aware(task_dt, timezone.get_current_timezone())
                    elif task_dt.tzinfo is not None and now.tzinfo is None:
                         # removing tz from task_dt
                         task_dt = task_dt.replace(tzinfo=None)
                         
                    time_diff = (task_dt - now).total_seconds() / 60
                    
                    if 0 < time_diff <= 30:
                        # Check if notice already exists
                        exists = Notice.objects.filter(
                            user=request.user,
                            title=f"Reminder: {task.topic}",
                            date=now.date()
                        ).exists()
                        
                        if not exists:
                            Notice.objects.create(
                                user=request.user,
                                title=f"Reminder: {task.topic}",
                                content=f"Your study session for '{task.subject} - {task.topic}' starts in {int(time_diff)} minutes.",
                                category='System',
                                is_new=True
                            )
        except Exception as e:
            # Catch errors silently so the notice board still loads even if reminder gen fails
            print(f"Error generating study reminders: {e}")

        # MANUALLY COMBINE PUBLIC AND PRIVATE NOTICES
        # This avoids the OR query (Q objects) which triggers RecursionError in Djongo
        try:
            # Public/General notices (no user assigned)
            public_notices_query = Notice.objects.filter(user__isnull=True)
            
            if request.user.user_type == 'student':
                from api.db_utils import parse_section
                exam_sections = parse_section(getattr(request.user, 'exam_section', None))
                from django.db.models import Q
                
                # Filter for: (is_general=True) OR (no specific section) OR (matching student section)
                section_filter = Q(is_general=True) | Q(targeted_section__isnull=True) | Q(targeted_section="")
                if exam_sections:
                    section_filter |= Q(targeted_section__in=exam_sections)
                
                public_notices = list(public_notices_query.filter(section_filter))
                print(f"[DEBUG] Found {len(public_notices)} targeted/general notices for section: {exam_sections}")
            else:
                public_notices = list(public_notices_query)

            # Private notices (specifically for this user)
            user_notices = list(Notice.objects.filter(user=request.user))
            
            all_notices = public_notices + user_notices
            
            # Sort manually if needed (e.g. by created_at desc)
            # Assuming created_at exists, otherwise skip sort or inspect model
            try:
                all_notices.sort(key=lambda x: x.created_at, reverse=True)
            except AttributeError:
                pass # Model might not have created_at
            
            serializer = self.get_serializer(all_notices, many=True)
            return response.Response(serializer.data)
        except Exception as e:
            # Last resort fallback if manual combo fails
            print(f"Error manually combining notices: {e}")
            return response.Response([])

class UserSearchView(views.APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        query = request.query_params.get('q', '')
        if len(query) < 2:
            return response.Response([])

        from django.db.models import Q
        users = CustomUser.objects.filter(
            Q(username__icontains=query) |
            Q(first_name__icontains=query) |
            Q(last_name__icontains=query) |
            Q(email__icontains=query)
        ).exclude(pk=request.user.pk)[:10]

        data = [{
            'id': str(u.pk),
            'username': u.username,
            'name': f"{u.first_name} {u.last_name}".strip() or u.username,
            'user_type': u.user_type
        } for u in users]

        return response.Response(data)

@api_view(['GET'])
@permission_classes([permissions.IsAuthenticated])
def temporary_cleanup_view(request):
    """Temporary admin tool to wipe corrupted %(0 entries"""
    if not request.user.is_staff and request.user.user_type != 'student':
        return response.Response({"error": "Unauthorized"}, status=403)
        
    from .models import Grievance
    count1 = Grievance.objects.filter(student_name__icontains='%').delete()[0]
    count2 = Grievance.objects.filter(student_name='%(0').delete()[0]
    count3 = Grievance.objects.filter(subject__isnull=True).delete()[0]
    count4 = Grievance.objects.filter(subject='').delete()[0]
    
    return response.Response({
        "status": "success",
        "deleted_count": count1 + count2 + count3 + count4,
        "details": {
            "percent_matches": count1,
            "literal_matches": count2,
            "null_subjects": count3,
            "empty_subjects": count4
        }
    })

@api_view(['GET'])
@permission_classes([permissions.IsAuthenticated])
def cleanup_duplicate_users_view(request):
    """Admin tool to resolve 'MultipleObjectsReturned' by wiping duplicate usernames"""
    if not request.user.is_staff and not request.user.is_superuser:
         return response.Response({"error": "Unauthorized. Staff only."}, status=403)

    from .models import CustomUser
    from django.db.models import Count
    
    # Simple Python-side lookup to be safe with Djongo
    all_users = list(CustomUser.objects.all())
    from collections import Counter
    counts = Counter([u.username for u in all_users])
    duplicates = [name for name, count in counts.items() if count > 1 and name]
    
    report = []
    total_deleted = 0
    
    for username in duplicates:
        # Keep the most recently updated/created one
        user_list = list(CustomUser.objects.filter(username=username).order_by('-pk')) 
        keep = user_list[0]
        to_delete = user_list[1:]
        
        del_count = 0
        for dupe in to_delete:
            dupe.delete()
            del_count += 1
            total_deleted += 1
            
        report.append({
            "username": username,
            "kept_id": str(keep.pk),
            "deleted_count": del_count
        })
        
        return response.Response({
        "status": "success",
        "total_deleted": total_deleted,
        "duplicates_processed": report
    })

class StudentPsychometricProfileView(views.APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        try:
            from .db_utils import get_db
            db = get_db()
            if db is not None:
                doc = db['api_studentpsychometricprofile'].find_one({'user_id': request.user.pk})
                if doc:
                    # Format for frontend
                    return response.Response({
                        'id':             str(doc.get('id', '')),
                        'classification': doc.get('classification', ''),
                        'traits':         doc.get('traits', []),
                        'summary':        doc.get('summary', ''),
                        'raw_responses':  doc.get('raw_responses', {}),
                        'created_at':     doc.get('created_at'),
                    })
        except Exception as e:
            print(f"[PsychometricView] PyMongo get failed: {e}")

        # Fallback to ORM
        profile = StudentPsychometricProfile.objects.filter(user=request.user).first()
        if profile:
            serializer = StudentPsychometricProfileSerializer(profile)
            return response.Response(serializer.data)
        return response.Response(None, status=status.HTTP_200_OK)

    def post(self, request):
        profiles = StudentPsychometricProfile.objects.filter(user=request.user).order_by('-created_at')
        if profiles.exists():
            profile = profiles.first()
            # Clean up duplicates created by race conditions
            if profiles.count() > 1:
                for p in profiles[1:]:
                    p.delete()
            serializer = StudentPsychometricProfileSerializer(profile, data=request.data, partial=True)
        else:
            serializer = StudentPsychometricProfileSerializer(data=request.data)
            
        if serializer.is_valid():
            instance = serializer.save(user=request.user)
            
            # Djongo Field Dropping Patch
            try:
                from .db_utils import get_db
                db = get_db()
                if db is not None:
                    payload = {
                        'classification': request.data.get('classification', ''),
                        'traits':         request.data.get('traits', []),
                        'summary':        request.data.get('summary', ''),
                        'raw_responses':  request.data.get('raw_responses', {}),
                        'user_id':        request.user.pk
                    }
                    db['api_studentpsychometricprofile'].update_one(
                        {'id': instance.pk},
                        {'$set': payload},
                        upsert=True
                    )
            except Exception as e:
                print(f"[PsychometricView] Patch failed: {e}")

            return response.Response(serializer.data, status=status.HTTP_201_CREATED)
        return response.Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

class AdminStudentPsychometricProfileView(views.APIView):
    permission_classes = [permissions.IsAuthenticated] # Assuming admin validation is handled by UI/middleware or could add IsAdminUser if standard

    def get(self, request, email):
        try:
            from .db_utils import get_db
            from django.contrib.auth import get_user_model
            User = get_user_model()
            
            user = User.objects.filter(email__iexact=email).first()
            if not user:
                return response.Response({"error": "User not found"}, status=status.HTTP_404_NOT_FOUND)

            db = get_db()
            if db is not None:
                doc = db['api_studentpsychometricprofile'].find_one({'user_id': user.pk})
                if doc:
                    return response.Response({
                        'id':             str(doc.get('id', '')),
                        'classification': doc.get('classification', ''),
                        'traits':         doc.get('traits', []),
                        'summary':        doc.get('summary', ''),
                        'raw_responses':  doc.get('raw_responses', {}),
                        'created_at':     doc.get('created_at'),
                    })
        except Exception as e:
            print(f"[AdminPsychometricView] PyMongo get failed: {e}")

        # Fallback to ORM
        try:
            from django.contrib.auth import get_user_model
            User = get_user_model()
            user = User.objects.filter(email__iexact=email).first()
            if not user:
                return response.Response({"error": "User not found"}, status=status.HTTP_404_NOT_FOUND)
                
            profile = StudentPsychometricProfile.objects.filter(user=user).first()
            if profile:
                serializer = StudentPsychometricProfileSerializer(profile)
                return response.Response(serializer.data)
        except Exception as e:
            pass
            
        return response.Response(None, status=status.HTTP_200_OK)

    def delete(self, request, email):
        try:
            from django.contrib.auth import get_user_model
            User = get_user_model()
            user = User.objects.filter(email__iexact=email).first()
            
            if not user:
                return response.Response({"error": "User not found"}, status=status.HTTP_404_NOT_FOUND)

            # Delete from ORM
            StudentPsychometricProfile.objects.filter(user=user).delete()

            # Delete from PyMongo
            try:
                from .db_utils import get_db
                db = get_db()
                if db is not None:
                    db['api_studentpsychometricprofile'].delete_many({'user_id': user.pk})
            except Exception as e:
                print(f"[AdminPsychometricView] PyMongo delete failed: {e}")

            return response.Response({"status": "success"}, status=status.HTTP_200_OK)
        except Exception as e:
            return response.Response({"error": str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

class AdminAllPsychometricProfilesView(views.APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        try:
            from django.contrib.auth import get_user_model
            User = get_user_model()
            
            # Fetch from ORM (latest first)
            profiles = StudentPsychometricProfile.objects.select_related('user').order_by('-created_at')
            
            data = []
            seen_users = set()
            for profile in profiles:
                if profile.user_id in seen_users:
                    continue
                seen_users.add(profile.user_id)
                
                user = profile.user
                
                # Default data
                item = {
                    'email': user.email if user else '',
                    'name': f"{user.first_name} {user.last_name}".strip() if user else 'Unknown',
                    'id': profile.id,
                    'classification': profile.classification,
                    'traits': profile.traits,
                    'summary': profile.summary,
                    'raw_responses': profile.raw_responses,
                    'created_at': profile.created_at,
                }
                data.append(item)
                
            if 'page' in request.query_params:
                search_q = (request.query_params.get('search') or '').strip().lower()
                center_q = (request.query_params.get('center') or '').strip()
                class_q = (request.query_params.get('class_name') or '').strip()
                career_q = (request.query_params.get('career') or '').strip().lower()

                unique_classes = sorted(
                    {
                        str((r.get('raw_responses') or {}).get('basic_class'))
                        for r in data
                        if (r.get('raw_responses') or {}).get('basic_class')
                    },
                    key=lambda x: (int(x) if str(x).isdigit() else 999999, str(x)),
                )

                filtered = []
                for r in data:
                    if search_q:
                        if (
                            search_q not in (r.get('name') or '').lower()
                            and search_q not in (r.get('email') or '').lower()
                            and search_q not in (r.get('classification') or '').lower()
                        ):
                            continue
                    raw = r.get('raw_responses') or {}
                    if center_q and raw.get('basic_center') != center_q:
                        continue
                    if class_q and str(raw.get('basic_class') or '') != class_q:
                        continue
                    if career_q and career_q not in (raw.get('basic_career') or '').lower():
                        continue
                    filtered.append(r)

                try:
                    page_num = max(1, int(request.query_params.get('page', 1)))
                except (TypeError, ValueError):
                    page_num = 1
                try:
                    page_size = min(200, max(1, int(request.query_params.get('page_size', 10))))
                except (TypeError, ValueError):
                    page_size = 10

                total_count = len(filtered)
                total_pages = max(1, (total_count + page_size - 1) // page_size) if total_count > 0 else 1
                if page_num > total_pages:
                    page_num = total_pages
                start = (page_num - 1) * page_size
                return response.Response({
                    'count': total_count,
                    'page': page_num,
                    'page_size': page_size,
                    'total_pages': total_pages,
                    'results': filtered[start:start + page_size],
                    'unique_classes': unique_classes,
                }, status=status.HTTP_200_OK)

            return response.Response(data, status=status.HTTP_200_OK)
        except Exception as e:
            return response.Response({"error": str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

class StudentStudyPlannerConfigView(views.APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        latest_plan = None
        has_previous_plan = False
        try:
            from .models import StudentMasterPlan
            prev_plan = StudentMasterPlan.objects.filter(user=request.user).order_by('-created_at').first()
            if prev_plan:
                has_previous_plan = True
                latest_plan = {
                    'content': prev_plan.master_plan,
                    'test_id': prev_plan.test_id,
                    'created_at': prev_plan.created_at,
                    'target_college': prev_plan.target_college
                }
        except Exception:
            pass

        try:
            from .db_utils import get_db
            db = get_db()
            if db is not None:
                doc = db['api_studentstudyplannerconfig'].find_one({'user_id': request.user.pk})
                if doc:
                    return response.Response({
                        'id':             str(doc.get('_id', '')),
                        'target_college': doc.get('target_college', {}),
                        'target_career':  doc.get('target_career', ''),
                        'updated_at':     doc.get('updated_at'),
                        'has_previous_plan': has_previous_plan,
                        'latest_plan': latest_plan
                    })
        except Exception as e:
            print(f"[PlannerConfigView] PyMongo get failed: {e}")

        from bson import ObjectId
        
        user_id = request.user.pk
        if isinstance(user_id, str) and len(user_id) == 24:
            user_id = ObjectId(user_id)
            
        config = StudentStudyPlannerConfig.objects.filter(user_id=user_id).first()
        if config:
            serializer = StudentStudyPlannerConfigSerializer(config)
            data = serializer.data
            data['has_previous_plan'] = has_previous_plan
            data['latest_plan'] = latest_plan
            return response.Response(data)
        return response.Response({
            'has_previous_plan': has_previous_plan,
            'latest_plan': latest_plan
        }, status=status.HTTP_200_OK)

    def post(self, request):
        from bson import ObjectId
        
        user_id = request.user.pk
        if isinstance(user_id, str) and len(user_id) == 24:
            user_id = ObjectId(user_id)
            
        try:
            from .db_utils import get_db
            db = get_db()
            if db is not None:
                from datetime import datetime
                db['api_studentstudyplannerconfig'].update_one(
                    {'user_id': user_id},
                    {'$set': {
                        'target_college': request.data.get('target_college', {}),
                        'target_career':  request.data.get('target_career', ''),
                        'user_id':        user_id,
                        'updated_at':     datetime.utcnow()
                    }},
                    upsert=True
                )
        except Exception as e:
            print(f"[PlannerConfigView] PyMongo save failed: {e}")
            return response.Response({"error": "Failed to save"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        return response.Response(request.data, status=status.HTTP_200_OK)

class UserActivityLogViewSet(viewsets.ModelViewSet):
    serializer_class = UserActivityLogSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return UserActivityLog.objects.filter(user=self.request.user)

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)

@api_view(['GET'])
@permission_classes([permissions.IsAuthenticated])
def get_admin_student_activity_summary(request, admission_number):
    """Admin endpoint to get local app activity + test count for a specific student."""
    user = request.user
    if user.user_type not in ['superadmin', 'admin', 'teacher', 'faculty', 'staff']:
        return response.Response({"error": "Unauthorized"}, status=403)

    from django.contrib.auth import get_user_model
    User = get_user_model()
    
    from django.db.models import Q
    student = User.objects.filter(Q(username=admission_number) | Q(admission_number=admission_number)).first()
    
    # 1. Local App Logins
    login_count = LoginLog.objects.filter(Q(username=admission_number) | (Q(username=student.username) if student else Q())).count()
    
    # 2. Local Video Watches & Last Active
    videos_watched = 0
    last_active = None
    if student:
        video_logs = UserActivityLog.objects.filter(
            user=student, 
            activity_type__in=['video_complete', 'video_play', 'video_pause']
        )
        unique_video_ids = set()
        for log in video_logs:
            v_id = log.metadata.get('video_id') or log.metadata.get('video_title') or log.path
            if v_id:
                unique_video_ids.add(v_id)
        videos_watched = len(unique_video_ids)

        last_log = UserActivityLog.objects.filter(user=student).order_by('-timestamp').first()
        if last_log:
            last_active = last_log.timestamp.isoformat()

    # 3. Local Portal Tests
    tests_taken = 0
    total_tests = 0
    if student:
        from tests.models import TestSubmission
        tests_taken = TestSubmission.objects.filter(student=student).count()
        
        try:
            from django.db.models import Q
            from centres.models import Centre
            from tests.models import Test
            
            c_code = str(getattr(student, 'centre_code', '') or '').lower().strip()
            c_name = str(getattr(student, 'centre_name', '') or '').lower().strip()
            
            centre_test_ids = []
            if c_code or c_name:
                matching_centre_ids = list(
                    Centre.objects.filter(
                        Q(code__iexact=c_code) | Q(name__iexact=c_name)
                    ).values_list('_id', flat=True)
                )
                if matching_centre_ids:
                    centre_test_ids = list(
                        Test.objects.filter(centres__in=matching_centre_ids).values_list('pk', flat=True)
                    )

            if student.class_level:
                qs_academic = Test.objects.filter(class_level=student.class_level)
            else:
                qs_academic = Test.objects.filter(class_level__isnull=True)

            if student.target_exam:
                te_test_ids = list(
                    Test.objects.filter(target_exams=student.target_exam).values_list('pk', flat=True)
                )
                qs_academic = qs_academic.filter(pk__in=te_test_ids)

            if student.session:
                session_m2m_ids = list(
                    Test.objects.filter(sessions=student.session).values_list('pk', flat=True)
                )
                qs_academic = qs_academic.filter(
                    Q(exam_type__name__icontains='STUDY PLANNER') |
                    Q(exam_type__name__icontains='STUDY_PLANNER') |
                    Q(session=student.session) |
                    Q(pk__in=session_m2m_ids)
                )

            academic_test_ids = list(qs_academic.values_list('pk', flat=True))
            eligible_ids = set(str(pk) for pk in centre_test_ids) & set(str(pk) for pk in academic_test_ids)
            
            total_tests = len(eligible_ids)
        except Exception as e:
            print(f"[TESTS] Error fetching total tests for student: {e}")

    # 4. ERP Attendance
    erp_id = request.query_params.get('erp_id')
    attendance_present = 0
    attendance_total = 0
    if erp_id:
        try:
            from api.erp_views import _get_erp_url, _get_erp_admin_token
            import requests
            erp_url = _get_erp_url()
            erp_token = _get_erp_admin_token()
            resp = requests.get(
                f"{erp_url}/api/student-portal/attendance",
                headers={'Authorization': f"Bearer {erp_token}"},
                params={'studentId': erp_id},
                timeout=15
            )
            if resp.status_code == 200:
                data = resp.json()
                records = data if isinstance(data, list) else data.get('data', [])
                if isinstance(records, list):
                    valid_records = [r for r in records if r.get('attendanceStatus', r.get('status')) not in ['Not Marked', 'Not_Marked', '', None]]
                    attendance_total = len(valid_records)
                    attendance_present = sum(1 for r in valid_records if r.get('attendanceStatus', r.get('status')) == 'Present')
                    from django.core.cache import cache
                    cache.set(f"att_summary_{erp_id}", (attendance_present, attendance_total), 86400)
        except Exception as e:
            print(f"[ATTENDANCE] Error fetching attendance for {erp_id}: {e}")

    # 5. Total Study Time (from heartbeats + test submissions)
    from django.db.models import Sum
    total_study_time_seconds = 0
    if student:
        # standard study time
        agg = UserActivityLog.objects.filter(
            user=student,
            activity_type='heartbeat'
        ).aggregate(total=Sum('duration'))
        total_study_time_seconds = agg['total'] or 0
        
        # add test submission time
        from tests.models import TestSubmission
        test_agg = TestSubmission.objects.filter(
            student=student
        ).aggregate(total=Sum('time_spent'))
        total_study_time_seconds += (test_agg['total'] or 0)

    return response.Response({
        'loginCount': login_count,
        'videosWatched': videos_watched,
        'testsTaken': tests_taken,
        'testsTotal': total_tests,
        'lastActive': last_active,
        'attendancePresent': attendance_present,
        'attendanceTotal': attendance_total,
        'totalStudyTimeSeconds': total_study_time_seconds
    }, status=200)


@api_view(['GET'])
@permission_classes([permissions.IsAuthenticated])
def get_admin_student_activity_detail(request, admission_number):
    """Returns detailed records for a specific activity type for the admin drilldown modal."""
    user = request.user
    if user.user_type not in ['superadmin', 'admin', 'teacher', 'faculty', 'staff']:
        return response.Response({"error": "Unauthorized"}, status=403)

    detail_type = request.query_params.get('type', 'logins')

    from django.contrib.auth import get_user_model
    User = get_user_model()
    from django.db.models import Q
    student = User.objects.filter(Q(username=admission_number) | Q(admission_number=admission_number)).first()

    if detail_type == 'logins':
        logs = list(
            LoginLog.objects.filter(
                Q(username=admission_number) | (Q(username=student.username) if student else Q())
            ).order_by('-created_at').values('created_at', 'ip_address', 'user_agent', 'status')[:50]
        )
        # Serialize datetime
        for log in logs:
            if log.get('created_at'):
                log['created_at'] = log['created_at'].isoformat()
        return response.Response(logs, status=200)

    elif detail_type == 'videos':
        if not student:
            return response.Response([], status=200)
        logs = UserActivityLog.objects.filter(
            user=student,
            activity_type__in=['video_complete', 'video_play', 'video_pause']
        ).order_by('-timestamp')[:50]
        records = []
        for log in logs:
            video_title = log.metadata.get('video_title') or log.metadata.get('video_id') or log.path
            records.append({
                'path': video_title,
                'timestamp': log.timestamp.isoformat() if log.timestamp else None,
                'activity_type': log.activity_type,
                'duration': log.duration or 0
            })
        return response.Response(records, status=200)

    elif detail_type == 'tests':
        if not student:
            return response.Response([], status=200)
        try:
            from tests.models import TestSubmission
            from .db_utils import get_db
            from bson import ObjectId
            import json as _json

            db = get_db()

            submissions = TestSubmission.objects.filter(student=student).select_related('test').order_by('-submitted_at')[:50]
            data = []
            for sub in submissions:
                total_marks = getattr(sub.test, 'total_marks', None) if sub.test else None
                percentage = round((sub.score / total_marks * 100), 1) if total_marks and total_marks > 0 else None

                # Fetch responses from MongoDB
                # Key findings from diagnose_mongo.py:
                #   test_id    -> stored as int (NOT ObjectId)
                #   student_id -> stored as ObjectId (student.pk is already ObjectId here)
                #   responses  -> stored as JSON STRING, not dict
                #   resp keys  -> raw 24-char hex strings e.g. "69bfd154..."
                subject_stats = []
                try:
                    if sub.test and db is not None:
                        # test_id is int, student_id is ObjectId
                        try:
                            sid_oid = ObjectId(str(student.pk))
                        except Exception:
                            sid_oid = student.pk
                            
                        sub_docs = list(db['tests_testsubmission'].find({'test_id': sub.test.pk, 'student_id': sid_oid}))
                        if not sub_docs:
                            sub_docs = list(db['tests_testsubmission'].find({'test_id': sub.test.pk, 'student_id': student.pk}))

                        sub_doc = None
                        max_resp_len = -1
                        best_raw_res = {}
                        
                        for doc in sub_docs:
                            raw = doc.get('responses', {})
                            if isinstance(raw, str):
                                try:
                                    raw = _json.loads(raw)
                                except Exception:
                                    raw = {}
                            if isinstance(raw, dict):
                                r_len = len(raw)
                                if r_len > max_resp_len:
                                    max_resp_len = r_len
                                    sub_doc = doc
                                    best_raw_res = raw

                        raw_res = best_raw_res
                        responses_data = raw_res if isinstance(raw_res, dict) else {}


                        sections = list(
                            sub.test.sections.prefetch_related('questions').order_by('priority')
                        )
                        for sec in sections:
                            correct = incorrect = unattempted = 0
                            positive = negative = 0.0

                            qs = list(sec.questions.all())
                            sec_total_max = len(qs) * float(sec.correct_marks or 0)

                            for q in qs:
                                # q.pk is an ObjectId — get its 24-char hex string
                                try:
                                    qid = q.pk.binary.hex() if hasattr(q.pk, 'binary') else str(q.pk)
                                    # bson ObjectId: str() gives "ObjectId('hex')" — extract hex only
                                    if qid.startswith('ObjectId('):
                                        qid = qid[10:-2]  # strip ObjectId('...')
                                except Exception:
                                    qid = str(q.pk)

                                res_obj = responses_data.get(qid)
                                if res_obj is None:
                                    # fallback: plain str(q.pk) without ObjectId wrapper
                                    res_obj = responses_data.get(str(q.pk))
                                ans = res_obj.get('answer') if isinstance(res_obj, dict) else res_obj

                                if ans in (None, '', [], {}):
                                    unattempted += 1
                                else:
                                    qtype = q.question_type or 'SINGLE_CHOICE'
                                    opts = q.question_options or []
                                    correct_opts = [str(opt['id']) for opt in opts if opt.get('isCorrect')]
                                    
                                    if qtype == 'SINGLE_CHOICE':
                                        ans_str = str(ans).strip().lower()
                                        is_correct = False
                                        keys = ['a', 'b', 'c', 'd', 'e', 'f']
                                        for oi, opt in enumerate(opts):
                                            opt_id = str(opt.get('id', ''))
                                            opt_label = keys[oi] if oi < len(keys) else None
                                            # Match by ID, by numeric index, or by letter label
                                            if ans_str == opt_id.lower() or ans_str == str(oi + 1) or (opt_label and ans_str == opt_label):
                                                if opt.get('isCorrect'):
                                                    is_correct = True
                                                break
                                                
                                        if is_correct:
                                            correct += 1
                                            positive += float(sec.correct_marks or 0)
                                        else:
                                            incorrect += 1
                                            negative += float(sec.negative_marks or 0)
                                            
                                    elif qtype == 'MULTI_CHOICE':
                                        raw_selected = ans if isinstance(ans, list) else [ans]
                                        keys = ['a', 'b', 'c', 'd', 'e', 'f']
                                        normalized_selected = set()
                                        for item in raw_selected:
                                            item_str = str(item).strip().lower()
                                            matched = False
                                            for oi, opt in enumerate(opts):
                                                opt_id = str(opt.get('id', ''))
                                                opt_label = keys[oi] if oi < len(keys) else None
                                                if item_str == opt_id.lower() or item_str == str(oi + 1) or (opt_label and item_str == opt_label):
                                                    normalized_selected.add(opt_id)
                                                    matched = True
                                                    break
                                            if not matched:
                                                normalized_selected.add(item_str)
                                                
                                        if normalized_selected == set(correct_opts):
                                            correct += 1
                                            positive += float(sec.correct_marks or 0)
                                        else:
                                            incorrect += 1
                                            negative += float(sec.negative_marks or 0)
                                    else:
                                        try:
                                            af = float(q.answer_from) if getattr(q, 'answer_from', None) is not None else None
                                            at = float(q.answer_to) if getattr(q, 'answer_to', None) is not None else None
                                            user_val = float(str(ans).strip())
                                            if (af is not None and at is not None and af <= user_val <= at) or \
                                               (af is None and at is not None and user_val == at):
                                                correct += 1
                                                positive += float(sec.correct_marks or 0)
                                            else:
                                                incorrect += 1
                                        except Exception:
                                            incorrect += 1

                            net = positive - negative
                            sec_pct = round((net / sec_total_max * 100), 1) if sec_total_max > 0 else 0.0
                            label = 'strong' if sec_pct >= 60 else ('average' if sec_pct >= 35 else 'weak')
                            subject_stats.append({
                                'name': sec.name,
                                'correct': correct,
                                'incorrect': incorrect,
                                'unattempted': unattempted,
                                'total': len(qs),
                                'net_marks': round(net, 2),
                                'total_max': round(sec_total_max, 2),
                                'percentage': sec_pct,
                                'label': label,
                            })
                except Exception as sec_err:
                    print(f"[DETAIL:tests] Section stats error for test {getattr(sub, 'test_id', '?')}: {sec_err}")
                    subject_stats = []


                data.append({
                    'id': sub.test.pk if sub.test else None,
                    'test_id': sub.test.pk if sub.test else None,
                    'test_name': sub.test.name if sub.test else 'Unknown',
                    'score': sub.score,
                    'total_marks': total_marks,
                    'percentage': percentage,
                    'is_finalized': sub.is_finalized,
                    'submitted_at': sub.submitted_at.isoformat() if sub.submitted_at else None,
                    'time_spent': sub.time_spent,
                    'subject_stats': subject_stats,
                })
            return response.Response(data, status=200)
        except Exception as e:
            print(f"[DETAIL:tests] Error: {e}")
            return response.Response([], status=200)

    elif detail_type == 'attendance':

        erp_id = request.query_params.get('erp_id')
        if not erp_id:
            return response.Response([], status=200)
        try:
            from api.erp_views import _get_erp_url, _get_erp_admin_token
            import requests as ext_requests
            erp_url = _get_erp_url()
            erp_token = _get_erp_admin_token()
            resp = ext_requests.get(
                f"{erp_url}/api/student-portal/attendance",
                headers={'Authorization': f"Bearer {erp_token}"},
                params={'studentId': erp_id},
                timeout=15
            )
            if resp.status_code == 200:
                data = resp.json()
                records = data if isinstance(data, list) else data.get('data', [])
                valid = [r for r in records if r.get('attendanceStatus', r.get('status')) not in ['Not Marked', 'Not_Marked', '', None]]
                return response.Response(valid, status=200)
        except Exception as e:
            print(f"[DETAIL:attendance] Error: {e}")
        return response.Response([], status=200)

    elif detail_type == 'study_time':
        if not student:
            return response.Response([], status=200)
        
        # 1. Get ALL portal heartbeats (no limit — frontend groups by date anyway)
        records = list(
            UserActivityLog.objects.filter(
                user=student,
                activity_type='heartbeat'
            ).order_by('-timestamp').values('timestamp', 'duration', 'path')
        )
        
        # 2. Get test submissions and treat their time_spent as study time
        from tests.models import TestSubmission
        test_submissions = TestSubmission.objects.filter(student=student).select_related('test').order_by('-submitted_at')
        for sub in test_submissions:
            if getattr(sub, 'time_spent', 0) > 0:
                records.append({
                    'timestamp': sub.submitted_at,
                    'duration': sub.time_spent,
                    'path': f'StudentPortal/Exams/{sub.test.name if sub.test else "Unknown"}'
                })
        
        # Sort combined records by timestamp descending
        def get_sort_key(r):
            ts = r.get('timestamp')
            if not ts:
                return ''
            if isinstance(ts, str):
                return ts
            return ts.isoformat()
            
        records.sort(key=get_sort_key, reverse=True)
        
        for r in records:
            if r.get('timestamp') and not isinstance(r['timestamp'], str):
                r['timestamp'] = r['timestamp'].isoformat()
                
        return response.Response(records, status=200)

    return response.Response([], status=200)


@api_view(['GET'])
@permission_classes([permissions.IsAuthenticated])
def get_student_activity_analytics(request):
    try:
        from django.core.cache import cache
        user = request.user
        cache_key = f"activity_analytics_v1_{user.pk}"
        cached_res = cache.get(cache_key)
        if cached_res is not None:
            return response.Response(cached_res)

        from django.utils import timezone
        from datetime import timedelta
        from collections import defaultdict
        import requests
        from .erp_views import _get_erp_url, _get_erp_admin_token, _fetch_erp_student_id

        now = timezone.now()
        last_35_days = now - timedelta(days=35)

        # Fetch raw logs — avoid ORM date-cast (Djongo/MongoDB incompatible)
        heartbeat_logs = list(UserActivityLog.objects.filter(
            user=user,
            activity_type='heartbeat'
        ).values('timestamp', 'duration', 'path'))

        # 1. Total study time
        total_seconds = sum(log['duration'] or 0 for log in heartbeat_logs)
        total_hours = round(total_seconds / 3600, 1)

        # 2. Per-day intensity map for heatmap (Python-side grouping)
        intensity_map = defaultdict(int)  # date -> total seconds
        for log in heartbeat_logs:
            ts = log['timestamp']
            if ts and ts >= last_35_days:
                day = ts.date()
                intensity_map[day] += log['duration'] or 0

        heatmap_data = []
        for i in range(35):
            date = (now - timedelta(days=34 - i)).date()
            seconds = intensity_map.get(date, 0)
            intensity = 0
            if seconds > 0:
                hours = seconds / 3600
                if hours < 1:   intensity = 1
                elif hours < 3: intensity = 2
                elif hours < 6: intensity = 3
                else:           intensity = 4
            heatmap_data.append({
                'day': date.strftime('%d %b'),
                'intensity': intensity,
                'active': seconds > 0,
                'hours': round(seconds / 3600, 2)
            })

        # 3. Time distribution by section (Python-side grouping)
        path_seconds = defaultdict(int)
        for log in heartbeat_logs:
            path_seconds[log.get('path') or 'unknown'] += log['duration'] or 0

        total_dist_sec = sum(path_seconds.values()) or 1
        colors = ['bg-indigo-500', 'bg-orange-500', 'bg-blue-500', 'bg-emerald-500', 'bg-slate-400']
        sorted_paths = sorted(path_seconds.items(), key=lambda x: x[1], reverse=True)[:5]

        distribution = []
        for idx, (path, sec) in enumerate(sorted_paths):
            # Better topic extraction: "StudentPortal/Video-Content" -> "Video Content"
            parts = [p for p in path.split('/') if p and p != 'StudentPortal']
            name = parts[-1].replace('-', ' ').title() if parts else 'Dashboard'
            
            distribution.append({
                'topic': name,
                'time': f"{round(sec / 3600, 1)} hrs",
                'percent': int((sec / total_dist_sec) * 100),
                'color': colors[idx % len(colors)]
            })

        # 4. Streak calculation (Python-side)
        active_dates = sorted(intensity_map.keys(), reverse=True)
        streak = 0
        if active_dates:
            check_date = now.date()
            for date in active_dates:
                if date == check_date:
                    streak += 1
                    check_date -= timedelta(days=1)
                elif date > check_date:
                    continue
                else:
                    break

        # 5. Real proficiency from ERP
        proficiency = []
        try:
            erp_sid = _fetch_erp_student_id(user)
            if erp_sid:
                erp_url = _get_erp_url()
                erp_token = _get_erp_admin_token()
                if erp_token:
                    report_resp = requests.get(
                        f"{erp_url}/api/student-portal/report",
                        headers={"Authorization": f"Bearer {erp_token}"},
                        params={"studentId": erp_sid},
                        timeout=10
                    )
                    if report_resp.status_code == 200:
                        report_data = report_resp.json()
                        swp = report_data.get('data', {}).get('subjectWisePerformance', [])
                        if not swp:
                            swp = report_data.get('subjectWisePerformance', [])
                        for item in swp[:4]:
                            proficiency.append({
                                'subject': item.get('subjectName') or item.get('subject') or 'Unknown',
                                'score': int(item.get('percentage') or item.get('score') or 0),
                                'trend': '+0%',
                                'subtopics': []
                            })
        except Exception as erp_err:
            print(f"[Analytics] ERP Score Fetch Error: {erp_err}")

        if not proficiency:
            # Default subjects for this portal
            proficiency = [
                {'subject': 'Physics',     'score': 0, 'trend': '+0%', 'subtopics': []},
                {'subject': 'Chemistry',   'score': 0, 'trend': '+0%', 'subtopics': []},
                {'subject': 'Mathematics', 'score': 0, 'trend': '+0%', 'subtopics': []},
                {'subject': 'Biology',     'score': 0, 'trend': '+0%', 'subtopics': []},
            ]

        # 5.5 Merge activity-based subjects into proficiency if they are missing
        # This ensures if a user watches a Bio video, it shows up
        existing_subjects = {p['subject'].lower() for p in proficiency}
        for dist_item in distribution:
            topic = dist_item['topic']
            # If the topic looks like a subject and isn't there, add it with a small engagement score
            if topic.lower() not in existing_subjects and topic.lower() in ['biology', 'english', 'history']:
                proficiency.append({
                    'subject': topic,
                    'score': min(15, dist_item['percent']), # Use percentage as a proxy for engagement
                    'trend': '+ engagement',
                    'subtopics': []
                })
            elif topic.lower() in existing_subjects:
                # Boost existing scores slightly based on engagement if they are 0
                for p in proficiency:
                    if p['subject'].lower() == topic.lower() and p['score'] == 0:
                        p['score'] = min(20, dist_item['percent'])
                        p['trend'] = '+ engagement'

        # 6. Summary stats — count unique videos watched (not raw play events)
        # Raw play events include replays and events with no video_id; unique videos
        # is what makes sense to show as "Videos Accessed"
        active_days = len(intensity_map)
        unique_sections = len(path_seconds)
        all_play_events = list(UserActivityLog.objects.filter(
            user=user, activity_type='video_play'
        ).values_list('metadata', flat=True))
        unique_video_ids = {
            m.get('video_id') for m in all_play_events
            if isinstance(m, dict) and m.get('video_id')
        }
        video_plays = len(unique_video_ids)


        # 7. Recent video activity (Deduplicated)
        all_play_logs = list(UserActivityLog.objects.filter(
            user=user, activity_type='video_play'
        ).order_by('-timestamp'))
        
        all_video_logs = list(UserActivityLog.objects.filter(
            user=user, activity_type__startswith='video_'
        ))
        
        recent_videos_data = []
        seen_ids = set()
        
        for rlog in all_play_logs:
            v_id = rlog.metadata.get('video_id')
            if not v_id or v_id in seen_ids:
                continue
            
            seen_ids.add(v_id)
            total_sec = sum(v.duration for v in all_video_logs if v.metadata.get('video_id') == v_id)
            
            recent_videos_data.append({
                'title': rlog.metadata.get('video_title', 'Unknown Video'),
                'timestamp': rlog.timestamp,
                'id': v_id,
                'duration_watched': f"{round(total_sec / 60, 1)} min"
            })
            if len(recent_videos_data) >= 5:
                break

        result_payload = {
            'total_hours': total_hours,
            'heatmap': heatmap_data,
            'distribution': distribution,
            'streak': streak,
            'avg_daily_hours': round(total_hours / max(active_days, 1), 1) if active_days else 0,
            'proficiency': proficiency,
            'summary': {
                'active_days': active_days,
                'unique_sections': unique_sections,
                'video_plays': video_plays,
                'total_hours': total_hours
            },
            'recent_videos': recent_videos_data
        }
        cache.set(cache_key, result_payload, 300)
        return response.Response(result_payload)
    except Exception as e:
        import traceback
        traceback.print_exc()
        return response.Response({"error": str(e)}, status=500)

@api_view(['GET'])
@permission_classes([permissions.IsAuthenticated])
def get_student_curriculum_progress(request):
    """
    Returns a detailed breakdown of the curriculum (Subject -> Chapter -> Topic)
    and the student's completion status for each.
    """
    try:
        user = request.user
        
        # 1. Fetch all LibraryItems relevant to this student
        # We filter by Class Level and Target Exam to match the student's curriculum
        items_query = LibraryItem.objects.all()
        if hasattr(user, 'class_level') and user.class_level:
            items_query = items_query.filter(Q(class_level=user.class_level) | Q(class_level__isnull=True))
        if hasattr(user, 'target_exam') and user.target_exam:
            items_query = items_query.filter(Q(target_exams=user.target_exam) | Q(target_exams__isnull=True))
            
        items = items_query.select_related('subject', 'chapter', 'topic').prefetch_related('videos').order_by('subject__name', 'chapter__name', 'topic__sort_order')
        
        # 2. Get Student Activity (Video Watch History)
        activity_logs = list(UserActivityLog.objects.filter(
            user=user, activity_type__startswith='video_'
        ))
        watched_video_ids = set()
        watched_video_titles = set()
        for log in activity_logs:
            v_id = log.metadata.get('video_id')
            v_title = log.metadata.get('video_title')
            if v_id: 
                watched_video_ids.add(str(v_id))
            if v_title:
                watched_video_titles.add(str(v_title).strip().lower())
            
        # 3. Build the hierarchical structure: Subject -> Chapter -> Topics (Grouped by name)
        structure = {}
        for item in items:
            subj_name = item.subject.name if item.subject else 'General Resources'
            chap_name = item.chapter.name if item.chapter else 'Introduction'
            topic_display_name = item.topic.name if item.topic else item.title
            
            if subj_name not in structure:
                structure[subj_name] = {}
            if chap_name not in structure[subj_name]:
                structure[subj_name][chap_name] = {} # Use dict for deduplication
            
            # Get video-level data for this item
            videos_data = []
            item_videos = list(item.videos.all())
            has_videos = len(item_videos) > 0
            
            status = 'not_started'
            item_prefix = f"{item.id}-v-"
            
            for idx, v in enumerate(item_videos):
                v_id_erp = f"{item.id}-V-{idx}".lower()
                v_id_erp_upper = f"{item.id}-V-{idx}".upper()
                v_id_model = str(v.id).lower()
                v_title_lower = (v.title or "").strip().lower()
                
                v_status = 'not_started'
                watched_video_ids_lower = {str(vid).lower() for vid in watched_video_ids}
                if (v_id_erp in watched_video_ids_lower or 
                    v_id_erp_upper in watched_video_ids_lower or 
                    v_id_model in watched_video_ids_lower or
                    (v_title_lower and v_title_lower in watched_video_titles)):
                    v_status = 'completed'
                    status = 'completed' # If any video is watched, topic is in_progress/completed
                
                v_watch_time = sum(log.duration for log in activity_logs 
                                 if str(log.metadata.get('video_id')).lower() == v_id_erp or 
                                    str(log.metadata.get('video_id')).lower() == v_id_model or
                                    (v_title_lower and str(log.metadata.get('video_title', '')).strip().lower() == v_title_lower))
                
                videos_data.append({
                    'title': v.title or f"Video {idx+1}",
                    'status': v_status,
                    'duration_watched': f"{round(v_watch_time / 60, 1)} min" if v_watch_time > 0 else "0 min"
                })

            # Grouping Logic: If topic exists, update status/videos
            if topic_display_name in structure[subj_name][chap_name]:
                existing = structure[subj_name][chap_name][topic_display_name]
                if status == 'completed':
                    existing['status'] = 'completed'
                existing['videos'].extend(videos_data)
            else:
                structure[subj_name][chap_name][topic_display_name] = {
                    'name': topic_display_name,
                    'status': status,
                    'has_video': has_videos,
                    'videos': videos_data
                }
            
        # 4. Transform into a list-based format suitable for the frontend
        formatted_result = []
        for s_name in sorted(structure.keys()):
            chapters_data = structure[s_name]
            chap_list = []
            
            subj_total_topics = 0
            subj_completed_topics = 0
            
            for c_name in sorted(chapters_data.keys()):
                # Convert topics dict to list
                topics = list(chapters_data[c_name].values())
                
                completed_count = sum(1 for t in topics if t['status'] == 'completed')
                total_count = len(topics)
                
                subj_total_topics += total_count
                subj_completed_topics += completed_count
                
                chap_list.append({
                    'name': c_name,
                    'topics': topics,
                    'completed_count': completed_count,
                    'total_count': total_count,
                    'progress': round((completed_count / total_count) * 100) if total_count > 0 else 0
                })
            
            formatted_result.append({
                'subject': s_name,
                'progress': round((subj_completed_topics / subj_total_topics) * 100) if subj_total_topics > 0 else 0,
                'chapters': chap_list
            })
            
        return response.Response(formatted_result)
        
    except Exception as e:
        import traceback
        traceback.print_exc()
        return response.Response({"error": str(e)}, status=500)


@api_view(['GET'])
@permission_classes([permissions.IsAuthenticated])
def get_swot_analysis(request):
    try:
        from .swot_analytics import calculate_swot_data
        data = calculate_swot_data(request.user)
        return response.Response(data)
    except Exception as e:
        import traceback
        traceback.print_exc()
        return response.Response({"error": str(e)}, status=500)


class ClassFeedbackViewSet(viewsets.ModelViewSet):
    queryset = ClassFeedback.objects.all()
    serializer_class = ClassFeedbackSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        if user.user_type in ['superadmin', 'admin', 'staff']:
            qs = self.queryset
            teacher_id_param = self.request.query_params.get('teacher_id')
            teacher_email_param = self.request.query_params.get('teacher_email') or self.request.query_params.get('email')
            if teacher_id_param:
                qs = qs.filter(Q(teacher_id=teacher_id_param) | Q(teacher_id__icontains=teacher_id_param))
            if teacher_email_param:
                from django.contrib.auth import get_user_model
                User = get_user_model()
                t_user = User.objects.filter(Q(email__iexact=teacher_email_param) | Q(username__iexact=teacher_email_param)).first()
                q = Q(teacher_id__iexact=teacher_email_param) | Q(teacher_id__icontains=teacher_email_param)
                if t_user:
                    full_name = f"{t_user.first_name} {t_user.last_name}".strip()
                    if full_name:
                        q |= Q(teacher_name__iexact=full_name)
                    q |= Q(teacher_id=str(t_user.pk))
                qs = qs.filter(q)
            return qs
        elif user.user_type in ['teacher', 'faculty']:
            # Teachers only see feedback assigned to them
            full_name = f"{user.first_name} {user.last_name}".strip()
            q = Q(teacher_id=str(user.pk)) | Q(teacher_id__iexact=user.email) | Q(teacher_id__iexact=user.username)
            if full_name:
                q |= Q(teacher_name__iexact=full_name)
            return self.queryset.filter(q)
        else:
            # Students can see their own feedback
            return self.queryset.filter(student=user)

    def perform_create(self, serializer):
        responses = self.request.data.get('responses', {})
        total_score = 0
        count = 0
        score_map = {'EXCELLENT': 5, 'GOOD': 4, 'AVERAGE': 3, 'BAD': 1}
        
        for q, ans in responses.items():
            if ans in score_map:
                total_score += score_map[ans]
                count += 1
        
        avg_score = round(total_score / count, 1) if count > 0 else 0.0
        
        serializer.save(student=self.request.user, average_score=avg_score)

@api_view(['GET'])
@permission_classes([permissions.IsAuthenticated])
def get_admin_teacher_activity_summary(request, username):
    """Admin endpoint to get local app activity for a specific teacher."""
    user = request.user
    if user.user_type not in ['superadmin', 'admin', 'faculty', 'staff', 'teacher']:
        return response.Response({"error": "Unauthorized"}, status=403)

    from django.contrib.auth import get_user_model
@api_view(['GET'])
@permission_classes([permissions.IsAuthenticated])
def get_admin_teacher_activity_summary(request, username):
    """Admin endpoint to get local app activity for a specific teacher."""
    user = request.user
    if user.user_type not in ['superadmin', 'admin', 'faculty', 'staff', 'teacher']:
        return response.Response({"error": "Unauthorized"}, status=403)

    from django.contrib.auth import get_user_model
    from api.models import Doubt, ClassFeedback
    from django.db.models import Q, Avg, F
    
    User = get_user_model()
    
    teacher = User.objects.filter(username=username).first()
    erp_id = request.query_params.get('erp_id')
    
    login_count = 0
    last_active = None
    doubts_solved = 0
    total_doubts = 0
    class_rating = 0.0
    total_feedbacks = 0
    
    if teacher:
        login_count = LoginLog.objects.filter(username=teacher.username).count()
        last_log = UserActivityLog.objects.filter(user=teacher).order_by('-timestamp').first()
        if last_log:
            last_active = last_log.timestamp.isoformat()
        else:
            last_login = LoginLog.objects.filter(username=teacher.username, status='Success').order_by('-created_at').first()
            if last_login:
                last_active = last_login.created_at.isoformat()
                
    teacher_id_q = Q(teacher_id=username)
    if erp_id:
        teacher_id_q |= Q(teacher_id=erp_id)
        
    if teacher and teacher.email:
        teacher_id_q |= Q(teacher_id=teacher.email)
        
    # Doubts
    doubts = Doubt.objects.filter(teacher_id_q)
    total_doubts = doubts.count()
    doubts_solved = doubts.filter(status='Resolved').count()
    
    avg_doubt_time_str = "-"
    resolved_doubts = doubts.filter(
        status='Resolved', 
        assign_date__isnull=False, 
        resolved_at__isnull=False
    ).values_list('assign_date', 'resolved_at')

    if resolved_doubts:
        from dateutil.parser import parse
        
        def parse_date(d):
            if isinstance(d, str):
                return parse(d)
            return d

        total_duration = 0
        valid_count = 0
        for r in resolved_doubts:
            try:
                start = parse_date(r[0])
                end = parse_date(r[1])
                total_duration += (end - start).total_seconds()
                valid_count += 1
            except Exception:
                pass
                
        if valid_count > 0:
            avg_seconds = total_duration / valid_count
            days, remainder = divmod(avg_seconds, 86400)
        hours, remainder = divmod(remainder, 3600)
        minutes, _ = divmod(remainder, 60)
        if days > 0:
            avg_doubt_time_str = f"{int(days)}d {int(hours)}h"
        elif hours > 0:
            avg_doubt_time_str = f"{int(hours)}h {int(minutes)}m"
        else:
            avg_doubt_time_str = f"{int(minutes)}m"
    
    # Feedback
    feedbacks = list(ClassFeedback.objects.filter(teacher_id_q).values('average_score'))
    total_feedbacks = len(feedbacks)
    class_rating = sum(f['average_score'] for f in feedbacks) / total_feedbacks if total_feedbacks > 0 else 0.0

    # Calculate Avg Entry Time Diff (Late/Early)
    avg_entry_diff_str = "-"
    feedback_times = ClassFeedback.objects.filter(teacher_id_q).values_list('start_time', 'entry_time')
    
    if feedback_times:
        from dateutil.parser import parse
        diffs = []
        for s_time, entry_str in feedback_times:
            if not s_time or not entry_str or entry_str == '--:--':
                continue
            try:
                t_part = entry_str.split(',')[1].strip() if ',' in entry_str else entry_str.strip()
                e_time = parse(t_part).time()
                s_mins = s_time.hour * 60 + s_time.minute
                e_mins = e_time.hour * 60 + e_time.minute + e_time.second / 60.0
                diffs.append(e_mins - s_mins)
            except Exception:
                pass
        
        if diffs:
            avg_diff = sum(diffs) / len(diffs)
            if avg_diff > 0.5:
                avg_entry_diff_str = f"{round(avg_diff, 1)}m Late"
            elif avg_diff < -0.5:
                avg_entry_diff_str = f"{round(abs(avg_diff), 1)}m Early"
            else:
                avg_entry_diff_str = "On Time"

    return response.Response({
        'loginCount': login_count,
        'lastActive': last_active,
        'doubtsSolved': doubts_solved,
        'totalDoubts': total_doubts,
        'avgDoubtTime': avg_doubt_time_str,
        'classRating': round(class_rating, 1),
        'totalFeedbacks': total_feedbacks,
        'avgEntryDiff': avg_entry_diff_str
    }, status=200)


@api_view(['GET'])
@permission_classes([permissions.IsAuthenticated])
def get_admin_teacher_activity_detail(request, username):
    """Admin endpoint to get detailed activity records for a teacher."""
    user = request.user
    if user.user_type not in ['superadmin', 'admin', 'faculty', 'staff', 'teacher']:
        return response.Response({"error": "Unauthorized"}, status=403)

    activity_type = request.query_params.get('type')
    erp_id = request.query_params.get('erp_id')
    
    if not activity_type:
        return response.Response({"error": "Type parameter required"}, status=400)

    from django.contrib.auth import get_user_model
    User = get_user_model()
    teacher = User.objects.filter(username=username).first()

    if activity_type == 'logins':
        if not teacher:
            return response.Response([])
        logs = LoginLog.objects.filter(username=teacher.username).order_by('-created_at')[:100]
        data = [{
            'created_at': log.created_at.isoformat(),
            'ip_address': log.ip_address,
            'status': log.status,
            'user_agent': log.user_agent
        } for log in logs]
        return response.Response(data)
        
    from django.db.models import Q
    teacher_id_q = Q(teacher_id=username)
    if erp_id:
        teacher_id_q |= Q(teacher_id=erp_id)
        
    if teacher and teacher.email:
        teacher_id_q |= Q(teacher_id=teacher.email)

    def format_dt(dt):
        if not dt: return None
        if hasattr(dt, 'isoformat'): return dt.isoformat()
        return str(dt)

    if activity_type == 'doubts':
        from api.models import Doubt
        doubts = Doubt.objects.filter(teacher_id_q).order_by('-created_at')[:100]
        data = [{
            'id': d.id,
            'title': d.title,
            'subject': d.subject,
            'status': d.status,
            'created_at': format_dt(d.created_at),
            'assign_date': format_dt(d.assign_date),
            'resolved_at': format_dt(d.resolved_at),
            'student_name': d.student_name
        } for d in doubts]
        return response.Response(data)
        
    if activity_type == 'feedback':
        from api.models import ClassFeedback
        feedbacks = ClassFeedback.objects.filter(teacher_id_q).order_by('-created_at')[:100]
        data = [{
            'id': f.id,
            'subject': f.subject,
            'date_of_class': format_dt(f.date_of_class),
            'start_time': format_dt(f.start_time),
            'end_time': format_dt(f.end_time),
            'entry_time': f.entry_time or None,
            'exit_time': f.exit_time or None,
            'chapter_name': f.chapter_name or 'N/A',
            'topics': f.topics or [],
            'average_score': f.average_score,
            'responses': f.responses,
            'student_name': f.student.username if f.student else 'Unknown',
            'student_class': str(f.student.class_level) if f.student and f.student.class_level else 'N/A',
            'student_center': str(f.student.centre_name) if f.student and f.student.centre_name else 'N/A',
            'student_exam_tag': str(f.student.exam_tag_name) if f.student and f.student.exam_tag_name else 'N/A',
            'created_at': format_dt(f.created_at)
        } for f in feedbacks]
        return response.Response(data)

    return response.Response([])


@api_view(['GET'])
@permission_classes([permissions.IsAuthenticated])
def get_teacher_performance_analytics(request):
    """
    Returns comprehensive performance analytics for the logged-in teacher:
    - Batch-wise feedback rating & student counts
    - Centre-wise breakdown
    - 30-day rating trend
    - Doubt resolution stats
    - Subject-wise rating breakdown
    """
    from api.models import Doubt, ClassFeedback, CustomUser
    from django.db.models import Q, Avg, Count
    from collections import defaultdict
    from django.utils import timezone
    import datetime

    user = request.user

    # Build teacher identity query for ClassFeedback
    full_name = f"{user.first_name} {user.last_name}".strip()
    teacher_id_q = (
        Q(teacher_id=str(user.pk)) |
        Q(teacher_id__iexact=user.email) |
        Q(teacher_id__iexact=user.username)
    )
    if full_name:
        teacher_id_q |= Q(teacher_name__iexact=full_name)

    # Fetch all feedbacks for this teacher
    feedbacks = list(ClassFeedback.objects.filter(teacher_id_q).select_related('student').values(
        'average_score', 'subject', 'date_of_class', 'created_at',
        'student__assigned_batch', 'student__centre_name', 'student__centre_code',
        'chapter_name', 'responses'
    ))

    # --- Batch-wise breakdown ---
    batch_map = defaultdict(lambda: {'scores': [], 'students': set(), 'count': 0})
    for fb in feedbacks:
        batch = fb.get('student__assigned_batch') or 'Unknown Batch'
        batch_map[batch]['scores'].append(fb['average_score'] or 0)
        batch_map[batch]['count'] += 1

    batch_data = []
    for batch, info in sorted(batch_map.items()):
        avg = round(sum(info['scores']) / len(info['scores']), 2) if info['scores'] else 0
        batch_data.append({
            'batch': batch,
            'avg_rating': avg,
            'feedback_count': info['count'],
        })
    batch_data.sort(key=lambda x: x['avg_rating'], reverse=True)

    # --- Centre-wise breakdown ---
    centre_map = defaultdict(lambda: {'scores': [], 'count': 0})
    for fb in feedbacks:
        centre = fb.get('student__centre_name') or fb.get('student__centre_code') or 'Main Centre'
        centre_map[centre]['scores'].append(fb['average_score'] or 0)
        centre_map[centre]['count'] += 1

    centre_data = []
    for centre, info in sorted(centre_map.items()):
        avg = round(sum(info['scores']) / len(info['scores']), 2) if info['scores'] else 0
        centre_data.append({
            'centre': centre,
            'avg_rating': avg,
            'feedback_count': info['count'],
        })
    centre_data.sort(key=lambda x: x['avg_rating'], reverse=True)

    # --- Subject-wise breakdown ---
    subject_map = defaultdict(lambda: {'scores': [], 'count': 0})
    for fb in feedbacks:
        subj = fb.get('subject') or 'Unknown'
        subject_map[subj]['scores'].append(fb['average_score'] or 0)
        subject_map[subj]['count'] += 1

    subject_data = []
    for subj, info in sorted(subject_map.items()):
        avg = round(sum(info['scores']) / len(info['scores']), 2) if info['scores'] else 0
        subject_data.append({
            'subject': subj,
            'avg_rating': avg,
            'feedback_count': info['count'],
        })
    subject_data.sort(key=lambda x: x['avg_rating'], reverse=True)

    # --- 30-day rating trend (daily averages) ---
    today = timezone.now().date()
    trend_map = defaultdict(list)
    for fb in feedbacks:
        date_val = fb.get('date_of_class') or (fb.get('created_at').date() if fb.get('created_at') else None)
        if date_val:
            if isinstance(date_val, str):
                try:
                    date_val = datetime.date.fromisoformat(date_val)
                except Exception:
                    continue
            delta = (today - date_val).days
            if 0 <= delta <= 30:
                trend_map[date_val.isoformat()].append(fb['average_score'] or 0)

    rating_trend = []
    for i in range(30, -1, -1):
        d = today - datetime.timedelta(days=i)
        key = d.isoformat()
        scores = trend_map.get(key, [])
        avg = round(sum(scores) / len(scores), 2) if scores else None
        rating_trend.append({'date': key, 'avg_rating': avg, 'count': len(scores)})

    # --- Doubt stats ---
    doubt_q = Q(teacher_id=str(user.pk)) | Q(teacher_id__iexact=user.email) | Q(teacher_id__iexact=user.username)
    if full_name:
        doubt_q |= Q(teacher_name__iexact=full_name)

    doubts_qs = Doubt.objects.filter(doubt_q)
    total_doubts = doubts_qs.count()
    resolved_doubts = doubts_qs.filter(status='Resolved').count()
    pending_doubts = doubts_qs.filter(status='Assign').count()
    unassigned_doubts = doubts_qs.filter(status='Unassigned').count()
    rejected_doubts = doubts_qs.filter(status='Rejected').count()

    # Subject-wise doubt count
    doubt_by_subject = defaultdict(int)
    for d in doubts_qs.values('subject'):
        doubt_by_subject[d['subject'] or 'Unknown'] += 1
    doubt_subject_data = [{'subject': k, 'count': v} for k, v in sorted(doubt_by_subject.items(), key=lambda x: -x[1])]

    # --- Overall metrics ---
    total_feedbacks = len(feedbacks)
    overall_rating = round(sum(fb['average_score'] or 0 for fb in feedbacks) / total_feedbacks, 2) if total_feedbacks else 0

    # Count students in the DB that match teacher's batches/centres
    # Get teacher's known batches from feedback
    teacher_batches = list(batch_map.keys())
    teacher_centres = list(centre_map.keys())

    # Count students per batch
    student_batch_counts = {}
    for batch in teacher_batches:
        if batch and batch != 'Unknown Batch':
            count = CustomUser.objects.filter(
                user_type='student',
                assigned_batch__icontains=batch
            ).count()
            student_batch_counts[batch] = count

    # Count students per centre
    student_centre_counts = {}
    for centre in teacher_centres:
        if centre and centre not in ('Main Centre',):
            count = CustomUser.objects.filter(
                user_type='student',
                centre_name__icontains=centre
            ).count()
            student_centre_counts[centre] = count

    # Merge student counts into batch_data and centre_data
    for item in batch_data:
        item['student_count'] = student_batch_counts.get(item['batch'], 0)
    for item in centre_data:
        item['student_count'] = student_centre_counts.get(item['centre'], 0)

    return response.Response({
        'overall': {
            'avg_rating': overall_rating,
            'total_feedbacks': total_feedbacks,
            'total_doubts': total_doubts,
            'resolved_doubts': resolved_doubts,
            'pending_doubts': pending_doubts,
            'unassigned_doubts': unassigned_doubts,
            'rejected_doubts': rejected_doubts,
            'resolution_rate': round((resolved_doubts / total_doubts * 100), 1) if total_doubts else 0,
        },
        'batch_data': batch_data,
        'centre_data': centre_data,
        'subject_data': subject_data,
        'rating_trend': rating_trend,
        'doubt_by_subject': doubt_subject_data,
    }, status=200)


@api_view(['GET'])
@permission_classes([permissions.IsAuthenticated])
def get_teacher_notifications(request):
    """
    Returns aggregated dynamic real-time notifications for the logged-in teacher:
    - Institutional Notices & Memos (from Notice model)
    - Assigned & Pending Doubts (from Doubt model)
    - Recent Student Class Feedbacks (from ClassFeedback model)
    """
    from api.models import Notice, Doubt, ClassFeedback
    from django.db.models import Q
    from django.utils import timezone
    import datetime

    user = request.user
    full_name = f"{user.first_name} {user.last_name}".strip()
    first_name = (user.first_name or '').strip()

    def format_rel_time(dt):
        if not dt:
            return 'Recently'
        now = timezone.now()
        if isinstance(dt, str):
            try:
                dt = datetime.datetime.fromisoformat(dt)
            except Exception:
                return 'Recently'
        if isinstance(dt, datetime.date) and not isinstance(dt, datetime.datetime):
            dt = datetime.datetime.combine(dt, datetime.time.min)
        if timezone.is_aware(dt) and timezone.is_naive(now):
            dt = timezone.make_naive(dt)
        elif timezone.is_naive(dt) and timezone.is_aware(now):
            dt = timezone.make_aware(dt)
        diff = now - dt
        secs = int(diff.total_seconds())
        if secs < 0:
            return 'Just now'
        if secs < 60:
            return 'Just now'
        elif secs < 3600:
            m = secs // 60
            return f"{m} min{'s' if m > 1 else ''} ago"
        elif secs < 86400:
            h = secs // 3600
            return f"{h} hour{'s' if h > 1 else ''} ago"
        elif secs < 604800:
            d = secs // 86400
            return f"{d} day{'s' if d > 1 else ''} ago"
        else:
            return dt.strftime("%b %d, %Y")

    notifications = []

    # 1. Institutional Notices
    try:
        notices = Notice.objects.filter(
            Q(is_general=True) | Q(user__isnull=True) | Q(user=user)
        ).order_by('-id')[:20]

        for n in notices:
            cat_upper = (n.category or 'ADMIN').upper()
            if cat_upper in ['EXAMS', 'RESOURCES', 'WORKSHOP']:
                tab_cat = 'ACADEMIC'
            elif cat_upper in ['SYSTEM']:
                tab_cat = 'SYSTEM'
            else:
                tab_cat = 'MEMO'

            n_type = 'warn' if cat_upper == 'SYSTEM' else 'memo' if cat_upper == 'ADMIN' else 'info'
            created_dt = getattr(n, 'date', None) or timezone.now().date()
            iso_str = created_dt.isoformat() if hasattr(created_dt, 'isoformat') else str(created_dt)

            notifications.append({
                'id': f"notice-{n.id}",
                'type': n_type,
                'category': tab_cat,
                'title': n.title or 'Institutional Notice',
                'msg': n.content or '',
                'time': format_rel_time(created_dt),
                'timestamp': iso_str,
                'badge': n.category or 'Notice',
                'link': n.link or '',
                'attachment': n.attachment or '',
                'source': 'notice'
            })
    except Exception as e:
        print("[get_teacher_notifications] Error fetching notices:", e)

    # 2. Assigned / Pending Doubts for this teacher (or recent unassigned/pending doubts)
    try:
        doubt_q = (
            Q(teacher_id=str(user.pk)) |
            Q(teacher_id__iexact=user.email) |
            Q(teacher_id__iexact=user.username)
        )
        if full_name:
            doubt_q |= Q(teacher_name__iexact=full_name) | Q(teacher_name__icontains=full_name)
        if first_name and len(first_name) >= 3:
            doubt_q |= Q(teacher_name__icontains=first_name)

        teacher_doubts = list(Doubt.objects.filter(doubt_q).order_by('-id')[:20])

        # If few doubts assigned directly, include recent active doubts in queue
        if len(teacher_doubts) < 5:
            existing_ids = {d.id for d in teacher_doubts}
            extra_doubts = Doubt.objects.filter(status__in=['Assign', 'Unassigned']).exclude(id__in=existing_ids).order_by('-id')[:10]
            teacher_doubts.extend(extra_doubts)

        for d in teacher_doubts:
            dt = getattr(d, 'date', None) or getattr(d, 'assign_date', None) or getattr(d, 'created_at', None) or timezone.now()
            iso_str = dt.isoformat() if hasattr(dt, 'isoformat') else str(dt)

            if d.status == 'Assign':
                d_type = 'warn'
                status_label = 'Pending Action'
            elif d.status == 'Resolved':
                d_type = 'success'
                status_label = 'Resolved'
            elif d.status == 'Rejected':
                d_type = 'warn'
                status_label = 'Rejected'
            else:
                d_type = 'memo'
                status_label = d.status or 'Active'

            desc = getattr(d, 'description', '') or getattr(d, 'question', '') or 'Doubt question submitted'
            snippet = str(desc)[:120]
            if len(str(desc)) > 120:
                snippet += '...'

            student_info = []
            if getattr(d, 'student_name', None):
                student_info.append(d.student_name)
            if getattr(d, 'centre_name', None):
                student_info.append(d.centre_name)
            if getattr(d, 'student_class', None):
                student_info.append(f"Class {d.student_class}")
            st_str = " · ".join(student_info) if student_info else "Student"

            notifications.append({
                'id': f"doubt-{d.id}",
                'type': d_type,
                'category': 'ACADEMIC',
                'title': f"Doubt {status_label}: {d.subject or 'Subject'} ({getattr(d, 'category', 'General')})",
                'msg': f"{st_str}: \"{snippet}\"",
                'time': format_rel_time(dt),
                'timestamp': iso_str,
                'badge': f"Doubt: {d.status or 'New'}",
                'source': 'doubt'
            })
    except Exception as e:
        print("[get_teacher_notifications] Error fetching doubts:", e)

    # 3. Class Feedbacks received
    try:
        feedback_q = (
            Q(teacher_id=str(user.pk)) |
            Q(teacher_id__iexact=user.email) |
            Q(teacher_id__iexact=user.username)
        )
        if full_name:
            feedback_q |= Q(teacher_name__iexact=full_name) | Q(teacher_name__icontains=full_name)
        if first_name and len(first_name) >= 3:
            feedback_q |= Q(teacher_name__icontains=first_name)

        feedbacks = list(ClassFeedback.objects.filter(feedback_q).select_related('student').order_by('-id')[:20])
        
        # If few feedbacks for this specific teacher, include recent institutional feedback
        if len(feedbacks) < 3:
            existing_ids = {f.id for f in feedbacks}
            extra_feedbacks = ClassFeedback.objects.exclude(id__in=existing_ids).select_related('student').order_by('-id')[:5]
            feedbacks.extend(extra_feedbacks)

        for fb in feedbacks:
            dt = getattr(fb, 'created_at', None) or timezone.now()
            iso_str = dt.isoformat() if hasattr(dt, 'isoformat') else str(dt)
            score = fb.average_score or 0

            fb_type = 'success' if score >= 4 else 'info' if score >= 3 else 'warn'
            batch_str = fb.student.assigned_batch if fb.student and fb.student.assigned_batch else 'Batch'
            centre_str = fb.student.centre_name if fb.student and fb.student.centre_name else 'Centre'

            notifications.append({
                'id': f"feedback-{fb.id}",
                'type': fb_type,
                'category': 'ACADEMIC',
                'title': f"Class Feedback Logged ({score}★)",
                'msg': f"Feedback for {fb.subject or 'Subject'} ({fb.chapter_name or 'Class'}) conducted on {fb.date_of_class or 'recent session'} for {centre_str} [{batch_str}].",
                'time': format_rel_time(dt),
                'timestamp': iso_str,
                'badge': f"{score}★ Rating",
                'source': 'feedback'
            })
    except Exception as e:
        print("[get_teacher_notifications] Error fetching feedbacks:", e)

    # Sort all notifications descending by timestamp
    notifications.sort(key=lambda x: x.get('timestamp', ''), reverse=True)

    return response.Response({
        'notifications': notifications,
        'count': len(notifications)
    }, status=200)




@api_view(['POST'])
@permission_classes([permissions.IsAuthenticated])
def export_student_activity_excel(request):
    """
    High-performance bulk export for Student Activity.
    Processes thousands of students in a single pass using MongoDB bulk aggregations,
    generating the Excel file in seconds instead of thousands of individual HTTP requests.
    """
    user = request.user
    if user.user_type not in ['superadmin', 'admin', 'teacher', 'faculty', 'staff']:
        return response.Response({"error": "Unauthorized"}, status=403)

    students_data = request.data.get('students', [])
    if not students_data or not isinstance(students_data, list):
        return response.Response({"error": "No students provided for export"}, status=400)

    from django.db.models import Q
    from django.contrib.auth import get_user_model
    from django.core.cache import cache
    from django.http import HttpResponse
    from collections import defaultdict
    from datetime import datetime
    import openpyxl
    import io
    from .db_utils import get_db
    from centres.models import Centre
    from tests.models import Test

    User = get_user_model()
    db = get_db()
    if db is None:
        return response.Response({"error": "Database unavailable"}, status=500)

    # 1. Collect admission numbers
    adm_list = [str(s.get('admission_number') or '').strip() for s in students_data if s.get('admission_number')]
    
    # 2. Bulk fetch local user records
    user_qs = list(User.objects.filter(
        Q(admission_number__in=adm_list) | Q(username__in=adm_list)
    ).values('_id', 'username', 'admission_number', 'centre_code', 'centre_name', 'class_level_id', 'target_exam_id', 'session_id'))

    user_by_adm = {}
    uids = []
    usernames = []
    for u in user_qs:
        uid = u['_id']
        uids.append(uid)
        uname = u.get('username')
        if uname:
            usernames.append(uname)
            user_by_adm[uname.upper().strip()] = u
        adm = u.get('admission_number')
        if adm:
            user_by_adm[adm.upper().strip()] = u

    # 3. Bulk MongoDB Aggregations
    # a. Logins
    login_map = {}
    if usernames:
        login_res = list(db['api_loginlog'].aggregate([
            {'$match': {'username': {'$in': usernames}}},
            {'$group': {'_id': '$username', 'count': {'$sum': 1}}}
        ]))
        login_map = {item['_id']: item['count'] for item in login_res}

    # b. Test submissions
    sub_map = {}
    if uids:
        sub_res = list(db['tests_testsubmission'].aggregate([
            {'$match': {'student_id': {'$in': uids}}},
            {'$group': {'_id': '$student_id', 'tests_taken': {'$sum': 1}, 'time_spent': {'$sum': '$time_spent'}}}
        ]))
        sub_map = {str(item['_id']): item for item in sub_res}

    # c. User activity meta (last active & videos watched)
    act_meta_map = {}
    if uids:
        act_meta_res = list(db['api_useractivitylog'].aggregate([
            {'$match': {'user_id': {'$in': uids}}},
            {'$group': {
                '_id': '$user_id',
                'last_active': {'$max': '$timestamp'},
                'videos': {'$addToSet': {'$cond': [{'$in': ['$activity_type', ['video_complete', 'video_play']]}, '$metadata.video_id', None]}}
            }}
        ]))
        for item in act_meta_res:
            vids = {v for v in item.get('videos', []) if v}
            act_meta_map[str(item['_id'])] = {
                'last_active': item.get('last_active'),
                'videos_watched': len(vids)
            }

    # d. Heartbeat durations grouped by tab
    user_tab_seconds = defaultdict(lambda: defaultdict(int))
    all_tab_names = set()
    if uids:
        heartbeats = list(db['api_useractivitylog'].aggregate([
            {'$match': {'user_id': {'$in': uids}, 'activity_type': 'heartbeat'}},
            {'$group': {
                '_id': {'user_id': '$user_id', 'path': '$path'},
                'duration': {'$sum': '$duration'}
            }}
        ]))
        for h in heartbeats:
            uid_str = str(h['_id']['user_id'])
            path = h['_id'].get('path') or ''
            tab = path.replace('StudentPortal/', '').split('/')[0] if path else 'Dashboard'
            if not tab:
                tab = 'Portal'
            user_tab_seconds[uid_str][tab] += int(h.get('duration') or 0)
            all_tab_names.add(tab)

    priority_order = [
        'Dashboard', 'Nexus Hub', 'My Profile', 'Classes', 'Attendance', 
        'Exams', 'Results', 'Study Materials', 'Video Content', 'DPP Questions',
        'Notes', 'Scholarlab', 'Performance', 'SWOT Analysis', 'Advanced Analytics',
        'Study Planner', 'Doubts', 'Notice Board', 'Grievances'
    ]
    sorted_tabs = [t for t in priority_order if t in all_tab_names] + sorted([t for t in all_tab_names if t not in priority_order])

    # Memoizer for eligible test count
    test_count_cache = {}
    def get_eligible_test_count(centre_name, centre_code, class_level_id, target_exam_id, session_id):
        key = (centre_name or '', centre_code or '', class_level_id, target_exam_id, session_id)
        if key in test_count_cache:
            return test_count_cache[key]
        c_code = str(centre_code or '').lower().strip()
        c_name = str(centre_name or '').lower().strip()
        centre_test_ids = []
        if c_code or c_name:
            matching_ids = list(Centre.objects.filter(Q(code__iexact=c_code) | Q(name__iexact=c_name)).values_list('_id', flat=True))
            if matching_ids:
                centre_test_ids = list(Test.objects.filter(centres__in=matching_ids).values_list('pk', flat=True))
        if class_level_id:
            qs = Test.objects.filter(class_level_id=class_level_id)
        else:
            qs = Test.objects.filter(class_level__isnull=True)
        if target_exam_id:
            te_ids = list(Test.objects.filter(target_exams=target_exam_id).values_list('pk', flat=True))
            qs = qs.filter(pk__in=te_ids)
        if session_id:
            s_ids = list(Test.objects.filter(sessions=session_id).values_list('pk', flat=True))
            qs = qs.filter(Q(exam_type__name__icontains='STUDY PLANNER') | Q(exam_type__name__icontains='STUDY_PLANNER') | Q(session_id=session_id) | Q(pk__in=s_ids))
        acad_ids = list(qs.values_list('pk', flat=True))
        cnt = len(set(str(pk) for pk in centre_test_ids) & set(str(pk) for pk in acad_ids))
        test_count_cache[key] = cnt
        return cnt

    def format_date(dt):
        if not dt:
            return 'Never'
        if hasattr(dt, 'strftime'):
            return dt.strftime('%d/%m/%Y, %I:%M:%S %p').lower()
        return str(dt)

    # 4. Generate Excel Sheet with OpenPyXL
    wb = openpyxl.Workbook(write_only=True)
    ws = wb.create_sheet('Student Activity')

    base_headers = [
        'Name', 'Enrolment No', 'Mobile No', 'Class', 'Course', 'Centre',
        'Total App Login', 'Video Watched', 'Test Taken', 'Attendance',
        'Study Time (minutes)', 'Last Active'
    ]
    tab_headers = []
    for tab in sorted_tabs:
        tab_headers.append(f"{tab} - Minutes")
        tab_headers.append(f"{tab} - Percentage")

    ws.append(base_headers + tab_headers)

    for student in students_data:
        adm = str(student.get('admission_number') or '').strip().upper()
        name = student.get('name') or 'Unknown'
        mobile = student.get('mobile') or ''
        cls = student.get('class_name') or ''
        course = student.get('course_name') or ''
        centre = student.get('centre') or ''

        # Match user
        user_record = user_by_adm.get(adm)
        uid_str = str(user_record['_id']) if user_record else None
        uname = user_record.get('username') if user_record else None

        # Logins
        login_count = 0
        if uname and uname in login_map:
            login_count = login_map[uname]
        elif adm in login_map:
            login_count = login_map[adm]

        # Activity metadata
        act_info = act_meta_map.get(uid_str, {})
        videos_watched = act_info.get('videos_watched', 0)
        last_active = format_date(act_info.get('last_active'))

        # Tests
        sub_info = sub_map.get(uid_str, {})
        tests_taken = sub_info.get('tests_taken', 0)
        tests_time = sub_info.get('time_spent', 0)
        total_tests = 0
        if user_record:
            total_tests = get_eligible_test_count(
                user_record.get('centre_name'),
                user_record.get('centre_code'),
                user_record.get('class_level_id'),
                user_record.get('target_exam_id'),
                user_record.get('session_id')
            )
        test_str = f"{tests_taken}/{total_tests}"

        # Attendance
        attendance = student.get('attendance')
        if not attendance:
            erp_id = student.get('erp_id')
            if erp_id:
                cached_att = cache.get(f"att_summary_{erp_id}")
                if cached_att and isinstance(cached_att, (list, tuple)) and len(cached_att) >= 2:
                    attendance = f"{cached_att[0]}/{cached_att[1]}"
        if not attendance:
            attendance = '-'

        # Tabs & Study Time
        student_tabs = user_tab_seconds.get(uid_str, {})
        heartbeat_secs = sum(student_tabs.values())
        total_seconds = heartbeat_secs + tests_time
        total_minutes = round(total_seconds / 60.0, 1)

        row = [
            name, adm, mobile, cls, course, centre,
            login_count, videos_watched, test_str, attendance,
            total_minutes, last_active
        ]

        # Tab columns
        for tab in sorted_tabs:
            tab_secs = student_tabs.get(tab, 0)
            if tab == 'Exams' and tests_time > 0 and 'Exams' not in student_tabs:
                tab_secs = tests_time
            tab_mins = round(tab_secs / 60.0, 1)
            pct_str = f"{round((tab_secs / total_seconds) * 100, 1)}%" if total_seconds > 0 else "0%"
            row.append(tab_mins)
            row.append(pct_str)

        ws.append(row)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    filename = f"Student_Activity_{datetime.now().strftime('%Y-%m-%d')}.xlsx"
    response_obj = HttpResponse(
        buf.getvalue(),
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response_obj['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response_obj
