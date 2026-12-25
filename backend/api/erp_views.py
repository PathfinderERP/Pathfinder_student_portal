from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
import requests
import os
import threading
from django.core.cache import cache
from django.db import close_old_connections
from master_data.models import Session, ClassLevel, TargetExam
from .models import CustomUser


def _get_erp_url():
    """Returns the cleaned ERP API URL from env or default."""
    url = os.getenv('ERP_API_URL') or 'https://pfndrerp.in'
    return url.strip().rstrip('/')

def debug_log(msg):
    log_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'erp_debug.log')
    try:
        with open(log_path, 'a') as f:
            f.write(f"{msg}\n")
    except:
        pass

def _get_erp_admin_token(force_refresh=False):
    """
    Resilient admin token fetch. 
    Intentionally uses a longer timeout specifically for the login handshake.
    """
    cache_key = 'erp_admin_auth_token_v6'
    
    if not force_refresh:
        token = cache.get(cache_key)
        if token:
            debug_log("[TOKEN] Serving token from cache")
            return token

    # CRITICAL: These must be set in Render dashboard environment variables!
    erp_url = _get_erp_url()
    admin_email = os.getenv('ERP_ADMIN_EMAIL', 'atanu@gmail.com')
    admin_pass = os.getenv('ERP_ADMIN_PASSWORD', '000000')

    debug_log(f"[TOKEN] Attempting login for {admin_email} at {erp_url}")
    try:
        # 60s timeout — Render-hosted ERP has long cold-start wake times
        resp = requests.post(
            f"{erp_url}/api/superAdmin/login",
            json={"email": admin_email, "password": admin_pass},
            timeout=60
        )
        debug_log(f"[TOKEN] Login response status: {resp.status_code}")
        if resp.status_code == 200:
            token = resp.json().get('token')
            if token:
                debug_log("[TOKEN] Token obtained successfully")
                cache.set(cache_key, token, 86400) # 24 Hours
                return token
        else:
            debug_log(f"[TOKEN] Login failed: {resp.status_code} - {resp.text[:100]}")
    except Exception as e:
        debug_log(f"[TOKEN] Login exception: {e}")
    return None

def _is_profile_rich(data):
    """Checks if the given ERP data contains actual profile details beyond placeholders."""
    if not isinstance(data, dict): return False
    
    # Strategy 1/2 shape: data.get('student') might be None, so we use (data.get('student') or {}).get(...)
    student_obj = data.get('student') or {}
    details = student_obj.get('studentsDetails', [])
    if not details and isinstance(data.get('studentsDetails'), list):
        details = data['studentsDetails']

    if not details: return False
    d = details[0]
    
    # Check if we have real values for key fields
    # We ignore placeholders like '—', 'Loading...', 'Student', or empty strings
    check_fields = ['mobileNum', 'studentName', 'schoolName', 'address']
    real_count = 0
    for field in check_fields:
        val = str(d.get(field) or '').strip()
        if val and val not in ['—', 'Loading...', 'Student', 'student', 'undefined', 'null', 'Syncing...']:
            real_count += 1
            
    # If we have at least 1 real field (e.g. Name), consider it decent enough to show
    # We previously required 2, but 1 is fine for a fast initial UI
    return real_count >= 1

_MEMORY_CACHE = {}

def get_student_lookup_index(force_refresh=False, block=True):
    """
    Best Algorithm: O(1) Hash Map lookup instead of O(N) list iteration.
    Indexes all students by Email and Admission ID for instant retrieval.
    """
    index_key = 'erp_student_lookup_index_v1'
    global _MEMORY_CACHE

    if force_refresh:
        cache.delete(index_key)
        cache.delete('erp_centre_student_index_v1')
        _MEMORY_CACHE.clear()

    if not force_refresh and index_key in _MEMORY_CACHE:
        return _MEMORY_CACHE[index_key]

    index = cache.get(index_key)
    if index and not force_refresh:
        _MEMORY_CACHE[index_key] = index
        return index

    # helper for mass data fetch (reused by view and here)
    bulk_cache = _fetch_all_students_erp(force_refresh=force_refresh, block=block)
    if not bulk_cache or not isinstance(bulk_cache, list): return None

    print(f"[ERP] O(1) Indexing {len(bulk_cache)} records for high-performance lookup...")
    idx = {}
    centre_idx = {}  # centre name (UPPER) -> set of dedupe ids
    # Helper to rank ERP records so ACTIVE & populated records always beat INACTIVE/DEACTIVE ones
    def _record_priority(r):
        if not r:
            return (-1, -1, -1)
        status_str = str(r.get('admissionStatus') or '').strip().upper()
        is_active = 1 if status_str == 'ACTIVE' else 0
        sa = r.get('sectionAllotment', {}) or {}
        has_sections = 1 if (sa.get('examSection') or sa.get('studySection')) else 0
        has_populated_meta = 1 if (isinstance(r.get('examTag'), dict) and isinstance(r.get('class'), dict)) else 0
        return (is_active, has_sections, has_populated_meta)

    for record in bulk_cache:
        # Index by Admission Number (Normalizes to Upper/Strip)
        adm_no = str(record.get('admissionNumber') or '').strip().upper()
        if adm_no:
            key = f"adm_{adm_no}"
            if key not in idx or _record_priority(record) > _record_priority(idx[key]):
                idx[key] = record

        # Index by Student Emails (Normalizes to Lower/Strip)
        student_obj = record.get('student') or {}
        details = student_obj.get('studentsDetails', [])
        em = ''
        for d in details:
            email = str(d.get('studentEmail') or '').strip().lower()
            if email:
                if not em:
                    em = email
                key = f"email_{email}"
                if key not in idx or _record_priority(record) > _record_priority(idx[key]):
                    idx[key] = record

        # Centre-keyed reverse index (stored under a SEPARATE cache key so existing
        # callers that iterate `idx.values()` expecting dicts are unaffected).
        c_raw = record.get('centre')
        if not c_raw:
            v = record.get('venue')
            c_raw = (v.get('centreName') or v.get('name')) if isinstance(v, dict) else v
        s_centre = str(c_raw or '').upper().strip()
        if s_centre:
            dedupe_id = adm_no or em
            if dedupe_id:
                bucket = centre_idx.get(s_centre)
                if bucket is None:
                    bucket = set()
                    centre_idx[s_centre] = bucket
                bucket.add(dedupe_id)

    cache.set(index_key, idx, 3600) # 1 hour index life
    cache.set('erp_centre_student_index_v1', centre_idx, 3600)
    return idx


def get_centre_student_index(force_refresh=False, block=True):
    """Return {CENTRE_NAME_UPPER: set(dedupe_id)} for fast roster computation.

    Side-effect of get_student_lookup_index — call that to (re)build both indexes.
    """
    global _MEMORY_CACHE
    c_key = 'erp_centre_student_index_v1'
    if not force_refresh and c_key in _MEMORY_CACHE:
        return _MEMORY_CACHE[c_key]

    centre_idx = cache.get(c_key)
    if centre_idx is not None and not force_refresh:
        _MEMORY_CACHE[c_key] = centre_idx
        return centre_idx
    
    get_student_lookup_index(force_refresh=force_refresh, block=block)
    
    res = cache.get(c_key) or {}
    _MEMORY_CACHE[c_key] = res
    return res

def _fetch_all_students_erp(force_refresh=False, block=True):
    """Fetch full ERP student list.

    When `block=False` and the cache is cold, return an empty list immediately
    and spawn a background thread to populate the cache. This keeps caller
    request latency O(ms) even if ERP is in cold-start (90s timeout).
    """
    CACHE_KEY = 'erp_all_students_v1'
    if not force_refresh:
        cached = cache.get(CACHE_KEY)
        if cached is not None: return cached

    if not block:
        # Cache cold and caller refuses to wait — fire-and-forget refresh.
        lock_key = f"{CACHE_KEY}_bg_lock"
        if cache.add(lock_key, '1', 120):  # 2 min dedupe window
            def _bg():
                try:
                    close_old_connections()
                    _fetch_all_students_erp(force_refresh=True, block=True)
                except Exception as e:
                    print(f"[ERP SYNC BG ERROR] {e}")
                finally:
                    cache.delete(lock_key)
                    close_old_connections()
            t = threading.Thread(target=_bg, daemon=True)
            t.start()
        return []

    try:
        erp_url = _get_erp_url()
        erp_token = _get_erp_admin_token(force_refresh=force_refresh)

        if not erp_token: return []

        print(f"[ERP SYNC] Fetching FRESH data for {CACHE_KEY} (Forced: {force_refresh})...")
        resp = requests.get(
            f"{erp_url}/api/admission",
            headers={"Authorization": f"Bearer {erp_token}"},
            timeout=90
        )

        if resp.status_code == 200:
            data = resp.json()
            final_data = []
            if isinstance(data, dict):
                final_data = data.get('data') or data.get('admissions') or data.get('students') or []
            elif isinstance(data, list):
                final_data = data

            if final_data:
                cache.set(CACHE_KEY, final_data, 86400)
                return final_data
    except Exception as e:
        print(f"[ERP SYNC ERROR] {e}")
    return []

def _perform_background_erp_sync(user_id, search_email, student_cache_key, force_refresh):
    """Background task to fetch ERP data and update local DB/Cache."""
    from django.contrib.auth import get_user_model
    User = get_user_model()
    
    # Critical: Close old connections in new thread to avoid "InterfaceError: connection already closed"
    close_old_connections()
    
    try:
        user = User.objects.get(pk=user_id)
        erp_url = _get_erp_url()
        admin_token = _get_erp_admin_token()
        
        if not admin_token: return

        print(f"[BG-SYNC] Starting background sync for {search_email}...")
        
        # 1. Targeted Email Search
        resp = requests.get(f"{erp_url}/api/admission?studentEmail={search_email}", 
                            headers={"Authorization": f"Bearer {admin_token}"}, timeout=60)
        
        def _pick_best_email_match(candidates):
            best = None
            best_score = (-1, -1)
            for cand in candidates:
                student_obj = (cand or {}).get('student') or {}
                details = student_obj.get('studentsDetails', [])
                if any(d and str(d.get('studentEmail') or '').strip().lower() == search_email for d in details):
                    is_active = 1 if str((cand or {}).get('admissionStatus') or '').strip().upper() == 'ACTIVE' else 0
                    has_meta = 1 if isinstance((cand or {}).get('examTag'), dict) else 0
                    score = (is_active, has_meta)
                    if best is None or score > best_score:
                        best = cand
                        best_score = score
            return best

        target_record = None
        if resp.status_code == 200:
            data = resp.json()
            if isinstance(data, list) and len(data) > 0:
                target_record = _pick_best_email_match(data)
            elif isinstance(data, dict):
                potential_record = data.get('student') or data
                if potential_record:
                    target_record = _pick_best_email_match([potential_record])
        
        # 2. Fallback to Global Sync if target not found
        if not target_record:
            all_students = _fetch_all_students_erp(force_refresh=force_refresh)
            target_record = _pick_best_email_match(all_students)
        
        if target_record:
            _sync_user_to_erp(user, target_record)
            cache.set(student_cache_key, target_record, 600) # 10 min cache
            print(f"[BG-SYNC] Successfully updated data for {search_email}")
        else:
            print(f"[BG-SYNC] Could not find record for {search_email} in ERP")
            
    except Exception as e:
        print(f"[BG-SYNC-ERROR] {e}")
    finally:
        close_old_connections()

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def get_student_erp_data(request):
    """
    Fast per-student ERP data lookup with multi-strategy resilience.
    Now optimized to filter rich data from mass records if local cache is thin.
    OPTIMIZATION: Extended cache TTL from 300s to 3600s (1 hour) to reduce ERP calls.
    """
    user = request.user
    search_email = (user.email or user.username).strip().lower()
    search_username = user.username.strip().upper() 
    erp_url = _get_erp_url()
    force_refresh = request.GET.get('refresh') == 'true'

    student_cache_key = f"erp_student_data_v6_{user.pk}"
    lock_key = f"erp_sync_lock_{user.pk}"
    cached = cache.get(student_cache_key)

    # ── Strategy 1: Fast Cache Lookup ─────────────────────────────
    # Standard behavior: Return cache immediately for speed (now 1 hour TTL).
    # Force-Refresh behavior: Bypassing cache to perform blocking real-time sync.
    # OPTIMIZATION: Serving from cache avoids expensive ERP calls entirely
    if _is_profile_rich(cached) and not force_refresh:
        print(f"[ERP] Serving {search_email} from cache (avoiding expensive ERP call).")
        return Response(cached, status=200)

    # Strategy 2: High-Speed Index (Bypass if force_refresh, non-blocking)
    if not force_refresh:
        index = get_student_lookup_index(block=False)
        if index:
            match = index.get(f"email_{search_email}") or index.get(f"adm_{search_username}")
            if match:
                print(f"[ERP] Found {search_email} via Index.")
                _sync_user_to_erp(user, match)
                cache.set(student_cache_key, match, 300)
                return Response(match, status=200)

    # ── Strategy 3: Targeted Fetch (Only if NO cache/index exists) ─────────────
    # If we are here, we MUST block because we have zero data to show.
    if force_refresh:
        # Check lock to avoid parallel threads
        if cache.get(lock_key):
            if cached: return Response(cached, status=200)
            return Response({"status": "syncing", "message": "First-time enrichment in progress"}, status=202)

    # Strategy 3: Targeted Fetch (Non-blocking)
    if force_refresh:
        # Trigger the background sync instead of blocking the request
        cache.set(lock_key, True, 60) # 60s lock
        t = threading.Thread(
            target=_perform_background_erp_sync,
            args=(user.pk, search_email, student_cache_key, force_refresh),
            daemon=True
        )
        t.start()
        
        # Return whatever we have (even if it's stale) while background sync runs
        if cached:
            print(f"[ERP] Strategy 3: Started background sync. Serving stale cached data.")
            return Response(cached, status=200)
        else:
            print(f"[ERP] Strategy 3: Started background sync. No cached data, returning syncing status.")
            return Response({"status": "syncing", "message": "Enrichment started in background"}, status=202)
    
    # If we got here, it's either an initial load OR Strategy 3 failed
    if not force_refresh:
         print(f"[ERP] Strategy 2 MISS: No cached record for {search_email}. Returning fast pending state.")
    else:
         print(f"[ERP] Strategy 3 FAIL: Could not enrich {search_email} via API.")
    if cached:
        print(f"[ERP] Strategy 4: Serving best available cached data.")
        return Response(cached, status=200)

    print(f"[ERP] Strategy 4: Returning local mock (Sync Pending).")
    local_data = {
        "admissionNumber": user.username,
        "sectionAllotment": { "examSection": user.exam_section or "—", "studySection": user.study_section or "—", "omrCode": user.omr_code or "—", "rm": user.rm_code or "—" },
        "student": { "studentsDetails": [{ "studentEmail": user.email or search_email, "studentName": f"{user.first_name} {user.last_name}".strip() or "Student", "mobileNum": "—", "schoolName": "Syncing...", "board": "—" }], "guardians": [], "examSchema": [] },
        "course": { "courseName": "—", "courseSession": "—", "mode": "—" },
        "is_offline": True, "sync_status": "pending"
    }
    return Response(local_data, status=200)


def _sync_user_to_erp(user, admission_data):
    """Updates local user fields with fresh data from ERP."""
    if not isinstance(admission_data, dict): return
    
    try:
        has_changed = False

        # 0. Sync ERP Student ID (the authoritative MongoDB _id from the admission record)
        student_obj = admission_data.get('student') or {}
        new_erp_sid = str(student_obj.get('_id') or admission_data.get('_id') or '').strip()
        if new_erp_sid and user.erp_student_id != new_erp_sid:
            user.erp_student_id = new_erp_sid; has_changed = True
            print(f"[SYNC] Synced erp_student_id={new_erp_sid} for {user.username}")
        
        # 1. Sync Admission Number
        new_adm = admission_data.get('admissionNumber')
        if user.admission_number != new_adm:
            user.admission_number = new_adm; has_changed = True

        # 2. Sync Section/Codes
        sec = admission_data.get('sectionAllotment', {})
        if isinstance(sec, dict):
            new_es = sec.get('examSection')
            new_ss = sec.get('studySection')
            new_omr = sec.get('omrCode')
            new_rm = sec.get('rm')
            
            if user.exam_section != new_es: user.exam_section = new_es; has_changed = True
            if user.study_section != new_ss: user.study_section = new_ss; has_changed = True
            if user.omr_code != new_omr: user.omr_code = new_omr; has_changed = True
            if user.rm_code != new_rm: user.rm_code = new_rm; has_changed = True
        
        # 3. Sync Names
        student_obj = admission_data.get('student') or {}
        details_list = student_obj.get('studentsDetails', [])
        if details_list and isinstance(details_list, list) and len(details_list) > 0:
            details = details_list[0]
            name = details.get('studentName', '')
            if name:
                parts = name.strip().split(' ')
                f_name = parts[0]
                l_name = ' '.join(parts[1:]) if len(parts) > 1 else ''
                if user.first_name != f_name: user.first_name = f_name; has_changed = True
                if user.last_name != l_name: user.last_name = l_name; has_changed = True
                
        # 3.5 Sync Assigned Batch
        batches = student_obj.get('batches', [])
        if batches and isinstance(batches, list) and len(batches) > 0:
            new_batch = batches[0].get('batchName')
            if user.assigned_batch != new_batch:
                user.assigned_batch = new_batch
                has_changed = True
        
        # 4. Sync Centre Info
        venue = admission_data.get('venue') or admission_data.get('centre')
        if venue:
            new_cc = None
            new_cn = None
            if isinstance(venue, dict):
                new_cc = venue.get('centreCode') or venue.get('code')
                new_cn = venue.get('centreName') or venue.get('name')
            else:
                new_cn = str(venue)
                
            if user.centre_code != new_cc: user.centre_code = new_cc; has_changed = True
            if user.centre_name != new_cn: user.centre_name = new_cn; has_changed = True

        # 5. Sync Academic Metadata (Session, Class, Target Exam)
        # Session
        erp_session_name = admission_data.get('academicSession') or (admission_data.get('course') or {}).get('courseSession')
        if erp_session_name:
            session_obj = Session.objects.filter(name__iexact=erp_session_name).first()
            if session_obj and user.session_id != session_obj.id:
                user.session = session_obj; has_changed = True

        # Class
        class_info = admission_data.get('class', {})
        erp_class_id = class_info.get('_id')
        erp_class_name = class_info.get('name')
        
        # Fallback: check examSchema for class if not found in admissions
        if not erp_class_id and not erp_class_name:
            exam_schema = student_obj.get('examSchema', [])
            if isinstance(exam_schema, list) and len(exam_schema) > 0:
                # Get the first valid class from examSchema
                for ex in exam_schema:
                    if isinstance(ex, dict) and ex.get('class') and ex.get('class') != 'ALL CLASS':
                        erp_class_name = ex.get('class')
                        break
                        
        if erp_class_id or erp_class_name:
            class_obj = None
            if erp_class_id: class_obj = ClassLevel.objects.filter(erp_id=erp_class_id).first()
            if not class_obj and erp_class_name: class_obj = ClassLevel.objects.filter(name__iexact=erp_class_name).first()
            
            if class_obj and user.class_level_id != class_obj.id:
                user.class_level = class_obj; has_changed = True

        # Target Exam (Exam Tag)
        details = details_list[0] if details_list else {}
        
        # Priority 1: sessionExamCourse
        session_exam_course = student_obj.get('sessionExamCourse', [])
        exam_tag_raw = None
        if isinstance(session_exam_course, list) and len(session_exam_course) > 0:
            exam_tag_raw = session_exam_course[0].get('examTag')
            
        # Priority 2: examSchema
        if not exam_tag_raw:
            exam_schema = student_obj.get('examSchema', [])
            if isinstance(exam_schema, list) and len(exam_schema) > 0:
                exam_tag_raw = exam_schema[0].get('examName')
                
        # Priority 3: Fallback to root examTag
        if not exam_tag_raw:
            exam_tag_raw = details.get('examTag') or admission_data.get('examTag')

        erp_tag_id = None
        erp_tag_name = None
        if isinstance(exam_tag_raw, dict):
            erp_tag_id = exam_tag_raw.get('_id') or exam_tag_raw.get('id')
            erp_tag_name = exam_tag_raw.get('name') or exam_tag_raw.get('tagName')
        else:
            # If it's a string, check if it looks like an ObjectId or just a name
            if isinstance(exam_tag_raw, str) and len(exam_tag_raw) == 24 and all(c in '0123456789abcdefABCDEF' for c in exam_tag_raw):
                erp_tag_id = exam_tag_raw
            else:
                erp_tag_name = exam_tag_raw
                erp_tag_id = exam_tag_raw # Still keep as ID fallback for compatibility
            
        if erp_tag_id or erp_tag_name:
            tag_obj = None
            if erp_tag_name:
                # 1. Exact match (handles characters like '+' without Djongo regex escaping bugs)
                tag_obj = TargetExam.objects.filter(name=erp_tag_name).first()
                # 2. Case-insensitive query
                if not tag_obj:
                    tag_obj = TargetExam.objects.filter(name__iexact=erp_tag_name).first()
                # 3. In-memory lookup across TargetExam master data
                if not tag_obj:
                    norm_target = str(erp_tag_name).strip().upper()
                    for t in TargetExam.objects.all():
                        if t.name and t.name.strip().upper() == norm_target:
                            tag_obj = t
                            break
            if not tag_obj and erp_tag_id:
                tag_obj = TargetExam.objects.filter(erp_id=erp_tag_id).first()
            
            # Update user.target_exam whether we found a tag_obj or it is None
            if tag_obj:
                if user.target_exam_id != tag_obj.id:
                    user.target_exam = tag_obj; has_changed = True
            else:
                if user.target_exam_id is not None:
                    user.target_exam = None; has_changed = True

        # Always store the raw exam tag name string as a reliable fallback
        # (used by AI guardrails even if the FK lookup above fails)
        raw_name = erp_tag_name or (erp_tag_id if isinstance(erp_tag_id, str) else None)
        if raw_name and getattr(user, 'exam_tag_name', None) != raw_name:
            user.exam_tag_name = raw_name; has_changed = True

        # Extract Exam Instances
        exam_schema = student_obj.get('examSchema', [])
        if isinstance(exam_schema, list):
            instances = [ex.get('examName') for ex in exam_schema if isinstance(ex, dict) and ex.get('examName')]
            instances_str = ",".join(instances) if instances else ""
            if instances_str != getattr(user, 'exam_instance_names', ""):
                user.exam_instance_names = instances_str; has_changed = True

        if has_changed:
            user.save()
            # Invalidate middleware validation cache to ensure subsequent requests 
            # (like loading tests) use the fresh section data immediately.
            from django.core.cache import cache
            cache.delete(f"erp_validation_{user.pk}")
            print(f"[SYNC] User {user.username} updated and saved.")
        else:
            print(f"[SYNC] User {user.username} already up to date.")
    except Exception as e:
        print(f"[SYNC] Failed to sync user {user.username}: {e}")


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def get_all_students_erp_data(request):
    # Serve from cache unless a forced refresh is requested
    force_refresh = request.GET.get('refresh') in ['true', '1', 'True']
    data = _fetch_all_students_erp(force_refresh=force_refresh)
    return Response(data, status=200)


def sync_local_centres_with_erp(erp_data):
    """
    Syncs the ERP centre data to the local database Centre objects.
    Returns (created_count, updated_count)
    """
    from centres.models import Centre
    if not isinstance(erp_data, list):
        return 0, 0

    created_count = 0
    updated_count = 0

    for item in erp_data:
        if not isinstance(item, dict):
            continue
        code = item.get('enterCode') or item.get('code')
        if not code:
            code = f"{item.get('centreName')}_{item.get('state')}"
        if not code:
            continue

        name = item.get('centreName') or item.get('name') or "Unknown Centre"
        raw_address = item.get('address') or item.get('locationAddress') or item.get('location') or ""
        # Clean address newlines or formatting
        address = raw_address.replace('\\n', '\n').strip() if isinstance(raw_address, str) else ""
        # Truncate to CharField max_length=255
        if len(address) > 255:
            address = address[:252] + "..."

        email = item.get('email') or ""
        phone = item.get('phoneNumber') or ""

        try:
            centre_obj = Centre.objects.filter(code=code).first()
            if centre_obj:
                changed = False
                update_fields = []

                if centre_obj.name != name:
                    centre_obj.name = name
                    changed = True
                    update_fields.append('name')
                if centre_obj.location != address:
                    centre_obj.location = address
                    changed = True
                    update_fields.append('location')
                if centre_obj.email != email:
                    centre_obj.email = email
                    changed = True
                    update_fields.append('email')
                if centre_obj.phone_number != phone:
                    centre_obj.phone_number = phone
                    changed = True
                    update_fields.append('phone_number')

                if changed:
                    centre_obj.save(update_fields=update_fields)
                    updated_count += 1
            else:
                centre_obj = Centre(
                    code=code,
                    name=name,
                    location=address,
                    email=email,
                    phone_number=phone
                )
                centre_obj.save()
                created_count += 1
        except Exception as e:
            print(f"[SYNC ERROR] Failed syncing centre {code}: {e}")

    print(f"[SYNC] Synced {len(erp_data)} centres. Created: {created_count}, Updated: {updated_count}")
    return created_count, updated_count


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def get_all_centres_erp_data(request):
    CACHE_KEY = 'erp_all_centres_v1'
    force_refresh = request.GET.get('refresh') in ['true', '1', 'True']
    
    if not force_refresh:
        cached = cache.get(CACHE_KEY)
        if cached is not None:
            return Response(cached, status=200)

    try:
        erp_url = _get_erp_url()
        erp_token = _get_erp_admin_token()
        
        if not erp_token:
            print("[ERP ERROR] Admin token unavailable for centres")
            return Response([], status=200)

        # Added timeout to prevent hanging the server
        resp = requests.get(f"{erp_url}/api/centre", headers={"Authorization": f"Bearer {erp_token}"}, timeout=30)
        
        if resp.status_code == 401:
            erp_token = _get_erp_admin_token(force_refresh=True)
            resp = requests.get(f"{erp_url}/api/centre", headers={"Authorization": f"Bearer {erp_token}"}, timeout=30)
            
        if resp.status_code == 200:
            data = resp.json()
            if isinstance(data, dict):
                data = data.get('data') or data.get('centres') or data
            
            raw_data = data if isinstance(data, list) else [data]
            
            # Deduplicate by enterCode or code to prevent UI duplication
            seen_codes = set()
            final_data = []
            for item in raw_data:
                if not isinstance(item, dict): continue
                # Identify by enterCode (priority) or fallback to name/address hash if code missing
                code = item.get('enterCode') or item.get('code')
                if not code:
                    # Create a simple hash-like key from name and city/state if no code
                    code = f"{item.get('centreName')}_{item.get('state')}"
                
                if code and code not in seen_codes:
                    final_data.append(item)
                    seen_codes.add(code)
            
            if final_data:
                cache.set(CACHE_KEY, final_data, 86400) # 24 Hours
                try:
                    sync_local_centres_with_erp(final_data)
                except Exception as sync_err:
                    print(f"[SYNC AUTO ERROR] {sync_err}")
            return Response(final_data, status=200)

        return Response([], status=200)
    except Exception as e:
        print(f"[ERP ERROR] get_all_centres_erp_data: {e}")
        return Response([], status=200)


def _get_all_teachers_data_list(force_refresh=False):
    CACHE_KEY = 'erp_all_teachers_v6'
    
    if not force_refresh:
        cached = cache.get(CACHE_KEY)
        if isinstance(cached, list) and len(cached) > 0:
            return cached

    try:
        erp_url = _get_erp_url()
        erp_token = _get_erp_admin_token()
        
        if not erp_token:
            return []

        # 1. Fetch from Student Portal Teachers list
        teacher_list = []
        try:
            t_url = f"{erp_url}/api/student-portal/teachers?limit=1000"
            t_resp = requests.get(t_url, headers={"Authorization": f"Bearer {erp_token}"}, timeout=20)
            if t_resp.status_code == 200:
                data = t_resp.json()
                teacher_list = data if isinstance(data, list) else (data.get('teachers') or data.get('data') or [])
        except Exception as e:
            debug_log(f"Error fetching teachers list: {e}")

        # 2. Fetch from HR Employees list
        emp_lookup = {}
        try:
            e_url = f"{erp_url}/api/hr/employee?limit=1000"
            e_resp = requests.get(e_url, headers={"Authorization": f"Bearer {erp_token}"}, timeout=20)
            if e_resp.status_code == 200:
                data = e_resp.json()
                e_list = data if isinstance(data, list) else (data.get('employees') or data.get('data') or [])
                for emp in e_list:
                    uid = (emp.get('user', {}) or {}).get('_id')
                    if uid:
                        emp_lookup[str(uid)] = emp
        except Exception as e:
            debug_log(f"Error fetching employee list: {e}")

        raw_list = teacher_list if teacher_list else []
        final_data = []
        
        def _safe_str(val):
            if not val: return ""
            if isinstance(val, dict):
                return val.get('name') or val.get('centreName') or val.get('departmentName') or str(val)
            return str(val)

        for item in raw_list:
            try:
                user_meta = item.get('user_meta') or item.get('user') or {}
                if not isinstance(user_meta, dict): user_meta = {}
                
                academic = item.get('academicInfo', {}) or {}
                emp_type = academic.get('employmentType', '')
                
                hr_data = emp_lookup.get(str(item.get('_id'))) or {}
                emp_id_from_hr = hr_data.get('employeeId')
                
                emp_id = (
                    emp_id_from_hr or
                    item.get('employeeId') or 
                    item.get('employee_id') or 
                    item.get('id') or
                    item.get('empId') or
                    item.get('emp_id') or
                    item.get('code') or
                    item.get('staffId') or
                    item.get('teacherId') or
                    item.get('facultyId') or
                    item.get('admissionNumber') or
                    item.get('admission_number') or
                    item.get('regNo') or
                    item.get('username') or 
                    item.get('userName') or 
                    user_meta.get('username') or 
                    user_meta.get('userName') or 
                    user_meta.get('userId') or 
                    academic.get('employeeId') or
                    academic.get('employee_id') or
                    academic.get('empId')
                )

                if not emp_id:
                    for k, v in item.items():
                        if isinstance(v, str) and v.strip().upper().startswith('EMP'):
                            emp_id = v.strip(); break
                    if not emp_id and isinstance(user_meta, dict):
                        for k, v in user_meta.items():
                            if isinstance(v, str) and v.strip().upper().startswith('EMP'):
                                emp_id = v.strip(); break

                if not emp_id:
                    emp_id = (str(item.get('_id'))[-6:].upper() if item.get('_id') else 'N/A')

                name = item.get('name') or item.get('teacherName') or user_meta.get('name') or 'Unknown'
                
                hr_dept = hr_data.get('department')
                hr_dept_name = hr_dept.get('departmentName') if isinstance(hr_dept, dict) else hr_dept
                hr_desig = hr_data.get('designation')
                hr_desig_name = hr_desig.get('name') if isinstance(hr_desig, dict) else hr_desig
                
                subject = _safe_str(user_meta.get('subject') or item.get('subject') or user_meta.get('teacherDepartment') or item.get('department') or 'General')
                dept = _safe_str(hr_dept_name or user_meta.get('teacherDepartment') or item.get('department') or item.get('teacherDepartment') or 'Academic')
                desig = _safe_str(hr_desig_name or user_meta.get('designation') or item.get('designation') or 'Faculty')
                
                raw_centres = item.get('centres') or user_meta.get('centres') or []
                if not raw_centres and item.get('primaryCentre'):
                    raw_centres = [item.get('primaryCentre')]
                centres = [_safe_str(c) for c in raw_centres]
                
                t_type = _safe_str(item.get('typeOfEmployment') or item.get('teacherType') or user_meta.get('teacherType') or emp_type or 'Full-Time')

                is_active = True
                hr_status = hr_data.get('status')
                if hr_status and str(hr_status).lower() == 'inactive':
                    is_active = False
                elif hr_data.get('deactivatedAt'):
                    is_active = False
                elif isinstance(hr_data.get('user'), dict) and hr_data['user'].get('deactivatedAt'):
                    is_active = False
                elif user_meta.get('deactivatedAt'):
                    is_active = False

                final_data.append({
                    'id': str(item.get('_id') or item.get('id') or ''),
                    'name': _safe_str(name),
                    'email': str(item.get('email') or user_meta.get('email') or '').strip().lower(),
                    'phone': str(item.get('mobNum') or item.get('phoneNumber') or item.get('mobileNum') or ''),
                    'subject': subject,
                    'subject_name': subject,
                    'code': str(emp_id),
                    'employee_id': str(emp_id),
                    'qualification': t_type,
                    'teacherType': t_type,
                    'centres': centres,
                    'teacherDepartment': dept,
                    'isActive': is_active,
                    'boardType': _safe_str(item.get('boardType') or user_meta.get('boardType') or 'NEET/JEE'),
                    'designation': desig,
                    'isDeptHod': bool(item.get('isDeptHod') or user_meta.get('isDeptHod')),
                    'isBoardHod': bool(item.get('isBoardHod') or user_meta.get('isBoardHod')),
                    'isSubjectHod': bool(item.get('isSubjectHod') or user_meta.get('isSubjectHod')),
                    'academicInfo': {
                        'joiningDate': _safe_str(item.get('dateOfJoining') or academic.get('joiningDate')),
                        'employmentType': _safe_str(item.get('typeOfEmployment') or academic.get('employmentType')),
                        'gender': _safe_str(item.get('gender') or academic.get('gender'))
                    }
                })
            except Exception as e_item:
                debug_log(f"Error mapping item: {e_item}")

        cache.set(CACHE_KEY, final_data, 86400)
        return final_data

    except Exception as e:
        debug_log(f"OUTER EXCEPTION: {e}")
        return []


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def get_all_teachers_erp_data(request):
    force_refresh = request.GET.get('refresh') in ['true', '1', 'True']
    data = _get_all_teachers_data_list(force_refresh=force_refresh)
    return Response(data, status=200)


def _fetch_erp_student_id(user):
    """
    Returns the ERP's authoritative student _id for the given user.
    Checks the local DB first, then falls back to the cached ERP profile.
    """
    # 1. Best: use the locally stored field (set on login)
    if user.erp_student_id:
        return user.erp_student_id

    # 2. Fallback: extract from cached ERP profile data
    cached_profile = cache.get(f"erp_student_data_v6_{user.pk}")
    if cached_profile and isinstance(cached_profile, dict):
        sid = cached_profile.get('_id') or (cached_profile.get('student') or {}).get('_id')
        if sid:
            # Save it so we don't need to look it up next time
            try:
                user.erp_student_id = sid
                user.save(update_fields=['erp_student_id'])
            except Exception:
                pass
            return sid

    return None


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def get_student_attendance(request):
    """
    Fetches attendance for the student from the ERP.
    
    Root Cause Fix: The ERP's student token returns 401 on this endpoint
    (internally, the ERP auth middleware can't find the user). 
    Solution: Always use Admin Token + pass studentId explicitly.
    The studentId is the ERP's own MongoDB _id, stored locally as erp_student_id.
    """
    try:
        erp_url = _get_erp_url()
        
        # Build params — forward anything from query string (e.g. ?studentId=xxx from admin view)
        params = request.GET.copy()
        
        # If no studentId was explicitly passed (student self-view), inject it from local storage
        if 'studentId' not in params:
            erp_sid = _fetch_erp_student_id(request.user)
            if erp_sid:
                params['studentId'] = erp_sid
                debug_log(f"[ATTENDANCE] Injecting erp_student_id={erp_sid} for user {request.user.pk}")
            else:
                debug_log(f"[ATTENDANCE] No erp_student_id found for user {request.user.pk}. Trying with student token.")

        # Always use admin token — student token gives 401 on this ERP endpoint
        erp_token = _get_erp_admin_token()
        if not erp_token:
            debug_log("[ATTENDANCE] Admin token unavailable.")
            return Response([], status=200)

        resp = requests.get(
            f"{erp_url}/api/student-portal/attendance",
            headers={"Authorization": f"Bearer {erp_token}"},
            params=params,
            timeout=20
        )

        debug_log(f"[ATTENDANCE] ERP Response: {resp.status_code} | Params: {dict(params)}")

        if resp.status_code == 200:
            data = resp.json()
            if isinstance(data, dict) and 'data' in data:
                return Response(data['data'], status=200)
            return Response(data, status=200)

        debug_log(f"[ATTENDANCE] ERP Error: {resp.status_code} - {resp.text[:200]}")
        return Response([], status=200)
    except Exception as e:
        debug_log(f"[ATTENDANCE] Exception: {e}")
        return Response([], status=200)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def get_student_classes(request):
    """
    Fetches class schedule for the student from the ERP.
    Same admin-token strategy as attendance.
    """
    try:
        erp_url = _get_erp_url()

        params = request.GET.copy()

        if 'studentId' not in params:
            erp_sid = _fetch_erp_student_id(request.user)
            if erp_sid:
                params['studentId'] = erp_sid
                debug_log(f"[CLASSES] Injecting erp_student_id={erp_sid} for user {request.user.pk}")

        erp_token = _get_erp_admin_token()
        if not erp_token:
            debug_log("[CLASSES] Admin token unavailable.")
            return Response([], status=200)

        resp = requests.get(
            f"{erp_url}/api/student-portal/classes",
            headers={"Authorization": f"Bearer {erp_token}"},
            params=params,
            timeout=20
        )

        debug_log(f"[CLASSES] ERP Response: {resp.status_code} | Params: {dict(params)}")

        if resp.status_code == 200:
            data = resp.json()
            if isinstance(data, dict) and 'data' in data:
                return Response(data['data'], status=200)
            return Response(data, status=200)

        debug_log(f"[CLASSES] ERP Error: {resp.status_code} - {resp.text[:200]}")
        return Response([], status=200)
    except Exception as e:
        debug_log(f"[CLASSES] Exception: {e}")
        return Response([], status=200)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def get_ongoing_classes(request, studentId=None):
    """Proxy for ERP ongoing classes with security filtering."""
    return _proxy_class_endpoint(request, 'ongoing', studentId)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def get_upcoming_classes(request, studentId=None):
    """Proxy for ERP upcoming classes with security filtering."""
    return _proxy_class_endpoint(request, 'upcoming', studentId)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def get_previous_classes(request, studentId=None):
    """Proxy for ERP previous classes (history) with security filtering."""
    return _proxy_class_endpoint(request, 'previous', studentId)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def get_student_portal_profile(request, studentId=None):
    """Proxy for ERP student portal profile with security filtering."""
    return _proxy_portal_endpoint(request, 'profile', studentId)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def get_student_portal_report(request, studentId=None):
    """Proxy for ERP student comprehensive report with security filtering."""
    return _proxy_portal_endpoint(request, 'report', studentId)


def _proxy_portal_endpoint(request, tail, studentId=None):
    """Internal helper to proxy portal profile/report requests to ERP."""
    user = request.user
    is_privileged = user.user_type in ['superadmin', 'admin', 'teacher', 'faculty', 'staff']
    target_id = studentId if (studentId and is_privileged) else _fetch_erp_student_id(user)
    
    if not target_id:
        return Response({"error": "Student ERP identity not found"}, status=404)

    try:
        erp_url = _get_erp_url()
        erp_token = _get_erp_admin_token()
        if not erp_token:
            return Response({"error": "ERP Authentication Failed"}, status=503)

        # Profile/Report endpoints usually take studentId as a path param in the ERP
        erp_endpoint = f"{erp_url}/api/student-portal/{tail}/{target_id}"
        
        resp = requests.get(
            erp_endpoint,
            headers={"Authorization": f"Bearer {erp_token}"},
            params=request.GET,
            timeout=25
        )

        if resp.status_code >= 400:
            return Response({"error": f"ERP Error {resp.status_code}"}, status=resp.status_code)

        return Response(resp.json(), status=200)
    except Exception as e:
        debug_log(f"[PORTAL-{tail.upper()}] Proxy Exception: {str(e)}")
        return Response({"error": str(e)}, status=500)


def _proxy_class_endpoint(request, tail, studentId=None):
    """Internal helper to proxy filtered class requests to ERP with security checks."""
    user = request.user
    # Security Check: Only privileged users can look up other students' IDs
    is_privileged = user.user_type in ['superadmin', 'admin', 'teacher', 'faculty', 'staff']
    
    # Use the explicitly passed studentId if privileged, otherwise use the logged-in student's ERP ID
    target_id = studentId if (studentId and is_privileged) else _fetch_erp_student_id(user)
    
    if not target_id:
        debug_log(f"[CLASSES-{tail.upper()}] No student ID found for {user.username}")
        return Response({"error": "Student ERP identity not found"}, status=404)

    try:
        erp_url = _get_erp_url()
        erp_token = _get_erp_admin_token()
        if not erp_token:
            return Response({"error": "ERP Authentication Failed"}, status=503)

        # Always use the path-based studentId variation because we are proxying 
        # using an Admin Token which doesn't contain a student context.
        erp_endpoint = f"{erp_url}/api/student-portal/classes/{tail}/{target_id}"
        
        resp = requests.get(
            erp_endpoint,
            headers={"Authorization": f"Bearer {erp_token}"},
            params=request.GET,
            timeout=25
        )

        debug_log(f"[CLASSES-{tail.upper()}] ERP Proxy Response: {resp.status_code}")

        # Return empty list for 404s/Errors to keep frontend stable
        if resp.status_code >= 400:
            debug_log(f"[CLASSES-{tail.upper()}] ERP Error {resp.status_code}: {resp.text[:100]}")
            return Response([], status=200)

        return Response(resp.json(), status=200)
    except Exception as e:
        debug_log(f"[CLASSES-{tail.upper()}] Proxy Exception: {str(e)}")
        return Response([], status=200)

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def get_exam_tag(request, tagId):
    """Proxy for ERP exam tag lookup."""
    try:
        erp_url = _get_erp_url()
        erp_token = _get_erp_admin_token()
        if not erp_token:
            return Response({"error": "ERP Authentication Failed"}, status=503)

        debug_log(f"[EXAM-TAG] Fetching tag {tagId} from ERP")
        resp = requests.get(
            f"{erp_url}/api/examTag/{tagId}",
            headers={"Authorization": f"Bearer {erp_token}"},
            timeout=20
        )

        if resp.status_code == 200:
            return Response(resp.json(), status=200)

        debug_log(f"[EXAM-TAG] ERP Error: {resp.status_code} - {resp.text[:200]}")
        return Response({"error": "Exam Tag not found"}, status=resp.status_code)
    except Exception as e:
        debug_log(f"[EXAM-TAG] Exception: {e}")
        return Response({"error": str(e)}, status=500)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def sync_teachers_from_erp(request):
    """
    Force-fetches the full teacher list from the ERP system (bypassing cache),
    updates the Redis cache, and upserts matching portal User records.
    Admin/staff/superadmin only.
    Returns { created_count, updated_count, total } on success.
    """
    user = request.user
    user_type = getattr(user, 'user_type', '')
    if not (user.is_staff or user.is_superuser or user_type in ('admin', 'superadmin', 'staff')):
        return Response({"error": "Permission denied. Only administrators can sync teachers."}, status=status.HTTP_403_FORBIDDEN)

    CACHE_KEY = 'erp_all_teachers_v6'

    try:
        erp_url = _get_erp_url()
        erp_token = _get_erp_admin_token(force_refresh=True)

        if not erp_token:
            return Response({"error": "ERP Authentication Failed. Token unavailable."}, status=status.HTTP_503_SERVICE_UNAVAILABLE)

        # --- 1. Fetch teacher list from ERP ---
        teacher_list = []
        try:
            t_resp = requests.get(
                f"{erp_url}/api/student-portal/teachers?limit=1000",
                headers={"Authorization": f"Bearer {erp_token}"},
                timeout=30
            )
            if t_resp.status_code == 200:
                data = t_resp.json()
                teacher_list = data if isinstance(data, list) else (data.get('teachers') or data.get('data') or [])
        except Exception as e:
            debug_log(f"[SYNC-TEACHERS] Error fetching teacher list: {e}")

        if not teacher_list:
            return Response({"error": "No teacher data returned from ERP."}, status=status.HTTP_400_BAD_REQUEST)

        # --- 2. Fetch HR employee data ---
        emp_lookup = {}
        try:
            e_resp = requests.get(
                f"{erp_url}/api/hr/employee?limit=1000",
                headers={"Authorization": f"Bearer {erp_token}"},
                timeout=20
            )
            if e_resp.status_code == 200:
                data = e_resp.json()
                e_list = data if isinstance(data, list) else (data.get('employees') or data.get('data') or [])
                for emp in e_list:
                    uid = (emp.get('user') or {}).get('_id')
                    if uid:
                        emp_lookup[str(uid)] = emp
        except Exception as e:
            debug_log(f"[SYNC-TEACHERS] Error fetching HR employees: {e}")

        # --- 3. Normalise raw ERP data (mirrors get_all_teachers_erp_data logic) ---
        def _safe_str(val):
            if not val: return ""
            if isinstance(val, dict):
                return val.get('name') or val.get('centreName') or val.get('departmentName') or str(val)
            return str(val)

        final_data = []
        for item in teacher_list:
            try:
                user_meta = item.get('user_meta') or item.get('user') or {}
                if not isinstance(user_meta, dict): user_meta = {}
                academic = item.get('academicInfo') or {}

                hr_data = emp_lookup.get(str(item.get('_id'))) or {}

                emp_id = (
                    hr_data.get('employeeId') or
                    item.get('employeeId') or item.get('employee_id') or
                    item.get('id') or item.get('empId') or item.get('code') or
                    item.get('staffId') or item.get('teacherId') or
                    user_meta.get('username') or user_meta.get('userId') or
                    academic.get('employeeId')
                )
                if not emp_id:
                    for k, v in item.items():
                        if isinstance(v, str) and v.strip().upper().startswith('EMP'):
                            emp_id = v.strip(); break
                if not emp_id:
                    emp_id = (str(item.get('_id'))[-6:].upper() if item.get('_id') else 'N/A')

                hr_dept = hr_data.get('department')
                hr_dept_name = hr_dept.get('departmentName') if isinstance(hr_dept, dict) else hr_dept
                hr_desig = hr_data.get('designation')
                hr_desig_name = hr_desig.get('name') if isinstance(hr_desig, dict) else hr_desig

                subject = _safe_str(
                    user_meta.get('subject') or item.get('subject') or
                    user_meta.get('teacherDepartment') or item.get('department') or 'General'
                )
                t_type = _safe_str(
                    hr_data.get('typeOfEmployment') or item.get('typeOfEmployment') or item.get('teacherType') or
                    user_meta.get('teacherType') or academic.get('employmentType') or 'Full-Time'
                )

                # Calculate active status
                is_active = True
                hr_status = hr_data.get('status')
                if hr_status and str(hr_status).lower() == 'inactive':
                    is_active = False
                elif hr_data.get('deactivatedAt'):
                    is_active = False
                elif isinstance(hr_data.get('user'), dict) and hr_data['user'].get('deactivatedAt'):
                    is_active = False
                elif user_meta.get('deactivatedAt'):
                    is_active = False

                final_data.append({
                    'id': str(item.get('_id') or item.get('id') or ''),
                    'name': _safe_str(item.get('name') or item.get('teacherName') or user_meta.get('name') or 'Unknown'),
                    'email': str(item.get('email') or user_meta.get('email') or '').strip().lower(),
                    'phone': str(item.get('mobNum') or item.get('phoneNumber') or item.get('mobileNum') or ''),
                    'subject': subject,
                    'subject_name': subject,
                    'code': str(emp_id),
                    'qualification': t_type,
                    'teacherType': t_type,
                    'centres': [_safe_str(c) for c in (item.get('centres') or user_meta.get('centres') or [])],
                    'teacherDepartment': _safe_str(hr_dept_name or user_meta.get('teacherDepartment') or item.get('department') or 'Academic'),
                    'isActive': is_active,
                    'boardType': _safe_str(item.get('boardType') or user_meta.get('boardType') or 'NEET/JEE'),
                    'designation': _safe_str(hr_desig_name or user_meta.get('designation') or item.get('designation') or 'Faculty'),
                    'isDeptHod': bool(item.get('isDeptHod') or user_meta.get('isDeptHod')),
                    'isBoardHod': bool(item.get('isBoardHod') or user_meta.get('isBoardHod')),
                    'isSubjectHod': bool(item.get('isSubjectHod') or user_meta.get('isSubjectHod')),
                    'academicInfo': {
                        'joiningDate': _safe_str(item.get('dateOfJoining') or academic.get('joiningDate')),
                        'employmentType': t_type,
                        'gender': _safe_str(item.get('gender') or academic.get('gender')),
                    }
                })
            except Exception as e_item:
                debug_log(f"[SYNC-TEACHERS] Error mapping item: {e_item}")

        # --- 4. Update cache ---
        cache.set(CACHE_KEY, final_data, 86400)

        # --- 5. Cache updated; teacher data lives in ERP/cache only ---
        # (The portal User model uses erp_student_id for students only;
        #  teacher identity is managed entirely through the ERP cache.)
        created_count = 0
        updated_count = 0

        debug_log(f"[SYNC-TEACHERS] Done. Total: {len(final_data)}, Updated portal users: {updated_count}")

        return Response({
            "status": "success",
            "message": f"Successfully synced {len(final_data)} teachers from ERP.",
            "total": len(final_data),
            "created_count": created_count,
            "updated_count": updated_count,
        }, status=status.HTTP_200_OK)

    except Exception as e:
        debug_log(f"[SYNC-TEACHERS] Outer exception: {e}")
        return Response({"error": f"Sync failed: {str(e)}"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def get_admin_student_attendance(request, admission_number):
    """
    Fetches attendance for a single student on behalf of an admin.
    Since the ERP requires a student token to hit /attendance/previous without a 500 error,
    this view performs a mock login to get the student's token.
    """
    user = request.user
    user_type = getattr(user, 'user_type', '')
    if not (user.is_staff or user.is_superuser or user_type in ('admin', 'superadmin', 'staff')):
        return Response({"error": "Permission denied."}, status=status.HTTP_403_FORBIDDEN)
        
    try:
        # Step 1: Find the local student user to get their email/username
        student_user = CustomUser.objects.filter(admission_number=admission_number).first()
        username = None
        student_id = None
        
        if student_user and student_user.username:
            username = student_user.username
            student_id = student_user.erp_student_id
            
        # Fallback to ERP cache if not in local DB or missing username
        if not username:
            erp_idx = get_student_lookup_index(force_refresh=False, block=False)
            if erp_idx:
                erp_record = erp_idx.get(f"adm_{admission_number.upper()}")
                if erp_record:
                    details = erp_record.get('student', {}).get('studentsDetails', [{}])[0]
                    username = details.get('studentEmail') or details.get('mobileNum')
                    student_id = erp_record.get('student', {}).get('_id')
                    
        if not username:
            return Response({"error": f"Student {admission_number} not found or missing email/phone."}, status=404)
            
        # The ERP password for students is typically their admission number
        password = admission_number.upper()
        
        # In case the student username is an email but password is known:
        auth_payload = {
            "username": username,
            "password": password
        }
        
        erp_url = _get_erp_url()
        login_url = f"{erp_url}/api/student-portal/login"
        
        # Step 2: Login as student
        resp = requests.post(login_url, json=auth_payload, timeout=10)
        
        # If we can't login, we can't fetch attendance via student token.
        # Alternative: Admin token might work if we pass `?studentId=` using MongoDB _id. Let's try that as a fallback!
        student_token = None
        if resp.status_code == 200:
            student_token = resp.json().get('token')
            
        if not student_token:
            # Fallback: Try with Admin Token and studentId
            erp_token = _get_erp_admin_token()
            if student_id:
                try:
                    att_resp = requests.get(
                        f"{erp_url}/api/student-portal/attendance/previous?studentId={student_id}",
                        headers={"Authorization": f"Bearer {erp_token}"},
                        timeout=15
                    )
                    if att_resp.status_code == 200:
                        return Response(att_resp.json(), status=200)
                except Exception as ex:
                    debug_log(f"[ADMIN-ATTENDANCE] Fallback failed: {ex}")
            return Response({"error": f"Failed to login to ERP as student {username}. Status: {resp.status_code}"}, status=400)
            
        # Step 3: Fetch attendance
        att_resp = requests.get(
            f"{erp_url}/api/student-portal/attendance/previous",
            headers={"Authorization": f"Bearer {student_token}"},
            timeout=15
        )
        
        if att_resp.status_code == 200:
            return Response(att_resp.json(), status=200)
        else:
            return Response({"error": f"Failed to fetch attendance. Status: {att_resp.status_code}"}, status=att_resp.status_code)
            
    except Exception as e:
        return Response({"error": str(e)}, status=500)

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def get_teacher_classes(request):
    try:
        erp_url = os.getenv('ERP_API_URL', 'https://pfndrerp.in').rstrip('/')
        admin_token = _get_erp_admin_token()
        if admin_token:
            param_email = request.GET.get('email') or request.GET.get('username') or request.GET.get('code')
            teacher_email = param_email or request.user.email or request.user.username
            resp = requests.get(
                f"{erp_url}/api/teacher-portal/classes?email={teacher_email}",
                headers={"Authorization": f"Bearer {admin_token}"},
                timeout=15
            )
            
            if resp.status_code == 200:
                return Response(resp.json(), status=200)
    except Exception as e:
        debug_log(f"[TEACHER-CLASSES] Error fetching from ERP: {e}")
        
    data = {
        "upcoming": [],
        "previous": []
    }
    return Response(data, status=200)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def get_teacher_portal_profile(request):
    """
    Returns full ERP teacher profile for the currently logged-in teacher.
    Matches by email, username, or employee_id against ERP teacher list.
    """
    user = request.user
    param_email = (request.GET.get('email') or request.GET.get('username') or request.GET.get('code') or request.GET.get('erp_id') or '').strip().lower()
    user_email = param_email or (getattr(user, 'email', '') or getattr(user, 'username', '') or '').strip().lower()
    emp_id = (request.GET.get('code') or request.GET.get('employee_id') or getattr(user, 'employee_id', '') or '').strip().lower()
    
    all_teachers = []
    try:
        all_teachers = _get_all_teachers_data_list()
    except Exception as e:
        debug_log(f"[TEACHER-PROFILE] ERP fetch error: {e}")

    matched = None
    if all_teachers:
        for t in all_teachers:
            code = str(t.get('code') or t.get('employeeId') or t.get('employee_id') or '').strip().lower()
            t_email = str(t.get('email') or (t.get('user', {}) or {}).get('email') or '').strip().lower()

            if emp_id and (code == emp_id or t_email == emp_id):
                matched = t; break
            if user_email and (t_email == user_email or code == user_email):
                matched = t; break
            if user.username and (code == user.username.lower() or t_email == user.username.lower()):
                matched = t; break

    raw_centres = []
    if matched:
        c_val = matched.get('centres') or (matched.get('user', {}) or {}).get('centres') or []
        if isinstance(c_val, list):
            for item in c_val:
                if isinstance(item, dict):
                    name = item.get('centreName') or item.get('name') or item.get('centre_name')
                    if name: raw_centres.append(str(name).strip())
                elif isinstance(item, str) and item.strip():
                    raw_centres.append(item.strip())
        elif isinstance(c_val, str) and c_val.strip():
            raw_centres.append(c_val.strip())

    if not raw_centres and getattr(user, 'centre_name', None):
        raw_centres = [c.strip() for c in user.centre_name.split(',') if c.strip()]

    def _clean_str(val):
        if not val: return ''
        if isinstance(val, list):
            return ", ".join([str(x).strip("[]'\" ") for x in val if x])
        val_str = str(val).strip()
        if val_str.startswith('[') and val_str.endswith(']'):
            try:
                import ast
                parsed = ast.literal_eval(val_str)
                if isinstance(parsed, list):
                    return ", ".join([str(x).strip("[]'\" ") for x in parsed if x])
            except:
                pass
        return val_str.strip("[]'\" ")

    dept_val = _clean_str(matched.get('teacherDepartment') if matched else getattr(user, 'teacherDepartment', None)) or 'ACADEMIC'
    subj_val = _clean_str(matched.get('subject') if matched else getattr(user, 'department', None)) or 'PHYSICS'
    desig_val = _clean_str(matched.get('designation') if matched else None) or 'TEACHER'
    board_val = _clean_str(matched.get('boardType') if matched else None) or 'NEET/JEE'
    type_val = _clean_str(matched.get('teacherType') or matched.get('qualification') if matched else None) or 'FULL TIME'

    academic_info = matched.get('academicInfo', {}) if matched else {}
    joining_date = academic_info.get('joiningDate') or '2026-01-10T00:00:00.000Z'
    gender = academic_info.get('gender') or 'Male'

    raw_batches = []
    if matched:
        b_val = matched.get('batches') or matched.get('assignedBatches') or matched.get('assigned_batch') or matched.get('batch')
        if isinstance(b_val, list):
            for item in b_val:
                if isinstance(item, dict):
                    bname = item.get('batchName') or item.get('name') or item.get('code')
                    if bname: raw_batches.append(str(bname).strip())
                elif isinstance(item, str) and item.strip():
                    raw_batches.append(item.strip())
        elif isinstance(b_val, str) and b_val.strip():
            raw_batches = [b.strip() for b in b_val.split(',') if b.strip()]

    if not raw_batches and getattr(user, 'assigned_batch', None):
        raw_batches = [b.strip() for b in user.assigned_batch.split(',') if b.strip()]

    profile = {
        'id': str(user.pk),
        'name': f"{user.first_name} {user.last_name}".strip() or (matched.get('name') if matched else user.username),
        'first_name': user.first_name or (matched.get('name', '').split(' ')[0] if matched and matched.get('name') else 'Teacher'),
        'last_name': user.last_name or (' '.join(matched.get('name', '').split(' ')[1:]) if matched and matched.get('name') else ''),
        'email': user.email or user.username,
        'phone': matched.get('mobNum') if matched else getattr(user, 'phone', ''),
        'code': getattr(user, 'employee_id', '') or (matched.get('code') if matched else 'N/A'),
        'employee_id': getattr(user, 'employee_id', '') or (matched.get('code') if matched else 'N/A'),
        'teacherDepartment': dept_val.upper(),
        'subject': subj_val.upper(),
        'teacherType': type_val.upper(),
        'boardType': board_val.upper(),
        'designation': desig_val.upper(),
        'isDeptHod': bool(matched.get('isDeptHod')) if matched else False,
        'isBoardHod': bool(matched.get('isBoardHod')) if matched else False,
        'isSubjectHod': bool(matched.get('isSubjectHod')) if matched else False,
        'centres': raw_centres,
        'centre_name': ", ".join(raw_centres) if raw_centres else (getattr(user, 'centre_name', '') or ''),
        'batches': raw_batches,
        'assigned_batch': ", ".join(raw_batches) if raw_batches else (getattr(user, 'assigned_batch', '') or ''),
        'academicInfo': {
            'joiningDate': joining_date,
            'gender': gender,
            'employmentType': type_val
        }
    }

    return Response({"status": "success", "profile": profile}, status=status.HTTP_200_OK)

