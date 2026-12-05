from django.apps import AppConfig


class QuestionsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'questions'

    def ready(self):
        import os
        import sys
        import threading
        import time

        if any(cmd in sys.argv for cmd in ['runserver', 'run_all', 'gunicorn']):
            if 'runserver' in sys.argv and os.environ.get('RUN_MAIN') != 'true':
                return

            def _warm():
                time.sleep(3)
                try:
                    from types import SimpleNamespace
                    from rest_framework.test import APIRequestFactory, force_authenticate
                    from django.core.cache import cache
                    from questions.views import QuestionViewSet

                    factory = APIRequestFactory()
                    admin_stub = SimpleNamespace(is_authenticated=True, is_staff=True, is_superuser=True)

                    # Warm stats & default paginated Page 1 immediately
                    try:
                        s_req = factory.get('/api/questions/stats/')
                        force_authenticate(s_req, user=admin_stub)
                        QuestionViewSet.as_view({'get': 'stats'})(s_req)
                    except Exception as se:
                        print(f"[STARTUP] Question stats warm error: {se}")

                    try:
                        p_req = factory.get('/api/questions/', {'sort_by': 'newest', 'page': '1', 'page_size': '20'})
                        force_authenticate(p_req, user=admin_stub)
                        QuestionViewSet.as_view({'get': 'list'})(p_req)
                        print("[STARTUP] Question Bank Page 1 & stats warmed.")
                    except Exception as pe:
                        print(f"[STARTUP] Question page 1 warm error: {pe}")

                    time.sleep(9)
                    cache_key = "question_bank_all_v1"
                    if not cache.get(cache_key):
                        print("[STARTUP] Warming Question Bank cache in background...")
                        from questions.models import Question
                        from questions.serializers import QuestionSerializer
                        qs = list(Question.objects.all().order_by('-created_at'))
                        data = QuestionSerializer(qs, many=True).data
                        cache.set(cache_key, data, 86400 * 7)
                        print(f"[STARTUP] Question Bank cache warmed successfully ({len(data)} questions).")
                    else:
                        print("[STARTUP] Question Bank cache already warm.")
                except Exception as e:
                    print(f"[STARTUP] Question Bank warm-up error: {e}")

            t = threading.Thread(target=_warm, daemon=True)
            t.start()

